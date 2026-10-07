from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "engine" / "runner.py"


def replace_once(text: str, old: str, new: str, label: str) -> str:
    count = text.count(old)
    if count != 1:
        raise SystemExit(f"{label}: expected exactly one anchor, found {count}")
    return text.replace(old, new, 1)


def main() -> None:
    text = RUNNER.read_text(encoding="utf-8")

    old = """            # Specialized mode is explicit, or strongly life-science-dominant without broad\n            # first-cash language. Merely preferring biotech/pharma inside a broad cash prompt\n            # must not collapse the whole search into pharma news.\n            life_science = any(marker in combined_lower for marker in (\n                'life-science hourly prospecting', 'life science hourly prospecting',\n                'life-science only', 'life science only', 'life-science b2b scout',\n            )) or (life_terms >= 3 and not broad_cash)\n            if life_science:\n"""
    new = """            # Keep life-science first-cash missions inside the sector. They need current\n            # hiring/buyer intent rather than generic remote-content searches, while pure\n            # life-science intelligence missions can still use business-trigger research.\n            life_science_cash = broad_cash and life_terms >= 3\n            life_science = any(marker in combined_lower for marker in (\n                'life-science hourly prospecting', 'life science hourly prospecting',\n                'life-science only', 'life science only', 'life-science b2b scout',\n            )) or (life_terms >= 3 and not broad_cash)\n            if life_science_cash:\n                try:\n                    rotation = int(str(utcnow())[11:13]) % 6\n                except Exception:\n                    rotation = 0\n                query_sets = [\n                    [\n                        'site:jobs.lever.co biotech remote contract research analyst',\n                        'site:job-boards.greenhouse.io pharma remote contract market research',\n                        '\"life sciences\" \"contract\" \"competitive intelligence\" remote',\n                    ],\n                    [\n                        'site:jobs.ashbyhq.com biotech remote contract operations research',\n                        'site:jobs.lever.co pharma remote market access contract analyst',\n                        '\"biotech\" \"freelance\" \"market research\" hiring',\n                    ],\n                    [\n                        'site:job-boards.greenhouse.io CRO remote contract research analyst',\n                        'site:jobs.lever.co life sciences remote commercial insights contract',\n                        '\"pharma\" \"contract\" \"competitive intelligence analyst\" remote',\n                    ],\n                    [\n                        'site:apply.workable.com biotech remote research contract',\n                        'site:jobs.smartrecruiters.com pharma remote research contract',\n                        '\"specialty pharmacy\" remote contract analyst research',\n                    ],\n                    [\n                        'site:jobs.lever.co biotech remote content research contract',\n                        'site:job-boards.greenhouse.io life science remote data analyst contract',\n                        '\"life sciences\" \"consultant\" \"market intelligence\" remote hiring',\n                    ],\n                    [\n                        'site:jobs.ashbyhq.com pharma remote AI workflow contract',\n                        'site:jobs.lever.co biotech remote sales operations contract',\n                        '\"CRO\" \"contract\" \"market intelligence\" remote',\n                    ],\n                ]\n                queries = query_sets[rotation]\n            elif life_science:\n"""
    text = replace_once(text, old, new, "life-science first-cash routing")

    methods = r'''    def _sanitize_cash_discovery_payload(self, mission: Dict[str, Any], stage_id: str, payload: Dict[str, Any]):
        """Fail closed unless discovery claims were actually opened by the host."""
        if str(mission.get('workflow_id') or '') != 'active_cash_buyer_scout' or str(stage_id or '') != 'discover':
            return payload, 0
        writes = payload.get('writes') or []
        if not isinstance(writes, list):
            return payload, 0

        def _url_key(value):
            return str(value or '').strip().rstrip('/').lower()

        fetched = {
            _url_key(row.get('url'))
            for row in (mission.get('host_tool_audit') or [])
            if isinstance(row, dict)
            and str(row.get('tool') or '').lower() == 'web.fetch'
            and row.get('ok')
            and _url_key(row.get('url'))
        }
        changed = 0
        new_writes = []
        for write in writes:
            if not isinstance(write, dict) or str(write.get('path') or '').replace('\\', '/') != 'intelligence/buyer_discovery.json':
                new_writes.append(write)
                continue
            try:
                body = json.loads(str(write.get('content') or ''))
            except Exception:
                new_writes.append(write)
                continue
            if not isinstance(body, dict):
                new_writes.append(write)
                continue
            kept = []
            rejected = list(body.get('host_rejections') or []) if isinstance(body.get('host_rejections'), list) else []
            candidates = body.get('candidates') if isinstance(body.get('candidates'), list) else []
            for raw in candidates:
                if not isinstance(raw, dict):
                    changed += 1
                    continue
                source_urls = [
                    _url_key(url)
                    for url in (raw.get('sources') if isinstance(raw.get('sources'), list) else [])
                    if str(url or '').strip().startswith(('http://', 'https://'))
                ]
                contact = raw.get('public_contact') if isinstance(raw.get('public_contact'), dict) else {}
                contact_url = _url_key(contact.get('url'))
                source_ok = bool(source_urls) and any(url in fetched for url in source_urls)
                contact_ok = bool(contact_url) and contact_url in fetched
                if source_ok and contact_ok:
                    kept.append(raw)
                    continue
                rejected.append({
                    'buyer_name': raw.get('buyer_name'),
                    'reason': 'host rejected discovery row: claimed source and application/contact URL were not both successfully opened',
                    'source_opened': source_ok,
                    'application_opened': contact_ok,
                })
                changed += 1
            body['candidates'] = kept
            body['host_rejections'] = rejected
            updated = dict(write)
            updated['content'] = json.dumps(body, ensure_ascii=False, indent=2)
            new_writes.append(updated)
        if not changed:
            return payload, 0
        out = dict(payload)
        out['writes'] = new_writes
        return out, changed

    def _sanitize_cash_lineage_payload(self, mission: Dict[str, Any], stage_id: str, payload: Dict[str, Any]):
        """Prevent QUALIFY/VERIFY from creating buyers absent from upstream artifacts."""
        if str(mission.get('workflow_id') or '') != 'active_cash_buyer_scout' or str(stage_id or '') not in {'qualify', 'verify'}:
            return payload, 0
        writes = payload.get('writes') or []
        if not isinstance(writes, list):
            return payload, 0

        def _buyer_key(value):
            return re.sub(r'[^a-z0-9]+', ' ', str(value or '').lower()).strip()

        discovery_names = set()
        qualified_names = set()
        try:
            root = self.workspace.root(mission['id'])
            dpath = root / 'intelligence' / 'buyer_discovery.json'
            if dpath.is_file() and dpath.stat().st_size <= 2_000_000:
                ddata = json.loads(dpath.read_text(encoding='utf-8'))
                for row in (ddata.get('candidates') if isinstance(ddata, dict) and isinstance(ddata.get('candidates'), list) else []):
                    if isinstance(row, dict) and _buyer_key(row.get('buyer_name')):
                        discovery_names.add(_buyer_key(row.get('buyer_name')))
            qpath = root / 'plans' / 'buyer_qualification.json'
            if qpath.is_file() and qpath.stat().st_size <= 2_000_000:
                qdata = json.loads(qpath.read_text(encoding='utf-8'))
                if isinstance(qdata, dict):
                    for row in (qdata.get('qualified') or []) + (qdata.get('watchlist') or []):
                        if isinstance(row, dict) and _buyer_key(row.get('buyer_name')):
                            qualified_names.add(_buyer_key(row.get('buyer_name')))
        except Exception:
            discovery_names = set()
            qualified_names = set()

        changed = 0
        new_writes = []
        expected = 'plans/buyer_qualification.json' if stage_id == 'qualify' else 'intelligence/buyer_verification.json'
        for write in writes:
            if not isinstance(write, dict) or str(write.get('path') or '').replace('\\', '/') != expected:
                new_writes.append(write)
                continue
            try:
                body = json.loads(str(write.get('content') or ''))
            except Exception:
                new_writes.append(write)
                continue
            if not isinstance(body, dict):
                new_writes.append(write)
                continue
            if stage_id == 'qualify':
                skips = list(body.get('skips') or []) if isinstance(body.get('skips'), list) else []
                for bucket in ('qualified', 'watchlist'):
                    kept = []
                    for raw in (body.get(bucket) if isinstance(body.get(bucket), list) else []):
                        if isinstance(raw, dict) and _buyer_key(raw.get('buyer_name')) in discovery_names:
                            kept.append(raw)
                        else:
                            if isinstance(raw, dict):
                                rejected = dict(raw)
                                rejected['classification'] = 'Skip'
                                notes = list(rejected.get('host_notes') or []) if isinstance(rejected.get('host_notes'), list) else []
                                notes.append('host lineage guard: buyer absent from discovery')
                                rejected['host_notes'] = notes
                                skips.append(rejected)
                            changed += 1
                    body[bucket] = kept
                body['skips'] = skips
            else:
                kept = []
                for raw in (body.get('verifications') if isinstance(body.get('verifications'), list) else []):
                    key = _buyer_key(raw.get('buyer_name')) if isinstance(raw, dict) else ''
                    if key and key in discovery_names and key in qualified_names:
                        kept.append(raw)
                    else:
                        changed += 1
                body['verifications'] = kept
            updated = dict(write)
            updated['content'] = json.dumps(body, ensure_ascii=False, indent=2)
            new_writes.append(updated)
        if not changed:
            return payload, 0
        out = dict(payload)
        out['writes'] = new_writes
        return out, changed

'''
    anchor = "    def _sanitize_cash_shortlist_payload(self, mission: Dict[str, Any], stage_id: str, payload: Dict[str, Any]):\n"
    if "def _sanitize_cash_discovery_payload" not in text:
        text = replace_once(text, anchor, methods + anchor, "cash lineage guard methods")

    old = """            step_rec['required_write_repair_attempts'] = required_write_repairs\n            payload, shortlist_demotions = self._sanitize_cash_shortlist_payload(mission, stage_id, payload)\n            step_rec['cash_shortlist_host_demotions'] = shortlist_demotions\n"""
    new = """            step_rec['required_write_repair_attempts'] = required_write_repairs\n            payload, discovery_demotions = self._sanitize_cash_discovery_payload(mission, stage_id, payload)\n            step_rec['cash_discovery_host_demotions'] = discovery_demotions\n            payload, lineage_demotions = self._sanitize_cash_lineage_payload(mission, stage_id, payload)\n            step_rec['cash_lineage_host_demotions'] = lineage_demotions\n            payload, shortlist_demotions = self._sanitize_cash_shortlist_payload(mission, stage_id, payload)\n            step_rec['cash_shortlist_host_demotions'] = shortlist_demotions\n"""
    text = replace_once(text, old, new, "cash guard step integration")

    old = """                candidates = payload.get('candidates') if isinstance(payload.get('candidates'), list) else []\n                phase_b_done = any(isinstance(row, dict) and row.get('host_phase_b') for row in all_results)\n"""
    new = """                candidates = payload.get('candidates') if isinstance(payload.get('candidates'), list) else []\n                if not candidates:\n                    for write in (payload.get('writes') or []):\n                        if not isinstance(write, dict) or str(write.get('path') or '').replace('\\\\','/') != 'intelligence/buyer_discovery.json':\n                            continue\n                        try:\n                            discovery_body = json.loads(str(write.get('content') or ''))\n                        except Exception:\n                            continue\n                        if isinstance(discovery_body, dict) and isinstance(discovery_body.get('candidates'), list):\n                            candidates = discovery_body.get('candidates') or []\n                            break\n                phase_b_done = any(isinstance(row, dict) and row.get('host_phase_b') for row in all_results)\n"""
    text = replace_once(text, old, new, "phase-B artifact candidate extraction")

    old = """                if candidates and not phase_b_done:\n                    phase_b_actions = []\n                    for candidate in candidates[:3]:\n"""
    new = """                if candidates and not phase_b_done:\n                    phase_b_actions = []\n                    phase_b_direct_fetch_actions = []\n                    seen_direct_urls = set()\n                    for candidate in candidates[:3]:\n"""
    text = replace_once(text, old, new, "phase-B direct URL init")

    old = """                        buyer = ' '.join(str(candidate.get('buyer_name') or '').split()).strip()\n                        dm = candidate.get('decision_maker') if isinstance(candidate.get('decision_maker'), dict) else {}\n"""
    new = """                        buyer = ' '.join(str(candidate.get('buyer_name') or '').split()).strip()\n                        direct_urls = []\n                        for raw_url in (candidate.get('sources') if isinstance(candidate.get('sources'), list) else []):\n                            url = str(raw_url or '').strip()\n                            if url.startswith(('http://','https://')):\n                                direct_urls.append(url)\n                        contact = candidate.get('public_contact') if isinstance(candidate.get('public_contact'), dict) else {}\n                        contact_url = str(contact.get('url') or '').strip()\n                        if contact_url.startswith(('http://','https://')):\n                            direct_urls.append(contact_url)\n                        for url in direct_urls:\n                            if url in seen_direct_urls:\n                                continue\n                            seen_direct_urls.add(url)\n                            phase_b_direct_fetch_actions.append({'tool':'web.fetch','url':url[:1500]})\n                        dm = candidate.get('decision_maker') if isinstance(candidate.get('decision_maker'), dict) else {}\n"""
    text = replace_once(text, old, new, "phase-B collect claimed URLs")

    old = """                    if phase_b_actions:\n                        phase_b_results = self.host_tools.execute_many(agent_id, mission['id'], phase_b_actions)\n"""
    new = """                    if phase_b_actions or phase_b_direct_fetch_actions:\n                        phase_b_direct_fetches = []\n                        for fetch_action in phase_b_direct_fetch_actions[:6]:\n                            one = self.host_tools.execute_many(agent_id, mission['id'], [fetch_action])\n                            if not one:\n                                continue\n                            row = one[0]\n                            if isinstance(row, dict):\n                                row['host_phase_b'] = True\n                                row['host_deep_read'] = True\n                                row['host_claimed_url_check'] = True\n                            phase_b_direct_fetches.append(row)\n                        phase_b_results = self.host_tools.execute_many(agent_id, mission['id'], phase_b_actions) if phase_b_actions else []\n"""
    text = replace_once(text, old, new, "phase-B direct claimed URL fetch")

    old = """                        phase_b_bundle = phase_b_results + phase_b_fetches\n                        all_results.extend(phase_b_bundle)\n                        with self.store.lock:\n                            self.store.state['metrics']['host_tool_requests'] += len(phase_b_actions) + len(phase_b_fetches)\n"""
    new = """                        phase_b_bundle = phase_b_direct_fetches + phase_b_results + phase_b_fetches\n                        all_results.extend(phase_b_bundle)\n                        with self.store.lock:\n                            self.store.state['metrics']['host_tool_requests'] += len(phase_b_direct_fetches) + len(phase_b_actions) + len(phase_b_fetches)\n"""
    text = replace_once(text, old, new, "phase-B bundle direct fetches")

    old = """                            + '\\n\\nPHASE-B ROLE/CONTACT RESULTS (host-executed; authoritative):\\n'\n                            + json.dumps(self._compact_host_results_for_prompt(phase_b_bundle), ensure_ascii=False)\n                            + '\\n\\nRevise the FINAL discovery action using these role/contact receipts. Keep a candidate only when its named decision-maker/current role and legitimate public professional contact path are supportable. Downgrade/omit UNKNOWN, Unspecified, generic, stale, or unverified people rather than guessing. Return final JSON now; do not repeat broad trigger searches.'\n"""
    new = """                            + '\\n\\nPHASE-B SOURCE/APPLICATION/ROLE RESULTS (host-executed; authoritative):\\n'\n                            + json.dumps(self._compact_host_results_for_prompt(phase_b_bundle), ensure_ascii=False)\n                            + '\\n\\nRevise the FINAL discovery action using these receipts. Keep a candidate only when its claimed source and public application/contact URL were successfully opened and support a current legitimate opportunity. Omit candidates whose claimed URLs failed or were never opened. Never invent a replacement URL, role, date, or organization. Return final JSON now; do not repeat broad searches.'\n"""
    text = replace_once(text, old, new, "phase-B evidence prompt")

    RUNNER.write_text(text, encoding="utf-8")
    print("cash scout safety hotfix applied")


if __name__ == "__main__":
    main()
