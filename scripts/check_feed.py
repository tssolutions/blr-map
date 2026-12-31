"""Check the Beltline rail GTFS feed in feed/ and print a summary.

The checks cover what the feed promises: valid references, times that go
forward, a train on each route every headway through the service day, an
even gap where two routes share the track, and stops that sit on the track
line. The exit status is 1 if a check fails.

Run with:  python3 scripts/check_feed.py
"""
import csv
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FEED = ROOT / "feed"
# West, south, east, north: the City of Atlanta with a margin.
BBOX = (-84.56, 33.64, -84.28, 33.89)
MAX_STOP_TO_LINE_M = 30
# The study promises a train every 10 minutes where two routes share the track.
MAX_UNEVEN_S = 30

errors = []


def fail(message):
    errors.append(message)
    print("FAIL:", message)


def table(name):
    with open(FEED / name, newline="") as f:
        return list(csv.DictReader(f))


def seconds(text):
    h, m, s = (int(p) for p in text.split(":"))
    return h * 3600 + m * 60 + s


def metres(a, b):
    k = math.cos(math.radians(33.76))
    return math.hypot((a[0] - b[0]) * 111320 * k, (a[1] - b[1]) * 110950)


def point_to_line(p, line):
    best = float("inf")
    for a, b in zip(line, line[1:]):
        k = math.cos(math.radians(33.76))
        ax, ay, bx, by, px, py = a[0] * k, a[1], b[0] * k, b[1], p[0] * k, p[1]
        dx, dy = bx - ax, by - ay
        t = 0 if dx == dy == 0 else max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
        best = min(best, math.hypot((px - ax - t * dx) * 111320, (py - ay - t * dy) * 110950))
    return best


def main():
    service = json.load(open(FEED / "src" / "service.json"))
    headway = service["headway_minutes"] * 60
    first, last = seconds(service["first_time"]), seconds(service["last_time"])

    stops = {r["stop_id"]: r for r in table("stops.txt")}
    routes = {r["route_id"]: r for r in table("routes.txt")}
    trips = {r["trip_id"]: r for r in table("trips.txt")}
    services = {r["service_id"] for r in table("calendar.txt")}
    shapes = defaultdict(list)
    for r in table("shapes.txt"):
        shapes[r["shape_id"]].append((int(r["shape_pt_sequence"]), float(r["shape_pt_lon"]), float(r["shape_pt_lat"])))
    shapes = {k: [(lon, lat) for _, lon, lat in sorted(v)] for k, v in shapes.items()}
    by_trip = defaultdict(list)
    for r in table("stop_times.txt"):
        by_trip[r["trip_id"]].append(r)

    for s in stops.values():
        lon, lat = float(s["stop_lon"]), float(s["stop_lat"])
        if not (BBOX[0] <= lon <= BBOX[2] and BBOX[1] <= lat <= BBOX[3]):
            fail(f"stop {s['stop_id']} is outside Atlanta")

    used_stops = set()
    calls = defaultdict(list)  # (route, direction, stop) -> times
    phases = defaultdict(dict)  # (stop, next stop) -> {route: departure within a headway}
    for trip_id, t in trips.items():
        if t["route_id"] not in routes:
            fail(f"trip {trip_id} has an unknown route")
        if t["service_id"] not in services:
            fail(f"trip {trip_id} has an unknown service")
        if t["shape_id"] not in shapes:
            fail(f"trip {trip_id} has an unknown shape")
        rows = sorted(by_trip.get(trip_id, []), key=lambda r: int(r["stop_sequence"]))
        if len(rows) < 2:
            fail(f"trip {trip_id} has fewer than two stops")
        prev_time, prev_dist = -1, -1
        for r in rows:
            if r["stop_id"] not in stops:
                fail(f"trip {trip_id} calls at an unknown stop {r['stop_id']}")
                continue
            used_stops.add(r["stop_id"])
            when, dist = seconds(r["departure_time"]), float(r["shape_dist_traveled"])
            if seconds(r["arrival_time"]) > when or when <= prev_time or dist <= prev_dist:
                fail(f"trip {trip_id} does not go forward at stop {r['stop_id']}")
            if not first <= when <= last:
                fail(f"trip {trip_id} runs outside the service day at {r['stop_id']}")
            prev_time, prev_dist = when, dist
            # The last call of a lap at the terminal is an arrival only.
            if r is not rows[-1] or len(rows) == 1:
                calls[(t["route_id"], t["direction_id"], r["stop_id"])].append(when)
        for a, b in zip(rows, rows[1:]):
            phases[(a["stop_id"], b["stop_id"])][t["route_id"]] = seconds(a["departure_time"]) % headway
    for (a, b), by_route in phases.items():
        if len(by_route) == 2:
            p, q = by_route.values()
            gap = min((p - q) % headway, (q - p) % headway)
            if gap < headway / 2 - MAX_UNEVEN_S:
                fail(f"the trains of two routes from {a} to {b} are only {gap} seconds apart")
        elif len(by_route) > 2:
            fail(f"more than two routes go from {a} to {b}")
    for trip_id in by_trip:
        if trip_id not in trips:
            fail(f"stop_times has an unknown trip {trip_id}")
    for stop_id in stops:
        if stop_id not in used_stops:
            fail(f"no trip calls at stop {stop_id}")

    for (route, direction, stop), times in sorted(calls.items()):
        times.sort()
        gaps = {b - a for a, b in zip(times, times[1:])}
        if gaps != {headway}:
            fail(f"{route} direction {direction} at {stop}: gaps {sorted(g // 60 for g in gaps)} minutes")
        # Each trip stops for good at the end of the service day, and nobody can
        # board at the last call of a trip. The last departure that a rider can
        # use is thus up to two headways before the end of the day.
        if times[0] >= first + headway or times[-1] <= last - 2 * headway:
            fail(f"{route} direction {direction} at {stop}: service is {times[0]}..{times[-1]} seconds")

    for shape_id, line in shapes.items():
        route, direction = shape_id.rsplit("_", 1)
        for (r, d, stop) in calls:
            if (r, d) == (route, direction):
                s = stops[stop]
                off = point_to_line((float(s["stop_lon"]), float(s["stop_lat"])), line)
                if off > MAX_STOP_TO_LINE_M:
                    fail(f"stop {stop} is {off:.0f} m from the line of {shape_id}")

    print(f"stops: {len(stops)}, routes: {len(routes)}, trips: {len(trips)}, "
          f"stop times: {sum(len(v) for v in by_trip.values())}")
    for route in routes:
        for direction in ("0", "1"):
            n = sum(1 for t in trips.values() if t["route_id"] == route and t["direction_id"] == direction)
            k = sum(1 for key in calls if key[0] == route and key[1] == direction)
            print(f"  {route} direction {direction}: {n} trips, {k} stops, every {headway // 60} minutes")
    if errors:
        print(f"{len(errors)} checks failed")
        sys.exit(1)
    print("all checks passed")


if __name__ == "__main__":
    main()
