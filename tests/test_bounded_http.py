import unittest
from http.server import BaseHTTPRequestHandler

from engine.bounded_http import BoundedThreadingHTTPServer


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass


class _FakeSocket:
    def __init__(self):
        self.closed = False
    def close(self):
        self.closed = True


class BoundedHTTPTests(unittest.TestCase):
    def test_thread_cap_is_bounded(self):
        server = BoundedThreadingHTTPServer(('127.0.0.1', 0), _Handler)
        try:
            self.assertGreaterEqual(server.max_request_threads, 4)
            self.assertLessEqual(server.max_request_threads, 32)
        finally:
            server.server_close()

    def test_excess_request_is_closed_without_new_thread(self):
        server = BoundedThreadingHTTPServer(('127.0.0.1', 0), _Handler)
        held = 0
        try:
            for _ in range(server.max_request_threads):
                self.assertTrue(server._request_slots.acquire(blocking=False))
                held += 1
            fake = _FakeSocket()
            server.process_request(fake, ('127.0.0.1', 12345))
            self.assertTrue(fake.closed)
            self.assertEqual(server.rejected_requests, 1)
        finally:
            for _ in range(held):
                server._request_slots.release()
            server.server_close()


if __name__ == '__main__':
    unittest.main()
