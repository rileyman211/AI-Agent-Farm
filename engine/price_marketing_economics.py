"""Bounded internal offer/cost estimates. No quote approval, billing or sends.

Prices, hours, costs and capacity are unverified modeling assumptions. Saved
estimates are immutable snapshots tied to exact discovery and source versions;
they never update a proposal, commercial price, payment or delivery permission.
"""
from __future__ import annotations

import json
from pathlib import Path
import re

from .price_marketing_discovery import _hash
from .price_marketing_enquiries import EnquiryConflict, EnquiryError, _now, _positive_int, _text
from .price_marketing_opportunities import SELECT

CATALOG = Path(__file__).resolve().parents[1] / "business_setup/commercial/ai-website-offers.json"
OFFER_IDS = {"website_starter", "ai_enquiry_pilot", "website_care", "ai_care"}
ASSUMPTION_FIELDS = {"offer_id", "task_minutes", "hourly_cost_cents", "direct_tools_cents", "client_pays_tools",
    "contractor_cents", "fixed_fees_cents", "processing_fee_bp", "target_margin_bp", "review_price_cents",
    "monthly_capacity_minutes", "reserve_bp", "planned_mix"}


def _integer(value, name, low=0, high=100000000):
    if type(value) is not int or not low <= value <= high:
        raise EnquiryError(f"{name} must be an integer between {low} and {high}.")
    return value


def _strings(value, name, maximum=12):
    if not isinstance(value, list) or not 1 <= len(value) <= maximum:
        raise EnquiryError(name + " must be a bounded nonempty list.")
    return [_text(item, name, 500, required=True) for item in value]


def validate_catalog(value):
    fields = {"version", "status", "defaults", "assumption_notes", "source_references", "offers"}
    if not isinstance(value, dict) or set(value) != fields or type(value["version"]) is not int or value["version"] != 1 or value["status"] != "INTERNAL_REVIEW_ONLY":
        raise EnquiryError("Offer catalog must be version 1 internal review only with supported fields.")
    defaults = value["defaults"]
    if not isinstance(defaults, dict) or set(defaults) != {"hourly_cost_cents", "target_margin_bp", "monthly_capacity_minutes", "reserve_bp"}:
        raise EnquiryError("Offer catalog defaults are unsupported.")
    clean = dict(version=1, status="INTERNAL_REVIEW_ONLY", defaults={
        "hourly_cost_cents": _integer(defaults["hourly_cost_cents"], "hourly_cost_cents", 1),
        "target_margin_bp": _integer(defaults["target_margin_bp"], "target_margin_bp", 0, 9500),
        "monthly_capacity_minutes": _integer(defaults["monthly_capacity_minutes"], "monthly_capacity_minutes", 0, 48000),
        "reserve_bp": _integer(defaults["reserve_bp"], "reserve_bp", 0, 9500)},
        assumption_notes=_strings(value["assumption_notes"], "assumption_notes"),
        source_references=_strings(value["source_references"], "source_references"), offers={})
    if not isinstance(value["offers"], dict) or set(value["offers"]) != OFFER_IDS:
        raise EnquiryError("Keep the four supported bounded website/AI review options.")
    offer_fields = {"name", "service_kind", "billing", "tasks", "direct_tools_cents", "inclusions", "exclusions", "client_inputs", "acceptance", "support_boundaries"}
    for key, offer in value["offers"].items():
        if not isinstance(offer, dict) or set(offer) != offer_fields:
            raise EnquiryError("Offer fields are missing or unsupported.")
        service = "WEBSITE" if key.startswith("website_") else "AI_WORKFLOW"
        billing = "PER_MONTH" if key.endswith("_care") else "ONCE"
        if offer["service_kind"] != service or offer["billing"] != billing:
            raise EnquiryError("Keep each offer's declared service and costing period.")
        out = dict(name=_text(offer["name"], "offer name", 120, required=True), service_kind=service,
            billing=billing, direct_tools_cents=_integer(offer["direct_tools_cents"], "direct_tools_cents"), tasks=[])
        rows = offer["tasks"]
        if not isinstance(rows, list) or not 1 <= len(rows) <= 12:
            raise EnquiryError("An offer needs between one and twelve bounded task estimates.")
        seen = set()
        for row in rows:
            if not isinstance(row, dict) or set(row) != {"id", "label", "minutes"}:
                raise EnquiryError("Task fields are unsupported.")
            task_id = row["id"]
            if not isinstance(task_id, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,39}", task_id) or task_id in seen:
                raise EnquiryError("Task IDs must be unique bounded identifiers.")
            seen.add(task_id)
            out["tasks"].append(dict(id=task_id, label=_text(row["label"], "task label", 180, required=True),
                                     minutes=_integer(row["minutes"], "task minutes", 0, 14400)))
        if not 1 <= sum(row["minutes"] for row in out["tasks"]) <= 48000:
            raise EnquiryError("Total estimated delivery minutes must be between 1 and 48000.")
        for field in ("inclusions", "exclusions", "client_inputs", "acceptance", "support_boundaries"):
            out[field] = _strings(offer[field], field)
        clean["offers"][key] = out
    return clean


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise EnquiryError("Duplicate catalog JSON keys are unsupported.")
        result[key] = value
    return result


