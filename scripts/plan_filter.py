"""Answer the trip-plan requests of the app, and send OTP one fixed query.

The OTP GraphQL API answers any query, and one small query can make OTP
build an answer of more than 100 MB. This filter is between the web server
and OTP. A request to the filter holds a start, an end, a time, and two
switches, and nothing else. The filter checks these values, puts them into the query
below, and sends that query to OTP on the loopback address. The two place
labels are the only text of a visitor that OTP reads.

Request:   POST /otp/plan with Content-Type: application/json
           {"from": {"label": "Ponce City Market", "lat": 33.7726, "lon": -84.3655},
            "to": {"label": "Pittsburgh Yards", "lat": 33.7284, "lon": -84.404},
            "time": "2026-12-07T10:00:00-05:00",
            "beltline": true, "infill": true}
           "beltline" is false for trips without Beltline rail. "infill" is
           false for trips on MARTA rail without the infill stations. A
           request can omit each of the two, and then it is true.
Response:  the JSON answer of OTP to PLAN_QUERY. If the filter refuses the
           request or OTP gives no answer, the response is {"error": "..."}
           with an HTTP status of 400 or more.

The filter listens on the loopback address only. It needs Python 3.9 or
later and no package. scripts/dev_server.py uses the same code.

Run with:  python3 scripts/plan_filter.py [--port 8081] [--otp URL] [--max-active 4]
Check with:  python3 scripts/test_plan_filter.py
"""
import argparse
import http.client
import json
import re
import sys
import threading
import urllib.error
import urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PATH = "/otp/plan"
OTP_URL = "http://127.0.0.1:8080/otp/gtfs/v1"

# app/app.js reads the fields of this query. Change both files together.
PLAN_QUERY = """
query Plan($origin: PlanLabeledLocationInput!, $destination: PlanLabeledLocationInput!, $time: OffsetDateTime!, $exclude: [TransitFilterSelectInput!]) {
  planConnection(origin: $origin, destination: $destination, dateTime: { earliestDeparture: $time }, first: 5,
                 preferences: { transit: { filters: [{ exclude: $exclude }] } }) {
    routingErrors { code description }
    edges {
      node {
        start end duration walkDistance numberOfTransfers
        legs {
          mode duration distance headsign transitLeg interlineWithPreviousLeg
          start { scheduledTime }
          end { scheduledTime }
          from { name lat lon }
          to { name lat lon }
          route { gtfsId shortName longName color textColor agency { name } }
          legGeometry { points }
        }
      }
    }
  }
}"""

# The graph holds each MARTA rail trip two times: with the infill stations and
# without them. scripts/patch_marta.py writes the two sets and checks this list.
RAIL_WITH_INFILL = ["MARTA:30149", "MARTA:30150", "MARTA:30151", "MARTA:30152"]
RAIL_TODAY = [f"{route}_TODAY" for route in RAIL_WITH_INFILL]
BELTLINE_AGENCY = "BLR:BLR"

MAX_REQUEST = 4096  # bytes. A request of the app is approximately 200 bytes.
MAX_ANSWER = 2 * 1024 * 1024  # bytes. An answer with 5 trips is 40 KB to 250 KB.
MAX_LABEL = 200  # characters
OTP_TIMEOUT = 15  # seconds. OTP stops its own work after server.apiProcessingTimeout.
TIME_FORM = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d")


class Refused(Exception):
    """The filter does not pass this request on."""

    def __init__(self, status, reason):
        super().__init__(reason)
        self.status = status
        self.reason = reason


def _no_constant(name):
    raise ValueError(f"{name} is not a number that the filter accepts")


def _coordinate(number, limit, name):
    # bool is a subclass of int, and JSON true is not a coordinate.
    if isinstance(number, bool) or not isinstance(number, (int, float)):
        raise Refused(400, f'"{name}" must be a number')
    # A NaN is not equal to itself. The limit also refuses an infinite value.
    if number != number or abs(number) > limit:
        raise Refused(400, f'"{name}" must be from -{limit} to {limit}')
    return round(float(number), 6)


