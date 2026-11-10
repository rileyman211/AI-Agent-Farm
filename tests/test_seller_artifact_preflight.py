import io
import unittest
import zipfile
from unittest.mock import patch
from tools import seller_artifact_preflight as f


def zipped(items):
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,'w',zipfile.ZIP_DEFLATED) as archive:
        for name,data in items:
            archive.writestr(name,data)
    return buf.getvalue()


class PreflightTests(unittest.TestCase):
    def test_good(self):
        self.assertEqual(f.inspect_zip(zipped([('buyer/info.txt','ok'),('buyer/design.svg','<svg/>')]))['files'],2)
    def test_nested_counts(self):
        self.assertEqual(f.inspect_zip(zipped([('inner.zip',zipped([('readme.txt','okay')]))]))['files'],2)
    def test_path_traversal(self):
        for bad in ('../outside.txt','a/../b.txt','/abs/file.txt','C:\\temp\\f.txt','a//b.txt'):
            with self.subTest(bad=bad),self.assertRaises(ValueError):f.inspect_zip(zipped([(bad,'x')]))
    def test_executable(self):
        with self.assertRaises(ValueError):f.inspect_zip(zipped([('malware.exe','oops')]))
    def test_credentials(self):
        with self.assertRaises(ValueError):f.inspect_zip(zipped([('secrets.txt',b'-----BEGIN OPENSSH PRIVATE KEY-----')]))
    def test_duplicate_name(self):
        with self.assertRaises(ValueError):f.inspect_zip(zipped([('a.txt','first'),('a.txt','second')]))
    def test_case_alias_duplicate(self):
        with self.assertRaises(ValueError):f.inspect_zip(zipped([('A.txt','first'),('a.txt','second')]))
    def test_aggregate_nested_file_limit(self):
        one=zipped([(f'one{i:03d}.txt','1') for i in range(151)])
        two=zipped([(f'two{i:03d}.txt','2') for i in range(151)])
        with self.assertRaises(ValueError):f.inspect_zip(zipped([('one.zip',one),('two.zip',two)]))
    def test_aggregate_nested_size_limit(self):
        one=zipped([('a.txt','a'*500)])
        two=zipped([('b.txt','b'*500)])
        with patch.object(f,'MAX_BYTES',1100):
            with self.assertRaises(ValueError):f.inspect_zip(zipped([('one.zip',one),('two.zip',two)]))
    def test_archive_depth_limit(self):
        d=zipped([('a.txt','a')])
        for i in range(3):d=zipped([('wrapped.zip',d)])
        with self.assertRaises(ValueError):f.inspect_zip(d)

if __name__=='__main__':unittest.main()