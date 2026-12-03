"""Loopback-only HTTP fixture. It has no production mode or external dependencies."""
import json
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class SeedIndex(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path not in ("/available", "/busy", "/slow"):
            self.send_error(404)
            return
        if self.path == "/slow":
            time.sleep(1.5)
        busy = self.path == "/busy"
        body = json.dumps({"state": "busy"} if busy else {"available": 0}).encode("utf-8")
        try:
            self.send_response(503 if busy else 200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
            if self.path != "/slow":
                raise

    def log_message(self, fmt, *args):
        pass


@contextmanager
def running_index():
    with ThreadingHTTPServer(("127.0.0.1", 0), SeedIndex) as server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            thread.join()
