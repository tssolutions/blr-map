"""Build the Beltline rail GTFS feed from the files in feed/src/.

Inputs:
  feed/src/stops.csv          stop positions (kind J is a point on the track, not a stop)
  feed/src/segments.geojson   the track line between each pair of adjacent stops
  feed/src/run_times.csv      the run time and the signal delay between stops
  feed/src/service.json       routes, hours, headway, stop time, and cycle times
  feed/src/infill.csv         the infill stations on MARTA rail, for the map only

Outputs: the GTFS text files in feed/, build/beltline-gtfs.zip for OTP, and
app/data/beltline.geojson, which the app draws on its map.

Beltline rail does not exist. feed/ASSUMPTIONS.md lists each invented value.

Run with:  python3 scripts/build_feed.py
"""
import csv
import json
import math
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "feed" / "src"
OUT = ROOT / "feed"


def seconds(text):
    h, m, s = (int(p) for p in text.split(":"))
    return h * 3600 + m * 60 + s


def clock(total):
    return f"{total // 3600:02d}:{total % 3600 // 60:02d}:{total % 60:02d}"


def haversine(a, b):
    (lon1, lat1), (lon2, lat2) = a, b
    p1, p2 = math.radians(lat1), math.radians(lat2)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * 6371008.8 * math.asin(math.sqrt(h))


def load():
    with open(SRC / "stops.csv", newline="") as f:
        nodes = {r["stop_id"]: r for r in csv.DictReader(f)}
    segments = {}
    for ft in json.load(open(SRC / "segments.geojson"))["features"]:
        coords = [tuple(c) for c in ft["geometry"]["coordinates"]]
        a, b = ft["properties"]["from"], ft["properties"]["to"]
        segments[(a, b)] = coords
        # A one-way pair has its own traced line, so do not overwrite it.
        segments.setdefault((b, a), coords[::-1])
    with open(SRC / "run_times.csv", newline="") as f:
        run_times = {(r["route_id"], int(r["direction_id"]), r["from_stop"], r["to_stop"]):
                     int(r["run_seconds"]) + int(r["signal_seconds"]) for r in csv.DictReader(f)}
    return nodes, segments, run_times, json.load(open(SRC / "service.json"))


def ring_for(direction, paths, terminal):
    """Return the closed list of nodes for one direction, starting at the terminal."""
    ring = []
    for part in direction["parts"]:
        nodes = paths[part.lstrip("-")]
        nodes = nodes[::-1] if part.startswith("-") else nodes
        ring += nodes if not ring else nodes[1:]
    if ring[0] != ring[-1]:
        raise ValueError(f"the parts of {direction['headsign']} do not close a loop")
    ring = ring[:-1]
    i = ring.index(terminal)
    return ring[i:] + ring[:i] + [terminal]