def load_catalog(path=CATALOG):
    path = Path(path).absolute()
    try:
        if path.resolve() != path or path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1 or path.stat().st_size > 65536:
            raise EnquiryError("The catalog must be an ordinary file of at most 64 KiB without aliases.")
        with path.open("rb") as handle:
            raw = handle.read(65537)
        if len(raw) > 65536:
            raise EnquiryError("The catalog exceeds 64 KiB.")
        return validate_catalog(json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise EnquiryError("Offer catalog is missing or invalid; restore the reviewed local catalog.") from exc


def assumptions_for(catalog, offer_id):
    catalog = validate_catalog(catalog)
    if not isinstance(offer_id, str) or offer_id not in catalog["offers"]:
        raise EnquiryError("Choose a supported internal offer.")
    offer = catalog["offers"][offer_id]
    return dict(offer_id=offer_id, task_minutes={row["id"]: row["minutes"] for row in offer["tasks"]},
        **catalog["defaults"], direct_tools_cents=offer["direct_tools_cents"], client_pays_tools=False,
        contractor_cents=0, fixed_fees_cents=0, processing_fee_bp=0, review_price_cents=None,
        planned_mix={key: int(key == offer_id) for key in catalog["offers"]})


def validate_assumptions(catalog, value):
    if not isinstance(value, dict) or set(value) != ASSUMPTION_FIELDS:
        raise EnquiryError("Estimate fields are missing or unsupported; approval/payment flags are not accepted.")
    offer_id = value["offer_id"]
    if not isinstance(offer_id, str) or offer_id not in catalog["offers"]:
        raise EnquiryError("Choose a supported internal offer.")
    rows = value["task_minutes"]
    task_ids = {row["id"] for row in catalog["offers"][offer_id]["tasks"]}
    if not isinstance(rows, dict) or set(rows) != task_ids:
        raise EnquiryError("Keep one time estimate for every selected offer task.")
    clean = dict(offer_id=offer_id, task_minutes={key: _integer(minutes, "task minutes", 0, 14400) for key, minutes in rows.items()})
    if not 1 <= sum(clean["task_minutes"].values()) <= 48000:
        raise EnquiryError("Total estimated delivery minutes must be between 1 and 48000.")
    for key in ("hourly_cost_cents", "direct_tools_cents", "contractor_cents", "fixed_fees_cents"):
        clean[key] = _integer(value[key], key, 1 if key == "hourly_cost_cents" else 0)
    if type(value["client_pays_tools"]) is not bool:
        raise EnquiryError("client_pays_tools must be explicitly true or false.")
    clean["client_pays_tools"] = value["client_pays_tools"]
    clean["target_margin_bp"] = _integer(value["target_margin_bp"], "target_margin_bp", 0, 9500)
    clean["processing_fee_bp"] = _integer(value["processing_fee_bp"], "processing_fee_bp", 0, 3000)
    if clean["target_margin_bp"] + clean["processing_fee_bp"] >= 10000:
        raise EnquiryError("Target margin plus processing fee must be less than 100 percent.")
    clean["review_price_cents"] = None if value["review_price_cents"] is None else _integer(value["review_price_cents"], "review_price_cents", 1, 1000000000000)
    clean["monthly_capacity_minutes"] = _integer(value["monthly_capacity_minutes"], "monthly_capacity_minutes", 0, 48000)
    clean["reserve_bp"] = _integer(value["reserve_bp"], "reserve_bp", 0, 9500)
    mix = value["planned_mix"]
    if not isinstance(mix, dict) or set(mix) != set(catalog["offers"]):
        raise EnquiryError("Keep an explicit hypothetical quantity for each supported offer.")
    clean["planned_mix"] = {key: _integer(units, "planned units", 0, 100) for key, units in mix.items()}
    return clean


def _ceil(numerator, denominator):
    return (numerator + denominator - 1) // denominator


def calculate(catalog, assumptions):
    catalog = validate_catalog(catalog)
    a = validate_assumptions(catalog, assumptions)
    minutes = sum(a["task_minutes"].values())
    labor = _ceil(minutes * a["hourly_cost_cents"], 60)
    tools = 0 if a["client_pays_tools"] else a["direct_tools_cents"]
    direct = labor + tools + a["contractor_cents"]
    def fees(price):
        return _ceil(price * a["processing_fee_bp"], 10000) + a["fixed_fees_cents"]
    denominator = 10000 - a["target_margin_bp"] - a["processing_fee_bp"]
    target = _ceil((direct + a["fixed_fees_cents"]) * 10000, denominator)
    # Percentage fees are rounded up to a cent. Find the first cent at/above the
    # algebraic lower bound that actually meets the exact target margin. At most
    # ceil(10000/denominator) extra cents are needed for the fee rounding.
    for candidate in range(target, target + _ceil(10000, denominator) + 1):
        if (candidate - direct - fees(candidate)) * 10000 >= candidate * a["target_margin_bp"]:
            target = candidate
            break
    price = target if a["review_price_cents"] is None else a["review_price_cents"]
    processing = fees(price)
    contribution = price - direct - processing
    usable = a["monthly_capacity_minutes"] * (10000 - a["reserve_bp"]) // 10000
    mix = []
    for key, offer in catalog["offers"].items():
        selected = key == a["offer_id"]
        unit_minutes = minutes if selected else sum(row["minutes"] for row in offer["tasks"])
        mix.append(dict(offer_id=key, units=a["planned_mix"][key], minutes_per_unit=unit_minutes,
            minutes=a["planned_mix"][key] * unit_minutes,
            basis="SELECTED_ESTIMATE" if selected else "CATALOG_ASSUMPTION"))
    planned = sum(row["minutes"] for row in mix)
    warnings = ["Internal assumptions only: actual hours, costs, availability, buyer fit and scope/price approval are unverified.",
        "General overhead and taxes are excluded. Processing, contractor and tool allowances must be checked before quoting.",
        "Capacity is a hypothetical selected-month mix of new work and care, not existing clients or bookings.",
        "Compare this option with the saved discovery scope; compatibility does not establish that the scope fits."]
    if a["review_price_cents"] is not None and contribution * 10000 < price * a["target_margin_bp"]:
        warnings.append("Entered internal review price is below the modeled target margin.")
    if planned > usable:
        warnings.append("Hypothetical work exceeds the assumed usable capacity; reduce commitments or revise verified availability.")
    if a["client_pays_tools"]:
        warnings.append("Tools are modeled as client-paid; confirm account ownership and direct customer billing separately.")
    return dict(currency="USD", delivery_minutes=minutes, labor_cents=labor, agency_tools_cents=tools,
        direct_cost_cents=direct, modeled_target_price_cents=target,
        review_price_cents=a["review_price_cents"], calculation_price_cents=price,
        price_basis="MODELED_TARGET_PRICE" if a["review_price_cents"] is None else "ENTERED_INTERNAL_REVIEW_PRICE",
        processing_fees_cents=processing, contribution_cents=contribution,
        margin_bp=contribution * 10000 // price,
        capacity=dict(usable_minutes=usable, planned_minutes=planned, remaining_minutes=usable - planned,
                      over_capacity=planned > usable, mix=mix), warnings=warnings,
        price_status="INTERNAL_ESTIMATE_NOT_QUOTED", price_approved=False, can_send=False,
        can_start_delivery=False, scope_match_status="OWNER_REVIEW_REQUIRED")


class EconomicsStore:
    def __init__(self, discovery, catalog_path=CATALOG):
        self.discovery = discovery
        self.opportunities = discovery.opportunities
        self.store = discovery.store
        self.catalog_path = Path(catalog_path)
        load_catalog(self.catalog_path)
        with self.store._db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS price_offer_estimates(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    opportunity_id INTEGER NOT NULL REFERENCES price_opportunities(id),
                    revision INTEGER NOT NULL,
                    opportunity_version INTEGER NOT NULL,
                    source_enquiry_version INTEGER NOT NULL,
                    discovery_revision INTEGER NOT NULL,
                    discovery_sha256 TEXT NOT NULL,
                    discovery_json TEXT NOT NULL,
                    catalog_sha256 TEXT NOT NULL,
                    catalog_json TEXT NOT NULL,
                    owner TEXT NOT NULL,
                    source_data_kind TEXT NOT NULL,
                    request_sha256 TEXT NOT NULL,
                    assumptions_json TEXT NOT NULL,
                    result_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(opportunity_id,revision)
                );
            """)

    def _basis(self, db, opportunity_id):
        source = db.execute(SELECT + " WHERE o.id=?", (opportunity_id,)).fetchone()
        if not source:
            raise EnquiryError("opportunity not found")
        scope = db.execute("SELECT * FROM price_discovery_revisions WHERE opportunity_id=? ORDER BY revision DESC LIMIT 1", (opportunity_id,)).fetchone()
        if not scope:
            return source, None, None
        value = json.loads(scope["discovery_json"])
        stale = (scope["opportunity_version"] != source["version"] or scope["source_enquiry_version"] != source["source_version"]
            or source["stage"] != "DISCOVERY_TO_ARRANGE" or not self.opportunities._public(source)["source_ready"])
        return source, scope, dict(opportunity_version=source["version"], enquiry_version=source["source_version"],
            discovery_revision=scope["revision"], discovery_sha256=_hash(value), service_kind=value["service_kind"], stale=stale)

    def _record(self, db, row, catalog_sha256):
        result = dict(row)
        result.pop("request_sha256")
        for key in ("assumptions", "result", "discovery", "catalog"):
            result[key] = json.loads(result.pop(key + "_json"))
        _source, _scope, basis = self._basis(db, row["opportunity_id"])
        result["stale"] = (not basis or basis["stale"] or row["catalog_sha256"] != catalog_sha256 or
            row["discovery_revision"] != basis["discovery_revision"] or row["discovery_sha256"] != basis["discovery_sha256"] or
            row["opportunity_version"] != basis["opportunity_version"] or row["source_enquiry_version"] != basis["enquiry_version"])
        result.update(price_status="INTERNAL_ESTIMATE_NOT_QUOTED", price_approved=False, can_send=False,
            can_start_delivery=False, scope_match_status="OWNER_REVIEW_REQUIRED",
            evidence_mode="SIMULATED_RECORD" if row["source_data_kind"] == "SYNTHETIC" else "OPERATOR_RECORDED_UNVERIFIED")
        return result

    def save(self, opportunity_id, *, expected_revision, expected_opportunity_version, expected_enquiry_version,
             expected_discovery_revision, expected_catalog_sha256, owner, assumptions):
        opportunity_id = _positive_int(opportunity_id, "opportunity_id")
        expected_revision = _integer(expected_revision, "expected_revision", 0, 1000000)
        expected_opportunity_version = _positive_int(expected_opportunity_version, "expected_opportunity_version")
        expected_enquiry_version = _positive_int(expected_enquiry_version, "expected_enquiry_version")
        expected_discovery_revision = _positive_int(expected_discovery_revision, "expected_discovery_revision")
        if not isinstance(expected_catalog_sha256, str) or not re.fullmatch("[0-9a-f]{64}", expected_catalog_sha256):
            raise EnquiryError("expected_catalog_sha256 must identify the reviewed catalog.")
        owner = _text(owner, "owner", 240, required=True)
        catalog = load_catalog(self.catalog_path)
        current_hash = _hash(catalog)
        with self.store._db() as db:
            db.execute("BEGIN IMMEDIATE")
            prior = db.execute("SELECT * FROM price_offer_estimates WHERE opportunity_id=? AND revision=?", (opportunity_id, expected_revision + 1)).fetchone()
            # An acknowledgement may have been lost before the catalog changed.
            # Reconcile an exact old request against its original catalog, never
            # force a second write or reinterpret old task IDs using new scope.
            validation_catalog = validate_catalog(json.loads(prior["catalog_json"])) if prior else catalog
            try:
                assumptions = validate_assumptions(validation_catalog, assumptions)
            except EnquiryError:
                if prior:
                    raise EnquiryConflict("That estimate revision already exists with different content. Reload before saving.") from None
                raise
            digest = _hash(dict(opportunity_id=opportunity_id, expected_revision=expected_revision,
                expected_opportunity_version=expected_opportunity_version, expected_enquiry_version=expected_enquiry_version,
                expected_discovery_revision=expected_discovery_revision, expected_catalog_sha256=expected_catalog_sha256,
                owner=owner, assumptions=assumptions))
            if prior:
                if prior["request_sha256"] != digest:
                    raise EnquiryConflict("That estimate revision already exists with different content. Reload before saving.")
                return dict(duplicate=True, record=self._record(db, prior, current_hash))
            source, scope, basis = self._basis(db, opportunity_id)
            if not basis or basis["stale"]:
                raise EnquiryConflict("Current saved discovery/source is missing or stale. Reload and save the current scope before estimating.")
            if (basis["opportunity_version"] != expected_opportunity_version or basis["enquiry_version"] != expected_enquiry_version or
                basis["discovery_revision"] != expected_discovery_revision or current_hash != expected_catalog_sha256):
                raise EnquiryConflict("Scope, source or catalog changed. Reload before saving an internal estimate.")
            last = db.execute("SELECT max(revision) FROM price_offer_estimates WHERE opportunity_id=?", (opportunity_id,)).fetchone()[0] or 0
            if last != expected_revision:
                raise EnquiryConflict("An estimate changed. Reload its current revision before saving.")
            discovery = json.loads(scope["discovery_json"])
            if not all(discovery[key] for key in ("deliverables", "acceptance", "client_inputs", "support_handoff")):
                raise EnquiryError("Save deliverables, acceptance checks, client inputs and handover boundaries before estimating.")
            offer = catalog["offers"][assumptions["offer_id"]]
            if discovery["service_kind"] not in {offer["service_kind"], "WEBSITE_AND_AI"}:
                raise EnquiryError("Select an offer compatible with the saved discovery service. Scope fit still needs owner review.")
            result = calculate(catalog, assumptions)
            now = _now()
            values = (opportunity_id, last + 1, expected_opportunity_version, expected_enquiry_version,
                expected_discovery_revision, basis["discovery_sha256"], json.dumps(discovery, ensure_ascii=False),
                current_hash, json.dumps(catalog, ensure_ascii=False), owner, json.loads(source["source_json"])["data_kind"],
                digest, json.dumps(assumptions, ensure_ascii=False), json.dumps(result, ensure_ascii=False), now)
            cursor = db.execute("""INSERT INTO price_offer_estimates(opportunity_id,revision,opportunity_version,
                source_enquiry_version,discovery_revision,discovery_sha256,discovery_json,catalog_sha256,catalog_json,
                owner,source_data_kind,request_sha256,assumptions_json,result_json,created_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", values)
            self.opportunities._event(db, opportunity_id, "INTERNAL_OFFER_ESTIMATE_SAVED", owner,
                dict(estimate_revision=last + 1, discovery_revision=expected_discovery_revision,
                     note="Internal assumptions saved; no quote, price approval, charge or delivery permission."), now)
            row = db.execute("SELECT * FROM price_offer_estimates WHERE id=?", (cursor.lastrowid,)).fetchone()
            return dict(duplicate=False, record=self._record(db, row, current_hash))

    def bundle(self, opportunity_id):
        opportunity_id = _positive_int(opportunity_id, "opportunity_id")
        catalog = load_catalog(self.catalog_path)
        catalog_hash = _hash(catalog)
        with self.store._db() as db:
            db.execute("BEGIN")
            _source, _scope, basis = self._basis(db, opportunity_id)
            rows = db.execute("SELECT * FROM price_offer_estimates WHERE opportunity_id=? ORDER BY revision DESC LIMIT 100", (opportunity_id,)).fetchall()
            return dict(catalog=catalog, catalog_sha256=catalog_hash, basis=basis,
                latest=self._record(db, rows[0], catalog_hash) if rows else None,
                history=[dict(revision=row["revision"], owner=row["owner"], created_at=row["created_at"]) for row in rows])

    def snapshot(self, opportunity_id, revision):
        opportunity_id = _positive_int(opportunity_id, "opportunity_id")
        revision = _positive_int(revision, "revision")
        catalog_hash = _hash(load_catalog(self.catalog_path))
        with self.store._db() as db:
            db.execute("BEGIN")
            row = db.execute("SELECT * FROM price_offer_estimates WHERE opportunity_id=? AND revision=?", (opportunity_id, revision)).fetchone()
            if not row:
                raise EnquiryError("estimate revision not found")
            return self._record(db, row, catalog_hash)
