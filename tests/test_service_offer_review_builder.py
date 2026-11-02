"""Real source drafts and local ZIPs must preserve offer and commercial truth."""
import json
from pathlib import Path
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile
import zlib

from engine.review_context import ReviewContext
from tools.build_service_offer_review import (ARCHIVE, EXPECTED, MANIFEST, PACKET,
                                              build_review, validate_review)
from tests import test_engine
from tests import test_service_offer_required_files as offer_fixtures


ROOT = Path(__file__).resolve().parents[1]


class ServiceOfferReviewBuilderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.root = self.base / 'project'
        shutil.copytree(ROOT / PACKET, self.root / PACKET)
        for name in ('service_demand_monitor.json', 'workflows/service_offer_factory.json'):
            source = ROOT / 'config' / name
            target = self.root / 'config' / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)

    def target(self, name='built'):
        return self.base / name

    def test_real_drafts_build_reproducibly_but_need_the_runtime_source_handoff(self):
        before = (self.root / 'config/service_demand_monitor.json').read_bytes()
        first = build_review(self.target(), root=self.root)
        second = build_review(self.target('again'), root=self.root)
        self.assertEqual(first['archive_sha256'], second['archive_sha256'])
        self.assertTrue(first['mechanical_validation_passed'])
        self.assertEqual(first['status'], 'DRAFT_FOR_OWNER_REVIEW')
        self.assertTrue(all(value is False for value in first['commercial_gates'].values()))
        self.assertEqual(first['configured_catalog_facts']['current_public_price_usd'], 49)
        self.assertEqual(first['configured_catalog_facts']['premium_custom_price_usd'], 129)
        self.assertEqual((self.root / 'config/service_demand_monitor.json').read_bytes(), before)
        with zipfile.ZipFile(self.target() / ARCHIVE) as archive:
            self.assertTrue(set(EXPECTED).issubset(archive.namelist()))
            self.assertIn(b'FICTIONAL BRIEF', archive.read('output/sample_deliverable.md'))
        case = test_engine.EngineTests(methodName='runTest')
        case.setUp()
        try:
            mission = case.engine.create_mission('Physical offer review fixture', 'Local files only.', 'service_offer_factory', 'manual')
            for name in EXPECTED:
                shutil.copy2(self.target() / name, case.workspace.root(mission['id']) / name)
            stage = next(row for row in case.workflows.get('service_offer_factory')['stages'] if row['id'] == 'qa')
            review = ReviewContext(case.workspace, mission['id'], stage, mission=mission)
            self.assertFalse(review.validate(EXPECTED)['ok'])
            plan = case.workspace.root(mission['id']) / 'plans/service_offer_plan.md'
            plan.write_text('PROVENANCE: synthetic VECTOR scope fixture; no demand or sale evidence.\n'
                            'EVIDENCE STATUS: DEMO_ONLY\nLocal fixture only.\n')
            review = ReviewContext(case.workspace, mission['id'], stage, mission=mission)
            self.assertFalse(review.validate([*EXPECTED, 'plans/service_offer_plan.md'])['ok'])
            review.receipt['service_offer_file_reviews'] = (
                offer_fixtures.ServiceOfferRequiredFilesTests('runTest').file_reviews(case, mission))
            self.assertTrue(review.validate([*EXPECTED, 'plans/service_offer_plan.md'])['ok'])
            self.assertEqual(mission['approval']['status'], 'NOT_REQUESTED')
            self.assertEqual(mission['tokens_used'], 0)
        finally:
            case.tearDown()

    def test_catalog_or_workflow_drift_refuses_before_output_creation(self):
        path = self.root / 'config/service_demand_monitor.json'
        original = path.read_bytes()
        catalog = json.loads(original)
        next(row for row in catalog['services'] if row['id'] == 'local_promo_copy')['current_public_price_usd'] = 79
        path.write_text(json.dumps(catalog))
        with self.assertRaisesRegex(ValueError, 'catalog changed'):
            build_review(self.target(), root=self.root)
        self.assertFalse(self.target().exists())
        path.write_bytes(original)
        path = self.root / 'config/workflows/service_offer_factory.json'
        workflow = json.loads(path.read_text())
        next(row for row in workflow['stages'] if row['id'] == 'qa')['required_text_outputs'].pop()
        path.write_text(json.dumps(workflow))
        with self.assertRaisesRegex(ValueError, 'seven-file'):
            build_review(self.target(), root=self.root)
        self.assertFalse(self.target().exists())

    def test_changed_copy_bad_prices_placeholders_and_missing_attribution_refuse(self):
        path = self.root / PACKET / EXPECTED[0]
        original = path.read_bytes()
        for content in (original.replace(b'$49', b'$99'), b'TODO: finish the real offer',
                        b'Offer without provenance.\nBody exists.\n', original + b'\nUnreviewed changed copy.\n'):
            with self.subTest(content=content[:32]):
                path.write_bytes(content)
                with self.assertRaises(ValueError):
                    build_review(self.target(), root=self.root)
                self.assertFalse(self.target().exists())
        path.write_bytes(original)

    def test_extra_source_output_cannot_escape_owner_review_packet(self):
        build_review(self.target('existing'), root=self.root)
        extra = self.root / PACKET / 'output/extra_customer_note.md'
        extra.write_text('Additional customer-facing copy requiring review.\n')
        with self.assertRaisesRegex(ValueError, 'extra_customer_note.md'):
            build_review(self.target(), root=self.root)
        self.assertFalse(self.target().exists())
        with self.assertRaisesRegex(ValueError, 'extra_customer_note.md'):
            validate_review(self.target('existing'), root=self.root)

    def test_existing_source_and_user_destinations_are_never_overwritten(self):
        self.target().mkdir()
        marker = self.target() / 'user.txt'
        marker.write_text('preserve my work')
        for target in (self.target(), self.root / 'generated', Path('relative-output')):
            with self.subTest(target=str(target)), self.assertRaises(ValueError):
                build_review(target, root=self.root)
        self.assertEqual(marker.read_text(), 'preserve my work')
        self.assertFalse((self.root / 'generated').exists())

    def test_duplicate_catalog_service_is_rejected_even_when_the_first_record_is_pinned(self):
        path = self.root / 'config/service_demand_monitor.json'
        catalog = json.loads(path.read_text())
        duplicate = dict(next(row for row in catalog['services'] if row['id'] == 'local_promo_copy'))
        duplicate['current_public_price_usd'] = 999
        catalog['services'].append(duplicate)
        path.write_text(json.dumps(catalog))
        with self.assertRaisesRegex(ValueError, 'exactly one'):
            build_review(self.target(), root=self.root)
        self.assertFalse(self.target().exists())

    def test_dangling_destination_link_is_preserved_and_never_followed(self):
        outside = self.base / 'do-not-create'
        link = self.target()
        try:
            link.symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest('symlink creation is unavailable on this host')
        with self.assertRaisesRegex(ValueError, 'already exists'):
            build_review(link, root=self.root)
        self.assertTrue(link.is_symlink())
        self.assertEqual(link.readlink(), outside)
        self.assertFalse(outside.exists())

    def test_changed_built_file_and_extra_archive_member_cannot_validate(self):
        build_review(self.target(), root=self.root)
        path = self.target() / EXPECTED[-1]
        original = path.read_bytes()
        path.write_bytes(original + b'\nUnreviewed change.\n')
        with self.assertRaisesRegex(ValueError, 'differs from current source'):
            validate_review(self.target(), root=self.root)
        path.write_bytes(original)
        with zipfile.ZipFile(self.target() / ARCHIVE, 'a') as archive:
            archive.writestr('unapproved.txt', 'not part of the review packet')
        with self.assertRaisesRegex(ValueError, 'archive inventory'):
            validate_review(self.target(), root=self.root)

    def test_manifest_cannot_claim_approval_and_returned_flags_do_not_affect_later_builds(self):
        first = build_review(self.target(), root=self.root)
        first['commercial_gates']['owner_approved'] = True
        second = build_review(self.target('second'), root=self.root)
        self.assertTrue(all(value is False for value in second['commercial_gates'].values()))
        path = self.target() / MANIFEST
        manifest = json.loads(path.read_text())
        manifest['commercial_gates']['owner_approved'] = True
        path.write_text(json.dumps(manifest))
        with self.assertRaisesRegex(ValueError, 'unapproved source'):
            validate_review(self.target(), root=self.root)

    def rewrite_archive(self, mutate, *, compression=zipfile.ZIP_DEFLATED):
        archive = self.target() / ARCHIVE
        with zipfile.ZipFile(archive) as zipped:
            rows = [(info, zipped.read(info)) for info in zipped.infolist()]
        with zipfile.ZipFile(archive, 'w') as zipped:
            for info, data in rows:
                info.compress_type = compression
                if info.filename == 'output/sample_deliverable.md':
                    mutate(info)
                zipped.writestr(info, data)
        return archive.read_bytes()

    def test_nonregular_archive_members_refuse_without_changing_packet_or_source(self):
        build_review(self.target(), root=self.root)
        archive = self.target() / ARCHIVE
        original = archive.read_bytes()
        source = (self.root / PACKET / 'output/sample_deliverable.md').read_bytes()
        cases = [
            ('symlink', (stat.S_IFLNK | 0o777) << 16),
            ('directory', (stat.S_IFDIR | 0o755) << 16),
            ('fifo', (stat.S_IFIFO | 0o644) << 16),
            ('dos-directory', (stat.S_IFREG | 0o644) << 16 | 0x10),
            ('dos-volume', (stat.S_IFREG | 0o644) << 16 | 0x08),
        ]
        for name, attributes in cases:
            with self.subTest(kind=name):
                archive.write_bytes(original)
                def mutate(info):
                    info.create_system = 3
                    info.external_attr = attributes
                changed = self.rewrite_archive(mutate)
                with self.assertRaisesRegex(ValueError, 'archive member metadata'):
                    validate_review(self.target(), root=self.root)
                self.assertEqual(archive.read_bytes(), changed)
                self.assertEqual((self.root / PACKET / 'output/sample_deliverable.md').read_bytes(), source)
        archive.write_bytes(original)
        self.assertTrue(validate_review(self.target(), root=self.root)['mechanical_validation_passed'])

    def test_alternate_extraction_path_metadata_and_unsupported_compression_refuse(self):
        build_review(self.target(), root=self.root)
        archive = self.target() / ARCHIVE
        original = archive.read_bytes()
        def unicode_path(info):
            # Info-ZIP Unicode Path can override the visible central-directory name.
            body = struct.pack('<BI', 1, zlib.crc32(info.filename.encode())) + b'output/unapproved.md'
            info.extra = struct.pack('<HH', 0x7075, len(body)) + body
        for mutate, compression in ((unicode_path, zipfile.ZIP_DEFLATED),
                                    (lambda info: None, zipfile.ZIP_BZIP2)):
            with self.subTest(compression=compression):
                archive.write_bytes(original)
                changed = self.rewrite_archive(mutate, compression=compression)
                # Some Python versions apply Unicode-path extras while reading
                # the directory; those already refuse at the inventory gate.
                refusal = 'archive (member metadata|inventory)' if mutate is unicode_path else 'archive member metadata'
                with self.assertRaisesRegex(ValueError, refusal):
                    validate_review(self.target(), root=self.root)
                self.assertEqual(archive.read_bytes(), changed)

    def test_regular_windows_and_unix_stored_or_deflated_archives_remain_eligible_for_owner_review(self):
        build_review(self.target(), root=self.root)
        for system in (0, 3):
            for compression in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                with self.subTest(system=system, compression=compression):
                    def regular(info):
                        info.create_system = system
                        info.external_attr = (stat.S_IFREG | 0o644) << 16 | 0x20
                    self.rewrite_archive(regular, compression=compression)
                    report = validate_review(self.target(), root=self.root)
                    self.assertTrue(report['mechanical_validation_passed'])
                    self.assertTrue(all(value is False for value in report['commercial_gates'].values()))

    def test_local_header_only_extra_flags_codec_or_size_changes_cannot_validate(self):
        build_review(self.target(), root=self.root)
        archive = self.target() / ARCHIVE
        original = archive.read_bytes()
        with zipfile.ZipFile(archive) as zipped:
            info = zipped.getinfo('output/sample_deliverable.md')
            self.assertEqual(info.header_offset, max(row.header_offset for row in zipped.infolist()))
            offset = info.header_offset
        for kind in ('unicode-path-extra', 'flags', 'method', 'crc', 'compressed-size', 'size', 'name', 'data-descriptor'):
            with self.subTest(kind=kind):
                raw = bytearray(original)
                if kind == 'unicode-path-extra':
                    body = struct.pack('<BI', 1, zlib.crc32(info.filename.encode())) + b'output/unapproved.md'
                    extra = struct.pack('<HH', 0x7075, len(body)) + body
                    name_len, extra_len = struct.unpack_from('<HH', raw, offset + 26)
                    self.assertEqual(extra_len, 0)
                    raw[offset + 30 + name_len:offset + 30 + name_len] = extra
                    struct.pack_into('<H', raw, offset + 28, len(extra))
                    end = raw.rfind(b'PK\x05\x06')
                    central = struct.unpack_from('<I', raw, end + 16)[0]
                    struct.pack_into('<I', raw, end + 16, central + len(extra))
                elif kind in ('flags', 'method'):
                    struct.pack_into('<H', raw, offset + (6 if kind == 'flags' else 8),
                                     1 if kind == 'flags' else zipfile.ZIP_BZIP2)
                elif kind == 'data-descriptor':
                    struct.pack_into('<H', raw, offset + 6, 8)
                    central = raw.rfind(b'PK\x01\x02')
                    struct.pack_into('<H', raw, central + 8, 8)
                elif kind == 'name':
                    raw[offset + 30] = ord('x')
                else:
                    position = {'crc': 14, 'compressed-size': 18, 'size': 22}[kind]
                    value = struct.unpack_from('<I', raw, offset + position)[0]
                    struct.pack_into('<I', raw, offset + position, value + 1)
                archive.write_bytes(raw)
                with zipfile.ZipFile(archive) as zipped:
                    current = zipped.getinfo(info.filename)
                    self.assertEqual(current.extra, b'')
                    self.assertEqual(current.flag_bits, 8 if kind == 'data-descriptor' else info.flag_bits)
                    self.assertEqual(current.compress_type, info.compress_type)
                # The existing ZIP reader also rejects a conflicting local name.
                errors = (ValueError, zipfile.BadZipFile) if kind == 'name' else ValueError
                with self.assertRaisesRegex(errors, 'archive member metadata|name'):
                    validate_review(self.target(), root=self.root)
                self.assertEqual(archive.read_bytes(), raw)

    def test_terminal_cli_build_and_read_only_verification_preserve_the_archive(self):
        args = [sys.executable, '-m', 'tools.build_service_offer_review', '--output-dir', str(self.target())]
        built = subprocess.run(args, cwd=ROOT, capture_output=True, text=True, timeout=20)
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        report = json.loads(built.stdout)
        before = (self.target() / ARCHIVE).read_bytes()
        verified = subprocess.run(args + ['--verify-only'], cwd=ROOT, capture_output=True, text=True, timeout=20)
        self.assertEqual(verified.returncode, 0, verified.stdout + verified.stderr)
        self.assertEqual(json.loads(verified.stdout)['archive_sha256'], report['archive_sha256'])
        self.assertEqual((self.target() / ARCHIVE).read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