def _place(value, name):
    if not isinstance(value, dict) or set(value) != {"label", "lat", "lon"}:
        raise Refused(400, f'"{name}" must have "label", "lat", and "lon", and nothing else')
    label = value["label"]
    if not isinstance(label, str) or len(label) > MAX_LABEL:
        raise Refused(400, f'the label of "{name}" must be text of {MAX_LABEL} characters or fewer')
    try:
        label.encode("utf-8")
    except UnicodeEncodeError:
        raise Refused(400, f'the label of "{name}" is not valid text') from None
    return {
        "label": label,
        "location": {"coordinate": {
            "latitude": _coordinate(value["lat"], 90, f"{name}.lat"),
            "longitude": _coordinate(value["lon"], 180, f"{name}.lon"),
        }},
    }


def _time(value):
    if not isinstance(value, str) or not TIME_FORM.fullmatch(value):
        raise Refused(400, '"time" must have the form 2026-12-07T10:00:00-05:00')
    try:
        datetime.fromisoformat(value)
    except ValueError:
        raise Refused(400, '"time" is not a date and a time that exist') from None
    return value


def _switch(request, name):
    # An open page of an older version of the app sends no switches.
    value = request.get(name, True)
    if not isinstance(value, bool):
        raise Refused(400, f'"{name}" must be true or false')
    return value


def _exclude(beltline, infill):
    exclude = [{"routes": RAIL_TODAY if infill else RAIL_WITH_INFILL}]
    if not beltline:
        exclude.append({"agencies": [BELTLINE_AGENCY]})
    return exclude


def to_query(body):
    """Check the body of a request and make the request to OTP from it.

    body: the bytes of the request body.
    Returns the bytes of a GraphQL request with PLAN_QUERY and the checked
    values as its variables.
    Raises Refused with status 400 if the body is not a start, an end, a
    time, and the two switches in the form that the module text shows.
    """
    try:
        request = json.loads(body.decode("utf-8"), parse_constant=_no_constant)
    except (ValueError, RecursionError):
        raise Refused(400, "the body must be JSON") from None
    if not isinstance(request, dict) or set(request) - {"beltline", "infill"} != {"from", "to", "time"}:
        raise Refused(400, 'the body must have "from", "to", and "time", can have "beltline" and "infill", '
                           'and nothing else')
    variables = {
        "origin": _place(request["from"], "from"),
        "destination": _place(request["to"], "to"),
        "time": _time(request["time"]),
        "exclude": _exclude(_switch(request, "beltline"), _switch(request, "infill")),
    }
    # The default of json.dumps writes ASCII only.
    return json.dumps({"query": PLAN_QUERY, "variables": variables}).encode("ascii")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


# No proxy from the environment and no redirect: the request goes to OTP only.
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)


def ask_otp(otp_url, query):
    """Send one request to OTP and return the bytes of its answer.

    Raises Refused with status 502 if OTP does not answer in OTP_TIMEOUT
    seconds, answers with a status that is not 200, or answers with more
    than MAX_ANSWER bytes.
    """
    request = urllib.request.Request(
        otp_url, data=query, method="POST", headers={"Content-Type": "application/json"})
    try:
        with _OPENER.open(request, timeout=OTP_TIMEOUT) as response:
            answer = response.read(MAX_ANSWER + 1)
    except urllib.error.HTTPError as error:
        error.close()
        raise Refused(502, f"OTP answered with HTTP {error.code}") from None
    except (OSError, http.client.HTTPException):
        raise Refused(502, "OTP did not answer") from None
    if len(answer) > MAX_ANSWER:
        raise Refused(502, "the answer of OTP is too large")
    return answer