def place(laps, headway):
    """Choose when each direction of each route leaves its terminal.

    Returns two dicts with the keys of laps: the seconds after each headway
    slot at which the direction leaves its terminal, and the smallest gap in
    seconds to a train of another route on any shared section.
    """
    links = {k: {(a[0], b[0]): a[2] for a, b in zip(lap, lap[1:])} for k, (lap, *_) in laps.items()}

    def smallest_gap(key, offset, others):
        gaps = [abs((offset + t - offsets[o] - links[o][link] + headway // 2) % headway - headway // 2)
                for o in others for link, t in links[key].items() if link in links[o]]
        return min(gaps, default=headway)

    # The directions share track in a ring: each one meets two others. Place
    # each next to one that has its time. Any other order fixes two of them
    # independently, and the one between them cannot be even with both.
    offsets, waiting = {}, list(links)
    while waiting:
        key = next((k for k in waiting if any(links[k].keys() & links[o].keys() for o in offsets)), waiting[0])
        waiting.remove(key)
        offsets[key] = max(range(headway), key=lambda x: smallest_gap(key, x, list(offsets)))
    return offsets, {k: smallest_gap(k, offsets[k], [o for o in links if o != k]) for k in links}


def main():
    nodes, segments, run_times, service = load()
    dwell = service["dwell_seconds"]
    headway = service["headway_minutes"] * 60
    first, last = seconds(service["first_time"]), seconds(service["last_time"])
    service_id = service["calendar"]["service_id"]

    stops_out, routes_out, trips_out, times_out, shapes_out = [], [], [], [], []
    for node, r in nodes.items():
        if r["kind"] != "J":
            stops_out.append([node, r["stop_name"], r["stop_lat"], r["stop_lon"], 1])

    laps = {}  # (route, direction) -> (lap, lap time, miles)
    map_features, served = [], {node: set() for node in nodes}
    for route in service["routes"]:
        rid = route["route_id"]
        routes_out.append([rid, service["agency"]["agency_id"], route["route_short_name"],
                           route["route_long_name"], 0, route["route_color"], route["route_text_color"]])
        for d, direction in enumerate(route["directions"]):
            terminal = direction["terminal"]
            ring = ring_for(direction, service["paths"], terminal)

            # One lap: each stop with its arrival and departure in seconds after
            # the train leaves the terminal, and its distance from the terminal.
            lap, shape, t, dist = [], [], 0, 0.0
            for i, node in enumerate(ring):
                if i:
                    prev = ring[i - 1]
                    line = segments[(prev, node)]
                    for p, q in zip(line, line[1:]):
                        dist += haversine(p, q)
                        shape.append((q, dist))
                else:
                    shape.append((segments[(node, ring[1])][0], 0.0))
                if nodes[node]["kind"] == "J":
                    continue
                arrive = t + run_times[(rid, d, lap[-1][0], node)] if lap else 0
                t = arrive + dwell if 0 < i < len(ring) - 1 else arrive
                lap.append((node, arrive, t, dist))
            lap_time = t
            shape_id = f"{rid}_{d}"
            for seq, ((lon, lat), sd) in enumerate(shape, 1):
                shapes_out.append([shape_id, f"{lat:.6f}", f"{lon:.6f}", seq, round(sd)])
            # The app offsets each route to one side of the track line. Both
            # directions of a route must thus have the same point order.
            line = [list(p) for p, _ in shape]
            map_features.append({
                "type": "Feature",
                "properties": {"kind": "route", "route_id": rid, "name": route["route_long_name"],
                               "color": "#" + route["route_color"]},
                "geometry": {"type": "LineString", "coordinates": line if d == 0 else line[::-1]},
            })
            for node, *_ in lap:
                served[node].add(route["route_long_name"])

            laps[(rid, d)] = lap, lap_time, dist / 1609.344

    offsets, gaps = place(laps, headway)
    for route in service["routes"]:
        rid = route["route_id"]
        for d, direction in enumerate(route["directions"]):
            lap, lap_time, miles = laps[(rid, d)]
            offset, shape_id = offsets[(rid, d)], f"{rid}_{d}"

            # A vehicle starts a lap each cycle. The trips of one vehicle share a
            # block_id, so a rider can stay on the train through the terminal.
            cycle = route["cycle_minutes"] * 60
            if cycle % headway or cycle <= lap_time:
                raise ValueError(f"the cycle of {rid} does not fit its lap and its headway")
            vehicles = cycle // headway
            start = first - (first % headway) + offset
            while start + lap_time > first:
                start -= headway
            start += headway
            made = 0
            while start <= last:
                # Trains run only between the first and the last time of the day. A
                # train that stands at a stop at the first time starts its day there.
                rows = [(n, max(start + arrive, first), start + leave, sd) for n, arrive, leave, sd in lap
                        if first <= start + leave <= last]
                if len(rows) >= 2:
                    trip_id = f"{rid}_{d}_{clock(start).replace(':', '')}"
                    block = f"{rid}_{d}_{(start // headway) % vehicles}"
                    trips_out.append([rid, service_id, trip_id, direction["headsign"], d, block, shape_id])
                    for seq, (n, arrive, leave, sd) in enumerate(rows, 1):
                        times_out.append([trip_id, clock(arrive), clock(leave), n, seq, round(sd)])
                    made += 1
                start += headway
            print(f"{rid} direction {d}: {len(lap) - 1} stops, {miles:.1f} miles, "
                  f"lap {lap_time / 60:.1f} min, terminal wait {(cycle - lap_time) / 60:.1f} min, "
                  f"{vehicles} vehicles, {made} trips, leaves {lap[0][0]} at {clock(offset)[3:]} "
                  f"past each headway slot, smallest gap to another route {gaps[(rid, d)] / 60:.1f} min")

    def write(name, header, rows):
        with open(OUT / name, "w", newline="") as f:
            w = csv.writer(f, lineterminator="\n")
            w.writerow(header)
            w.writerows(rows)

    a, c = service["agency"], service["calendar"]
    write("agency.txt", list(a), [list(a.values())])
    # feed_id is not a GTFS field. OTP reads it and uses it as the prefix of each id.
    write("feed_info.txt", ["feed_id", "feed_publisher_name", "feed_publisher_url", "feed_lang",
                            "feed_start_date", "feed_end_date"],
          [[a["agency_id"], "blr-map project", a["agency_url"], "en", c["start_date"], c["end_date"]]])
    write("calendar.txt", ["service_id", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday",
                           "sunday", "start_date", "end_date"],
          [[service_id, 1, 1, 1, 1, 1, 1, 1, c["start_date"], c["end_date"]]])
    write("stops.txt", ["stop_id", "stop_name", "stop_lat", "stop_lon", "wheelchair_boarding"], stops_out)
    write("routes.txt", ["route_id", "agency_id", "route_short_name", "route_long_name", "route_type",
                         "route_color", "route_text_color"], routes_out)
    write("trips.txt", ["route_id", "service_id", "trip_id", "trip_headsign", "direction_id", "block_id",
                        "shape_id"], trips_out)
    write("stop_times.txt", ["trip_id", "arrival_time", "departure_time", "stop_id", "stop_sequence",
                             "shape_dist_traveled"], times_out)
    write("shapes.txt", ["shape_id", "shape_pt_lat", "shape_pt_lon", "shape_pt_sequence",
                         "shape_dist_traveled"], shapes_out)

    for node, r in nodes.items():
        if r["kind"] != "J":
            map_features.append({
                "type": "Feature",
                "properties": {"kind": "stop", "stop_id": node, "name": r["stop_name"],
                               "routes": ", ".join(sorted(served[node]))},
                "geometry": {"type": "Point", "coordinates": [float(r["stop_lon"]), float(r["stop_lat"])]},
            })
    with open(SRC / "infill.csv", newline="") as f:
        for r in csv.DictReader(f):
            map_features.append({
                "type": "Feature",
                "properties": {"kind": "infill", "stop_id": r["stop_id"],
                               "name": r["stop_name"].removesuffix(" STATION (PROPOSED)").title()},
                "geometry": {"type": "Point", "coordinates": [float(r["stop_lon"]), float(r["stop_lat"])]},
            })
    app_data = ROOT / "app" / "data"
    app_data.mkdir(parents=True, exist_ok=True)
    with open(app_data / "beltline.geojson", "w") as f:
        f.write('{"type": "FeatureCollection", "features": [\n')
        f.write(",\n".join(json.dumps(ft) for ft in map_features))
        f.write("\n]}\n")

    names = ["agency.txt", "feed_info.txt", "calendar.txt", "stops.txt", "routes.txt", "trips.txt",
             "stop_times.txt", "shapes.txt"]
    (ROOT / "build").mkdir(exist_ok=True)
    with zipfile.ZipFile(ROOT / "build" / "beltline-gtfs.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for name in names:
            z.write(OUT / name, name)
    print(f"wrote {len(stops_out)} stops, {len(trips_out)} trips, {len(times_out)} stop times")


if __name__ == "__main__":
    main()
