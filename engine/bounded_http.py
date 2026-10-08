from __future__ import annotations

import os
import threading
from http.server import ThreadingHTTPServer


class BoundedThreadingHTTPServer(ThreadingHTTPServer):
    """ThreadingHTTPServer with a hard cap on simultaneous request threads.

    The stock ThreadingHTTPServer creates a new thread for every request. Repeated local
    polling or slow clients can therefore exhaust process/Windows thread resources. This
    server closes excess connections instead of attempting unbounded thread creation.
    """

    daemon_threads = True
    block_on_close = False
    request_queue_size = 64

    def __init__(self, server_address, RequestHandlerClass, bind_and_activate=True):
        requested = int(os.environ.get('ULTRON_HTTP_MAX_THREADS', '12') or 12)
        self.max_request_threads = max(4, min(32, requested))
        self._request_slots = threading.BoundedSemaphore(self.max_request_threads)
        self.rejected_requests = 0
        super().__init__(server_address, RequestHandlerClass, bind_and_activate=bind_and_activate)

    def process_request(self, request, client_address):
        if not self._request_slots.acquire(blocking=False):
            self.rejected_requests += 1
            try:
                request.close()
            except Exception:
                pass
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self._request_slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._request_slots.release()
