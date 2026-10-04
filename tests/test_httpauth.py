import unittest

from engine.httpauth import is_allowed_host, is_allowed_origin, token_ok


class HttpAuthTests(unittest.TestCase):
    def test_loopback_host_pin(self):
        for h in ['127.0.0.1:8765', 'localhost:8765', '[::1]:8765', '::1']:
            self.assertTrue(is_allowed_host(h), h)
        for h in ['evil.example:8765', '127.0.0.1.evil.example', '', '0.0.0.0:8765']:
            self.assertFalse(is_allowed_host(h), h)

    def test_origin_pin(self):
        self.assertTrue(is_allowed_origin(None, 8765))
        self.assertTrue(is_allowed_origin('http://127.0.0.1:8765', 8765))
        self.assertTrue(is_allowed_origin('http://localhost:8765', 8765))
        self.assertFalse(is_allowed_origin('https://localhost:8765', 8765))
        self.assertFalse(is_allowed_origin('http://evil.example:8765', 8765))
        self.assertFalse(is_allowed_origin('null', 8765))

    def test_token_compare(self):
        self.assertTrue(token_ok('a' * 24, 'a' * 24))
        self.assertFalse(token_ok('a' * 24, 'b' * 24))
        self.assertFalse(token_ok('', 'a' * 24))


if __name__ == '__main__':
    unittest.main()