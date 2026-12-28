"""Prepare a copy of the MARTA GTFS file for the OTP graph.

The copy has two changes: four more stations, and a later end date.

MARTA trains do not stop at these stations today. The Beltline Transit Study
proposes them as the transfer points between Beltline rail and MARTA rail.
This script writes build/otp/marta-gtfs.zip, in which each rail trip that
runs between the two stations around an infill station also stops there.

The time at the infill stop is in proportion to its distance between the two
stations. The later stops keep their times, so the patch ignores the time
that one more stop costs a real train.

A MARTA file is valid for a few months. After its end date, OTP finds no
MARTA trip at all. The copy moves the end date to the end date of the
Beltline service in feed/src/service.json, so the last known MARTA timetable
continues. The dates in calendar_dates.txt (holidays) stay as they are.

Run with:  python3 scripts/patch_marta.py
"""
import csv
import io
import json
import math
import zipfile
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "data" / "marta" / "google_transit.zip"
DST = ROOT / "build" / "otp" / "marta-gtfs.zip"
HEAVY_RAIL = "1"  # GTFS route_type


def read(z, name):
    with z.open(name) as f:
        reader = csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig"))
        return reader.fieldnames, list(reader)


def dump(z, name, header, rows):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=header, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    z.writestr(name, buf.getvalue())


def seconds(text):
    h, m, s = (int(p) for p in text.split(":"))
    return h * 3600 + m * 60 + s


def clock(total):
    # The MARTA file writes hours without a leading zero.
    return f"{total // 3600}:{total % 3600 // 60:02d}:{total % 60:02d}"


def metres(a, b):
    k = math.cos(math.radians(33.76))
    return math.hypot((a[1] - b[1]) * 111320 * k, (a[0] - b[0]) * 110950)


def extend(calendar, end_date):
    """Move the end of each service that is valid to the end of the file.

    calendar: the rows of calendar.txt, which the function changes.
    end_date: the new end date, as YYYYMMDD.
    A service that ends before the others keeps its end date, because the
    same file has the service that replaces it.
    Returns the end date that the file had.
    """
    last = max(row["end_date"] for row in calendar)
    for row in calendar:
        if row["end_date"] == last:
            row["end_date"] = max(last, end_date)
    return last


def main():
    with open(ROOT / "feed" / "src" / "infill.csv", newline="") as f:
        infill = list(csv.DictReader(f))
    with open(ROOT / "feed" / "src" / "service.json") as f:
        end_date = json.load(f)["calendar"]["end_date"]
    DST.parent.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(SRC) as zin, zipfile.ZipFile(DST, "w", zipfile.ZIP_DEFLATED) as zout:
        stop_header, stops = read(zin, "stops.txt")
        _, routes = read(zin, "routes.txt")
        _, trips = read(zin, "trips.txt")
        rail_routes = {r["route_id"] for r in routes if r["route_type"] == HEAVY_RAIL}
        rail_trips = {t["trip_id"] for t in trips if t["route_id"] in rail_routes}
        stop_by_id = {s["stop_id"]: s for s in stops}

        def station_name(stop_id):
            return stop_by_id[stop_id]["stop_name"].strip().upper()

        def position(stop):
            return float(stop["stop_lat"]), float(stop["stop_lon"])

        between = {}
        for row in infill:
            between[(row["between_a"], row["between_b"])] = row
            between[(row["between_b"], row["between_a"])] = row
            stops.append({**dict.fromkeys(stop_header, ""), "stop_id": row["stop_id"],
                          "stop_name": row["stop_name"], "stop_lat": row["stop_lat"],
                          "stop_lon": row["stop_lon"]})

        # stop_times.txt is large. Copy the bus rows as they are and hold only
        # the rail rows in memory.
        rail_rows = defaultdict(list)
        buf = io.StringIO()
        with zin.open("stop_times.txt") as f:
            reader = csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig"))
            time_header = reader.fieldnames
            w = csv.DictWriter(buf, fieldnames=time_header, lineterminator="\n")
            w.writeheader()
            for row in reader:
                if row["trip_id"] in rail_trips:
                    rail_rows[row["trip_id"]].append(row)
                else:
                    w.writerow(row)

            added = defaultdict(int)
            for trip_id, rows in rail_rows.items():
                rows.sort(key=lambda r: int(r["stop_sequence"]))
                out = [rows[0]]
                for a, b in zip(rows, rows[1:]):
                    hit = between.get((station_name(a["stop_id"]), station_name(b["stop_id"])))
                    if hit:
                        here = position(hit)
                        da = metres(position(stop_by_id[a["stop_id"]]), here)
                        db = metres(here, position(stop_by_id[b["stop_id"]]))
                        share = da / (da + db)
                        ta, tb = seconds(a["departure_time"]), seconds(b["arrival_time"])
                        when = clock(round(ta + share * (tb - ta)))
                        new = {**dict.fromkeys(time_header, ""), "trip_id": trip_id, "arrival_time": when,
                               "departure_time": when, "stop_id": hit["stop_id"]}
                        if "timepoint" in new:
                            new["timepoint"] = "0"
                        if a.get("shape_dist_traveled") or b.get("shape_dist_traveled"):
                            sa = float(a["shape_dist_traveled"] or 0)
                            sb = float(b["shape_dist_traveled"])
                            new["shape_dist_traveled"] = f"{sa + share * (sb - sa):.4f}"
                        out.append(new)
                        added[hit["stop_id"]] += 1
                    out.append(b)
                for seq, row in enumerate(out, 1):
                    row["stop_sequence"] = seq
                    w.writerow(row)
        zout.writestr("stop_times.txt", buf.getvalue())
        dump(zout, "stops.txt", stop_header, stops)
        calendar_header, calendar = read(zin, "calendar.txt")
        marta_end = extend(calendar, end_date)
        dump(zout, "calendar.txt", calendar_header, calendar)

        for name in zin.namelist():
            if name not in ("stops.txt", "stop_times.txt", "calendar.txt", "feed_info.txt"):
                zout.writestr(name, zin.read(name))
        # OTP takes the feed id from feed_info.txt. The MARTA file has none.
        zout.writestr("feed_info.txt",
                      "feed_id,feed_publisher_name,feed_publisher_url,feed_lang\n"
                      "MARTA,Metropolitan Atlanta Rapid Transit Authority,https://www.itsmarta.com,en\n")

    for row in infill:
        print(f"{row['stop_name']}: {added[row['stop_id']]} train calls added")
        if not added[row["stop_id"]]:
            raise SystemExit(f"no train passes {row['stop_id']}; check the station names in infill.csv")
    print(f"MARTA timetable: end date {marta_end} moved to {end_date}")
    print(f"wrote {DST}")


if __name__ == "__main__":
    main()
