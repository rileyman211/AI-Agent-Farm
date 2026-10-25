"""Real source drafts and local ZIPs must preserve offer and commercial truth."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

from engine.review_context import ReviewContext
from tools.build_service_offer_review import (ARCHIVE, EXPECTED, MANIFEST, PACKET,
                                              build_review, validate_review)
from tests import test_engine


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
            plan.write_text('Synthetic VECTOR scope fixture; no demand or sale evidence.\n')
            review = ReviewContext(case.workspace, mission['id'], stage, mission=mission)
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
