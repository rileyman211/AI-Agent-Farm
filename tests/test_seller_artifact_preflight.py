import io
import zipfile
import unittest
from tools.seller_artifact_preflight import inspect_zip


def zipped(files):
    b=io.BytesIO()
    with zipfile.ZipFile(b,'w',zipfile.ZIP_DEFLATED) as z:
        for name,content in files.items():z.writestr(name,content)
    return b.getvalue()


class PreflightTests(unittest.TestCase):
    def test_good_archive(self):
        self.assertTrue(inspect_zip(zipped({'buyer/info.txt':'Fine','buyer/design.svg':'<svg/>','buyer/photo.png':b'fake'}))['passed'])

    def test_path_traversal(self):
        with self.assertRaises(ValueError):inspect_zip(zipped({'../outside.txt':'x'}))

    def test_absolute(self):
        with self.assertRaises(ValueError):inspect_zip(zipped({'/etc/passwd.txt':'x'}))

    def test_executable(self):
        with self.assertRaises(ValueError):inspect_zip(zipped({'payload.exe':'oops'}))

    def test_credentials(self):
        with self.assertRaises(ValueError):inspect_zip(zipped({'my_private.txt':b'-----BEGIN OPENSSH PRIVATE KEY-----'}))

    def test_nested_archive(self):
        self.assertEqual(inspect_zip(zipped({'inner.zip':zipped({'readme.txt':'okay'})}))['files'],2)


if __name__=='__main__':unittest.main()
