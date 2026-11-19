"""Serve the app and pass /otp/ requests to the local OTP server.

The app and the OTP API then have the same origin, as they will have behind
a reverse proxy on a real host. For development only.

Run with:  python3 scripts/dev_server.py [port]
"""
import sys
import urllib.error
import urllib.request
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

APP = Path(__file__).resolve().parent.parent / "app"
OTP = "http://localhost:8080"


class Handler(SimpleHTTPRequestHandler):
    def proxy(self):
        length = int(self.headers.get("Content-Length") or 0)
        request = urllib.request.Request(
            OTP + self.path,
            data=self.rfile.read(length) if length else None,
            method=self.command,
            headers={k: v for k, v in self.headers.items() if k.lower() in ("content-type", "accept")},
        )
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                status, body = response.status, response.read()
                content_type = response.headers.get("Content-Type", "application/json")
        except urllib.error.HTTPError as e:
            status, body, content_type = e.code, e.read(), e.headers.get("Content-Type", "text/plain")
        except OSError as e:
            status, body, content_type = 502, f"OTP is not reachable at {OTP}: {e}".encode(), "text/plain"
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/otp/"):
            self.proxy()
        else:
            super().do_GET()

    def do_POST(self):
        if self.path.startswith("/otp/"):
            self.proxy()
        else:
            self.send_error(405)

    def end_headers(self):
        # A browser must not keep an old copy of the app during development.
        if not self.path.startswith("/otp/"):
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    print(f"app: http://localhost:{port}   OTP: {OTP}")
    ThreadingHTTPServer(("127.0.0.1", port), partial(Handler, directory=str(APP))).serve_forever()
