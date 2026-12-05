"""Serve the app and answer its trip-plan requests through scripts/plan_filter.py.

The app and the trip-plan path then have the same origin, and the same
filter checks each request, as on a real host. The filter asks the local
OTP server. For development only.

Run with:  python3 scripts/dev_server.py [port]
"""
import sys
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import plan_filter

APP = Path(__file__).resolve().parent.parent / "app"
OTP = "http://localhost:8080"
PLAN = plan_filter.Filter(OTP + "/otp/gtfs/v1")


class Handler(SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/otp/"):
            plan_filter.respond(self, PLAN)
        else:
            super().do_GET()

    def do_POST(self):
        if self.path.startswith("/otp/"):
            plan_filter.respond(self, PLAN)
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
