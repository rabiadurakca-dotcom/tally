#!/usr/bin/env python3
"""Laptop-only web server for working on tally. Standard library only.

It does three jobs, the same three a real web server has to do in production:
  1. serve the static files in web/
  2. answer /p/<id> with web/poll.html (poll pages are client-side routes)
  3. forward everything under /api/ to the API (default http://127.0.0.1:8000)

    python scripts/devserver.py            # then open http://127.0.0.1:8080
    API_URL=http://127.0.0.1:9000 python scripts/devserver.py

NOT for production: single-threaded proxying, no TLS, no limits, no security headers.
"""

import http.client
import os
import re
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "web")
API = urlsplit(os.environ.get("API_URL", "http://127.0.0.1:8000"))
PORT = int(os.environ.get("PORT", "8080"))
POLL_ROUTE = re.compile(r"^/p/\d+/?$")
HOP_BY_HOP = {"connection", "keep-alive", "transfer-encoding", "te", "trailer", "upgrade", "proxy-authorization"}


class DevHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=ROOT, **kwargs)

    def _proxy(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else None
        headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP_BY_HOP | {"host"}}
        headers["X-Forwarded-For"] = self.client_address[0]
        conn = http.client.HTTPConnection(API.hostname, API.port or 80, timeout=10)
        try:
            conn.request(self.command, self.path, body=body, headers=headers)
            upstream = conn.getresponse()
            data = upstream.read()
        except OSError as exc:
            self.send_error(502, f"API not reachable at {API.geturl()}: {exc}")
            return
        finally:
            conn.close()
        self.send_response(upstream.status)
        for key, value in upstream.getheaders():
            if key.lower() not in HOP_BY_HOP | {"content-length", "server", "date"}:
                self.send_header(key, value)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def _route(self):
        if self.path.startswith("/api/"):
            return self._proxy()
        if POLL_ROUTE.match(self.path.split("?", 1)[0]):
            self.path = "/poll.html"
        if self.command in ("GET", "HEAD"):
            return super().do_GET() if self.command == "GET" else super().do_HEAD()
        self.send_error(405)

    do_GET = do_HEAD = do_POST = do_DELETE = do_PUT = do_PATCH = _route


if __name__ == "__main__":
    print(f"tally dev server on http://127.0.0.1:{PORT}  (static: web/, /api/ -> {API.geturl()})", file=sys.stderr)
    ThreadingHTTPServer(("127.0.0.1", PORT), DevHandler).serve_forever()
