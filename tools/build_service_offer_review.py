"""Build/verify one existing offer's local review packet; never publish or approve it."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import stat
import struct
import zipfile

from engine.fs_safety import checked_path
from engine.workflows import WorkflowRegistry


ROOT = Path(__file__).resolve().parents[1]
PACKET = 'service_offer_packets/local_promo_copy'
EXPECTED = (
    'output/offer_sheet.md', 'output/listing_or_sales_page_draft.md',
    'output/faq_and_requirements.md', 'output/sample_deliverable.md',
    'output/fulfillment_checklist.md', 'output/pricing_test_note.md',
    'output/channel_launch_packet.md',
)
README = 'REVIEW_README.md'
MANIFEST = 'REVIEW_MANIFEST.json'
ARCHIVE = 'REVIEW_PACKET.zip'
GATES = (
    'owner_approved', 'published', 'checkout_verified', 'paid_conversion_observed',
    'delivery_verified', 'installed_runtime_verified', 'live_model_quality_verified',
)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encoded(value):
    return (json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False) + '\n').encode()


def read(root, relative):
    with checked_path(root, relative).open('rb') as stream:
        data = stream.read(131073)
    if not data or len(data) > 131072:
        raise ValueError('review source is empty or exceeds the bounded limit: ' + relative)
    return data


def sources(root):
    root = Path(root).resolve()
    catalog = json.loads(read(root, 'config/service_demand_monitor.json'))
    rows = catalog.get('services') if isinstance(catalog, dict) else None
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError('review catalog services must be a list of service records')
    matches = [row for row in rows if row.get('id') == 'local_promo_copy']
    if len(matches) != 1:
        raise ValueError('review catalog requires exactly one local_promo_copy record')
    service = matches[0]
    facts = {key: service[key] for key in (
        'id', 'name', 'current_public_price_usd', 'premium_custom_price_usd',
        'channels', 'positioning', 'hard_limits',
    )}
    for key in ('current_public_price_usd', 'premium_custom_price_usd'):
        value = facts[key]
        if type(value) not in (int, float) or len(str(value)) > 40 or not math.isfinite(value) or value < 0:
            raise ValueError('configured review prices must be finite nonnegative numbers')
    binding = {'service': facts, 'production_rules': catalog['production_rules']}
    fingerprint = sha(json.dumps(binding, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode())
    metadata = json.loads(read(root, PACKET + '/packet.json'))
    if (metadata.get('schema_version') != 1 or metadata.get('service_id') != 'local_promo_copy'
            or metadata.get('status') != 'DRAFT_FOR_OWNER_REVIEW'
            or metadata.get('scope_terms_status') != 'PROPOSED_UNAPPROVED'
            or metadata.get('catalog_binding_sha256') != fingerprint):
        raise ValueError('review metadata or catalog changed; revise and review the source packet before rebuilding')
    workflow = json.loads(read(root, 'config/workflows/service_offer_factory.json'))
    WorkflowRegistry._validate(workflow, 'service_offer_factory.json')
    stage = next(row for row in workflow['stages'] if row['id'] == 'qa')
    if set(stage.get('required_text_outputs', [])) != set(EXPECTED) or stage.get('require_output_provenance') is not True:
        raise ValueError('the trusted seven-file service review contract changed')
    output_dir = root / PACKET / 'output'
    unexpected = sorted(
        path.relative_to(root / PACKET).as_posix()
        for path in output_dir.rglob('*')
        if (path.is_file() or path.is_symlink())
        and path.relative_to(root / PACKET).as_posix() not in EXPECTED
    )
    if unexpected:
        raise ValueError('unreviewed source output is outside the seven-file packet: ' + unexpected[0])
    payloads = {name: read(root, PACKET + '/' + name) for name in (*EXPECTED, README)}
    allowed_prices = {float(facts['current_public_price_usd']), float(facts['premium_custom_price_usd'])}
    for name, data in payloads.items():
        text = data.decode('utf-8')
        if '\x00' in text or re.search(r'\b(?:TODO|TKTK|FIXME|LOREM IPSUM)\b|\[\s*INSERT\b', text, re.I):
            raise ValueError('unfinished or unreadable review source: ' + name)
        prices = {float(value) for value in re.findall(r'\$\s*(\d+(?:\.\d{1,2})?)', text)}
        if not prices.issubset(allowed_prices):
            raise ValueError('draft price differs from the pinned catalog: ' + name)
        if name in EXPECTED:
            first, _, body = text.partition('\n')
            if not first.startswith('PROVENANCE:') or not first[11:].strip() or not body.strip():
                raise ValueError('required draft lacks provenance or deliverable body: ' + name)
        if name in EXPECTED[:2] and prices != allowed_prices:
            raise ValueError('offer/listing draft must show both configured prices')
    sample = payloads['output/sample_deliverable.md'].decode()
    if 'SAMPLE / DEMO' not in sample or 'FICTIONAL BRIEF' not in sample:
        raise ValueError('sample must remain explicitly fictional and labeled')
    hashes = {name: sha(data) for name, data in payloads.items()}
    if metadata.get('source_files_sha256') != hashes:
        raise ValueError('draft bytes changed; update the source review record after reviewing the changed copy')
    manifest = {
        'schema_version': 1, 'service_id': 'local_promo_copy',
        'status': 'DRAFT_FOR_OWNER_REVIEW', 'commercial_gates': {key: False for key in GATES},
        'catalog_binding_sha256': fingerprint, 'configured_catalog_facts': facts,
        'scope_terms_status': 'PROPOSED_UNAPPROVED',
        'proposed_scope': metadata['proposed_scope'], 'turnaround': metadata['turnaround'],
        'files_sha256': hashes,
        'assurance': 'Mechanical source/price/inventory/hash checks only. Semantic usefulness and owner approval remain separate. This builder invokes no model and does not start or update an installed runtime.',
    }
    return payloads, manifest


def validate_review(directory, *, root=ROOT):
    payloads, expected = sources(root)
    directory = Path(directory).resolve()
    manifest_bytes = read(directory, MANIFEST)
    if json.loads(manifest_bytes) != expected:
        raise ValueError('built manifest does not match the current unapproved source packet')
    payloads[MANIFEST] = manifest_bytes
    wanted = set(payloads) | {ARCHIVE}
    actual = {path.relative_to(directory).as_posix() for path in directory.rglob('*') if path.is_file()}
    if actual != wanted:
        raise ValueError('review directory inventory changed')
    for name, data in payloads.items():
        if read(directory, name) != data:
            raise ValueError('built review file differs from current source: ' + name)
    archive = checked_path(directory, ARCHIVE)
    if archive.stat().st_size > 1048576:
        raise ValueError('review archive exceeds the bounded limit')
    with archive.open('rb') as raw_archive, zipfile.ZipFile(raw_archive) as zipped:
        if len(zipped.infolist()) != len(payloads) or set(zipped.namelist()) != set(payloads):
            raise ValueError('review archive inventory changed')
        for info in zipped.infolist():
            # The owned builder emits ordinary files without extra fields.
            # Matching names/content alone do not prove extraction semantics:
            # Unix types, DOS directory/volume bits and Unicode-path extras can
            # turn a required buyer file into a link, directory or another path.
            if (info.is_dir() or info.flag_bits & 0x09 or info.external_attr & 0x18
                    or stat.S_IFMT(info.external_attr >> 16) not in {0, stat.S_IFREG}
                    or info.orig_filename != info.filename or info.extra
                    or info.compress_type not in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}):
                raise ValueError('review archive member metadata is unsupported: ' + info.filename)
            expected_bytes = payloads[info.filename]
            if info.file_size != len(expected_bytes):
                raise ValueError('review archive bytes changed: ' + info.filename)
            # Consumers can use local headers rather than the central directory.
            # The owned, seekable writer uses no local extras or descriptors;
            # verify that both headers describe exactly the same ordinary file.
            if info.header_offset < 0:
                raise ValueError('review archive member metadata has an invalid header offset')
            raw_archive.seek(info.header_offset)
            header = raw_archive.read(30)
            if len(header) != 30:
                raise ValueError('review archive member metadata has a truncated local header')
            signature, _, flags, method, _, _, crc, compressed, size, name_len, extra_len = struct.unpack('<IHHHHHIIIHH', header)
            name_bytes = info.filename.encode('utf-8')  # The pinned packet paths are ASCII.
            if (signature != 0x04034B50 or flags != info.flag_bits or method != info.compress_type
                    or crc != info.CRC or compressed != info.compress_size or size != info.file_size
                    or name_len != len(name_bytes) or extra_len or raw_archive.read(name_len) != name_bytes):
                raise ValueError('review archive member metadata differs between ZIP headers: ' + info.filename)
            with zipped.open(info) as stream:
                actual_bytes = stream.read(len(expected_bytes) + 1)
            if actual_bytes != expected_bytes:
                raise ValueError('review archive bytes changed: ' + info.filename)
    return {**expected, 'mechanical_validation_passed': True,
            'archive_sha256': sha(archive.read_bytes()), 'archive_bytes': archive.stat().st_size}


def build_review(output_dir, *, root=ROOT):
    root = Path(root).resolve()
    target = Path(output_dir)
    try:
        target.lstat()  # Includes dangling links/junctions, without following them.
    except FileNotFoundError:
        pass
    else:
        raise ValueError('output destination already exists; it will not be overwritten')
    linked_parent = any(
        stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400
        for info in (parent.lstat() for parent in target.parents)
    )
    if not target.is_absolute() or target.exists() or linked_parent:
        raise ValueError('output must be a new absolute directory with ordinary existing parents')
    target = target.resolve()
    if target == root or root in target.parents or target in root.parents:
        raise ValueError('review output must be separate from the source checkout')
    payloads, manifest = sources(root)
    payloads[MANIFEST] = encoded(manifest)
    target.mkdir()  # Exclusive ownership: never overwrite an existing directory.
    for name, data in payloads.items():
        destination = target / name
        destination.parent.mkdir(exist_ok=True)
        with destination.open('xb') as stream:
            stream.write(data)
    with (target / ARCHIVE).open('xb') as stream, zipfile.ZipFile(stream, 'w', compression=zipfile.ZIP_DEFLATED) as zipped:
        for name, data in sorted(payloads.items()):
            info = zipfile.ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            zipped.writestr(info, data)
    return validate_review(target, root=root)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--verify-only', action='store_true')
    args = parser.parse_args()
    try:
        report = validate_review(args.output_dir) if args.verify_only else build_review(args.output_dir)
        print(json.dumps(report, indent=2, allow_nan=False))
        return 0
    except (OSError, ValueError, KeyError, TypeError, StopIteration, zipfile.BadZipFile) as exc:
        print(json.dumps({'ok': False, 'error': str(exc), 'owner_approved': False}))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
