"""Check scripts/plan_filter.py against a stand-in for OTP. No OTP server is necessary.

Run with:  python3 scripts/test_plan_filter.py
"""
import io
import json
import socket
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import plan_filter

GOOD = {
    "from": {"label": "Ponce City Market", "lat": 33.7726, "lon": -84.3655},
    "to": {"label": "Pittsburgh Yards", "lat": 33.7284, "lon": -84.404},
    "time": "2026-12-07T10:00:00-05:00",
}
JSON_HEADERS = {"Content-Type": "application/json"}


class FakeOtp(BaseHTTPRequestHandler):
    """Answer as the test sets it, and keep each request body."""

    requests = []
    status = 200
    answer = b'{"data": {"planConnection": {"edges": [], "routingErrors": []}}}'
    # A test clears this event to hold each answer, and sets it to let them go.
    release = threading.Event()

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        FakeOtp.requests.append(json.loads(body))
        FakeOtp.release.wait(5)
        self.send_response(FakeOtp.status)
        self.send_header("Content-Length", str(len(FakeOtp.answer)))
        self.end_headers()
        self.wfile.write(FakeOtp.answer)

    def log_message(self, format, *args):
        pass


def serve(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


class PlanFilterTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.otp = serve(FakeOtp)
        cls.otp_url = f"http://127.0.0.1:{cls.otp.server_port}/otp/gtfs/v1"

    @classmethod
    def tearDownClass(cls):
        cls.otp.shutdown()
        cls.otp.server_close()

    def setUp(self):
        FakeOtp.requests = []
        FakeOtp.status = 200
        FakeOtp.answer = PlanFilterTest.default_answer
        FakeOtp.release.set()
        self.filter = plan_filter.Filter(self.otp_url, max_active=1)

    default_answer = FakeOtp.answer

    def ask(self, body, method="POST", path=plan_filter.PATH, headers=JSON_HEADERS, length=None):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        headers = dict(headers)
        headers["Content-Length"] = str(len(body) if length is None else length)
        status, answer = self.filter.answer(method, path, headers, io.BytesIO(body))
        return status, json.loads(answer)

    def assertRefused(self, status, body, **kwargs):
        got, answer = self.ask(body, **kwargs)
        self.assertEqual(got, status, answer)
        self.assertIn("error", answer)
        self.assertEqual(FakeOtp.requests, [], "a refused request went to OTP")

    def changed(self, **parts):
        request = json.loads(json.dumps(GOOD))
        for key, value in parts.items():
            target = request
            *path, last = key.split("__")
            for step in path:
                target = target[step]
            target[last] = value
        return request

    def test_good_request_goes_to_otp_as_the_fixed_query(self):
        status, answer = self.ask(GOOD)
        self.assertEqual(status, 200)
        self.assertEqual(answer, json.loads(self.default_answer))
        self.assertEqual(len(FakeOtp.requests), 1)
        sent = FakeOtp.requests[0]
        self.assertEqual(set(sent), {"query", "variables"})
        self.assertEqual(sent["query"], plan_filter.PLAN_QUERY)
        self.assertEqual(sent["variables"], {
            "origin": {"label": "Ponce City Market",
                       "location": {"coordinate": {"latitude": 33.7726, "longitude": -84.3655}}},
            "destination": {"label": "Pittsburgh Yards",
                            "location": {"coordinate": {"latitude": 33.7284, "longitude": -84.404}}},
            "time": "2026-12-07T10:00:00-05:00",
            "exclude": [{"routes": plan_filter.RAIL_TODAY}],
        })

    def test_switches_select_what_otp_leaves_out(self):
        today = {"routes": plan_filter.RAIL_TODAY}
        with_infill = {"routes": plan_filter.RAIL_WITH_INFILL}
        beltline = {"agencies": [plan_filter.BELTLINE_AGENCY]}
        for switches, exclude in (
            ({"beltline": True, "infill": True}, [today]),
            ({"beltline": False, "infill": True}, [today, beltline]),
            ({"beltline": True, "infill": False}, [with_infill]),
            ({"beltline": False, "infill": False}, [with_infill, beltline]),
            ({"infill": False}, [with_infill]),
        ):
            with self.subTest(switches=switches):
                FakeOtp.requests = []
                self.assertEqual(self.ask(dict(GOOD, **switches))[0], 200)
                self.assertEqual(FakeOtp.requests[0]["variables"]["exclude"], exclude)

    def test_wrong_switches_are_refused(self):
        for name in ("beltline", "infill"):
            for value in (None, 0, 1, "false", [], {}):
                with self.subTest(name=name, value=value):
                    self.assertRefused(400, dict(GOOD, **{name: value}))

    def test_coordinates_are_rounded(self):
        self.ask(self.changed(from__lat=33.123456789, from__lon=-84))
        coordinate = FakeOtp.requests[0]["variables"]["origin"]["location"]["coordinate"]
        self.assertEqual(coordinate, {"latitude": 33.123457, "longitude": -84.0})

    def test_label_with_quotes_and_other_scripts_stays_data(self):
        label = 'A "place" \\ } query { routes } é中'
        self.ask(self.changed(to__label=label))
        sent = FakeOtp.requests[0]
        self.assertEqual(sent["query"], plan_filter.PLAN_QUERY)
        self.assertEqual(sent["variables"]["destination"]["label"], label)

    def test_a_graphql_request_is_refused(self):
        self.assertRefused(400, {"query": "{routes{gtfsId patterns{code}}}"})
        self.assertRefused(400, dict(GOOD, query="{routes{gtfsId}}"))
        self.assertRefused(400, dict(GOOD, variables={}))

    def test_wrong_shapes_are_refused(self):
        for body in (
            [], "text", 5, None, {},
            {"from": GOOD["from"], "to": GOOD["to"]},
            self.changed(**{"from": [33.7, -84.3]}),
            self.changed(from__extra=1),
            {"from": {"lat": 33.7, "lon": -84.3}, "to": GOOD["to"], "time": GOOD["time"]},
        ):
            with self.subTest(body=body):
                self.assertRefused(400, body)

    def test_wrong_coordinates_are_refused(self):
        for value in ("33.7", True, None, [33.7], {"v": 1}, 90.0001, -91, 1e308, 10 ** 400):
            with self.subTest(lat=value):
                self.assertRefused(400, self.changed(from__lat=value))
        for value in (180.5, -181, "x", False):
            with self.subTest(lon=value):
                self.assertRefused(400, self.changed(to__lon=value))
        for literal in (b"NaN", b"Infinity", b"-Infinity", b"1e999"):
            with self.subTest(literal=literal):
                body = json.dumps(GOOD).encode().replace(b"33.7726", literal)
                self.assertRefused(400, body)

    def test_wrong_labels_are_refused(self):
        for value in (5, None, ["a"], "x" * (plan_filter.MAX_LABEL + 1)):
            with self.subTest(label=str(value)[:20]):
                self.assertRefused(400, self.changed(from__label=value))
        lone_surrogate = json.dumps(GOOD).encode().replace(b"Ponce City Market", b"\\ud800")
        self.assertRefused(400, lone_surrogate)

    def test_longest_label_is_accepted(self):
        status, _ = self.ask(self.changed(from__label="x" * plan_filter.MAX_LABEL))
        self.assertEqual(status, 200)

    def test_wrong_times_are_refused(self):
        for value in (None, 5, "", "now", "2026-12-07", "2026-12-07T10:00:00", "2026-12-07T10:00:00Z",
                      "2026-13-07T10:00:00-05:00", "2026-12-07T25:00:00-05:00",
                      "2026-12-07T10:00:00-05:00 ", "2026-12-07T10:00:00-05:00\n"):
            with self.subTest(time=value):
                self.assertRefused(400, self.changed(time=value))

    def test_body_that_is_not_json_is_refused(self):
        for body in (b"", b"{", b"\xff\xfe", b"[" * 3000, b'{"from": ' * 400):
            with self.subTest(body=body[:12]):
                self.assertRefused(400, body)

    def test_http_form_is_checked(self):
        self.assertRefused(404, GOOD, path="/otp/gtfs/v1")
        self.assertRefused(404, GOOD, path="/otp/plan/")
        self.assertRefused(404, GOOD, path="/otp/plan?x=1")
        self.assertRefused(405, GOOD, method="GET")
        self.assertRefused(405, GOOD, method="OPTIONS")
        self.assertRefused(415, GOOD, headers={"Content-Type": "text/plain"})
        self.assertRefused(415, GOOD, headers={})
        self.assertRefused(411, GOOD, length="")
        self.assertRefused(411, GOOD, length="-5")
        self.assertRefused(413, GOOD, length=plan_filter.MAX_REQUEST + 1)

    def test_content_type_with_charset_is_accepted(self):
        status, _ = self.ask(GOOD, headers={"Content-Type": "application/json; charset=utf-8"})
        self.assertEqual(status, 200)

    def test_large_answer_of_otp_is_not_passed_on(self):
        FakeOtp.answer = b" " * (plan_filter.MAX_ANSWER + 1)
        status, answer = self.ask(GOOD)
        self.assertEqual(status, 502)
        self.assertIn("error", answer)

    def test_error_status_of_otp_gives_502(self):
        FakeOtp.status = 500
        status, answer = self.ask(GOOD)
        self.assertEqual(status, 502)
        self.assertNotIn("data", answer)

    def test_otp_that_is_not_there_gives_502(self):
        closed = ThreadingHTTPServer(("127.0.0.1", 0), FakeOtp)
        port = closed.server_port
        closed.server_close()
        self.filter = plan_filter.Filter(f"http://127.0.0.1:{port}/otp/gtfs/v1")
        status, _ = self.ask(GOOD)
        self.assertEqual(status, 502)

    def test_request_above_the_limit_of_active_requests_gets_503(self):
        FakeOtp.release.clear()
        first = {}
        thread = threading.Thread(target=lambda: first.update(result=self.ask(GOOD)))
        thread.start()
        try:
            # Wait until OTP has the first request.
            for _ in range(200):
                if FakeOtp.requests:
                    break
                threading.Event().wait(0.01)
            status, _ = self.ask(GOOD)
            self.assertEqual(status, 503)
            self.assertEqual(len(FakeOtp.requests), 1)
        finally:
            FakeOtp.release.set()
            thread.join(10)
        self.assertEqual(first["result"][0], 200)
        # The place is free again.
        self.assertEqual(self.ask(GOOD)[0], 200)

    def test_over_http(self):
        plan_filter.Handler.plan_filter = self.filter
        server = serve(plan_filter.Handler)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"

        def call(path, data=None, headers=None):
            request = urllib.request.Request(base + path, data=data, headers=headers or {})
            try:
                with urllib.request.urlopen(request, timeout=10) as response:
                    return response.status, response.headers, response.read()
            except urllib.error.HTTPError as error:
                with error:
                    return error.code, error.headers, error.read()

        status, headers, body = call(plan_filter.PATH, json.dumps(GOOD).encode(), JSON_HEADERS)
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "application/json")
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(json.loads(body), json.loads(self.default_answer))

        status, _, body = call("/otp/gtfs/v1", b'{"query": "{routes{gtfsId}}"}', JSON_HEADERS)
        self.assertEqual(status, 404)
        self.assertIn("error", json.loads(body))

        status, _, _ = call(plan_filter.PATH)
        self.assertEqual(status, 405)
        self.assertEqual(len(FakeOtp.requests), 1)

    def test_body_that_does_not_arrive_gets_408(self):
        class Impatient(plan_filter.Handler):
            timeout = 0.3

        Impatient.plan_filter = self.filter
        server = serve(Impatient)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        with socket.create_connection(("127.0.0.1", server.server_port), timeout=10) as client:
            client.sendall(b"POST /otp/plan HTTP/1.1\r\nContent-Type: application/json\r\n"
                           b"Content-Length: 100\r\n\r\n{")
            reply = client.recv(200)
        self.assertTrue(reply.startswith(b"HTTP/1.0 408 "), reply)
        self.assertEqual(FakeOtp.requests, [])


if __name__ == "__main__":
    unittest.main()