def read_body(method, path, paths, headers, body_file):
    """Check the head of a request and return the bytes of its body.

    paths: the paths that the service answers.
    Raises Refused if the request is not a JSON POST to one of the paths, or
    if its body is larger than MAX_REQUEST.
    """
    if path not in paths:
        raise Refused(404, "not found")
    if method != "POST":
        raise Refused(405, "use POST")
    if headers.get("Content-Type", "").split(";")[0].strip().lower() != "application/json":
        raise Refused(415, "the Content-Type must be application/json")
    length = headers.get("Content-Length", "")
    if not (length.isascii() and length.isdigit()):
        raise Refused(411, "the request needs a Content-Length")
    if int(length) > MAX_REQUEST:
        raise Refused(413, f"the body must be {MAX_REQUEST} bytes or fewer")
    try:
        return body_file.read(int(length))
    except OSError:
        raise Refused(408, "the body did not arrive in time") from None


class Filter:
    """The check of trip-plan requests in front of one OTP server.

    otp_url: the URL of the OTP GraphQL API.
    max_active: the number of requests that OTP works on at one time, at
    most. The filter refuses a request above that number with status 503.
    It does not hold the request in a queue.
    """

    def __init__(self, otp_url=OTP_URL, max_active=4):
        self.otp_url = otp_url
        self.active = threading.BoundedSemaphore(max_active)

    def answer(self, method, path, headers, body_file):
        """Answer one HTTP request.

        method, path: the request line. headers: an object with get(), as
        http.server gives it. body_file: a file to read the body from.
        Returns (status, body): the HTTP status and the bytes of a JSON
        body. With status 200 the body is the answer of OTP. With each other
        status it is {"error": "..."}. The method raises no error for a bad
        request.
        """
        try:
            body = read_body(method, path, {PATH}, headers, body_file)
            query = to_query(body)
            if not self.active.acquire(blocking=False):
                raise Refused(503, "the trip planner is busy")
            try:
                return 200, ask_otp(self.otp_url, query)
            finally:
                self.active.release()
        except Refused as refused:
            status, reason = refused.status, refused.reason
        except Exception as error:
            status, reason = 500, f"the filter failed ({type(error).__name__})"
        if status >= 500:
            # Keep the values of a request out of the log: they are the places of a visitor.
            print(f"plan filter: {status} {reason}", file=sys.stderr, flush=True)
        return status, json.dumps({"error": reason}).encode("ascii")


def respond(handler, plan_filter):
    """Answer the current request of an http.server handler through a Filter.

    handler: a BaseHTTPRequestHandler in one of its do_ methods.
    plan_filter: the Filter that checks the request and asks OTP.
    """
    status, body = plan_filter.answer(handler.command, handler.path, handler.headers, handler.rfile)
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    if status == 503:
        handler.send_header("Retry-After", "2")
    handler.end_headers()
    handler.wfile.write(body)


class Handler(BaseHTTPRequestHandler):
    """The HTTP handler of the filter. Set plan_filter to a Filter before use."""

    server_version = "plan-filter"
    sys_version = ""
    timeout = 10  # seconds for a client to send its request
    plan_filter = None

    def reply(self):
        respond(self, self.plan_filter)

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = reply

    def log_message(self, format, *args):
        # No access log: a request holds the places that a visitor selects.
        pass


class Server(ThreadingHTTPServer):
    """An HTTP server with one thread for each request."""

    daemon_threads = True


def main():
    """Serve the filter on the loopback address until the process stops."""
    parser = argparse.ArgumentParser(description="Pass trip-plan requests to OTP as one fixed query.")
    parser.add_argument("--port", type=int, default=8081, help="port on the loopback address (default 8081)")
    parser.add_argument("--otp", default=OTP_URL, help=f"URL of the OTP GraphQL API (default {OTP_URL})")
    parser.add_argument("--max-active", type=int, default=4,
                        help="requests that OTP works on at one time, at most (default 4)")
    args = parser.parse_args()
    Handler.plan_filter = Filter(args.otp, args.max_active)
    server = Server(("127.0.0.1", args.port), Handler)
    print(f"plan filter: http://127.0.0.1:{args.port}{PATH} -> {args.otp}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
