"""Trace the Beltline rail stops and track lines from a map by Atlanta Beltline, Inc.

Source image: the street-level system map on the open house boards of the
Beltline Transit Study (file InfoBoards_th_260831-2.pdf, board "How far can I
go from Ponce City Market in 30 minutes?"). Extract the map image from the
PDF as a PNG and give its path to this script.

The script does three things:

1. It fits a transform from map pixels to coordinates. The reference points
   are MARTA rail stations and Atlanta Streetcar stops, which the map shows
   and whose coordinates are in the MARTA GTFS file.
2. It converts the pixel position of each Beltline rail stop to coordinates.
3. It follows the dark track line on the map between each pair of adjacent
   stops and writes the line as coordinates.

Outputs: feed/src/stops.csv and feed/src/segments.geojson. Both files are
plain text that a person can correct by hand, which is the reason they are
in git. Run this script again only to start over from the map.

Run with:
  uv run --no-project --with numpy==2.5.5 --with scipy==1.18.1 \
    --with scikit-image==0.26.0 --with pillow==13.0.0 \
    python scripts/trace_abi_map.py MAP.png data/marta/google_transit.zip
"""
import csv
import io
import json
import math
import sys
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage as ndi
from skimage.graph import route_through_array

ROOT = Path(__file__).resolve().parent.parent
Image.MAX_IMAGE_PIXELS = None

# Pixel positions of the stops on the 5550 x 7133 map image.
# kind: A = Atlanta Beltline, Inc. names the station.
#       M = a dot on the map without a label. The name is from the final report.
#       S = an Atlanta Streetcar stop that exists today.
#       J = a point on the track, not a stop.
NODES = {
    # Beltline Loop, clockwise from Armour Yard.
    "armour": ("Armour Yard", "A", 3345.5, 1218.5),
    "montgomery_ferry": ("Montgomery Ferry Drive", "M", 3420.5, 1981.5),
    "dutch_valley": ("Piedmont Park", "M", 3634.5, 2589.5),
    "tenth_monroe": ("10th and Monroe", "M", 3724.5, 3194.5),
    "ponce": ("Ponce City Market", "M", 3932.5, 3766.5),
    "ralph_mcgill": ("Ralph McGill Boulevard", "M", 4113.5, 4098.5),
    "highland": ("North Highland Avenue", "M", 4092.0, 4493.5),
    "irwin": ("Krog Street Market", "M", 3871.5, 4739.5),
    "krog": ("Edgewood Avenue at Beltline", "A", 3880.5, 4946.5),
    "edgewood_spruce": ("Edgewood Avenue at Euclid Avenue", "M", 4140.5, 4876.5),
    "inman_park": ("Inman Park/Reynoldstown", "M", 4513.5, 4719.5),
    "wylie": ("Beltline at Wylie Street", "M", 4326.5, 5059.5),
    "memorial": ("Memorial Drive at Madison Yards", "M", 4266.5, 5395.5),
    "glenwood": ("Glenwood Avenue", "A", 4247.5, 5936.5),
    "boulevard": ("Boulevard", "A", 3721.5, 6726.5),
    "hill": ("Hill Street", "A", 3191.5, 6845.5),
    "milton": ("Hank Aaron/Milton Avenue", "A", 2860.5, 6913.5),
    # The map cuts this dot in half at its south edge.
    "pryor": ("Pryor Road", "A", 2405.0, 7136.0),
    "metropolitan": ("Metropolitan Parkway", "A", 1652.5, 7082.5),
    "murphy_crossing": ("Murphy Crossing", "A", 1197.5, 6624.5),
    "lawton": ("Lawton Street", "A", 900.5, 6387.5),
    "rda": ("Ralph David Abernathy Boulevard", "A", 363.5, 5945.5),
    "langhorn_enota": ("Enota Park/Langhorn Street", "A", 387.5, 5496.5),
    "mlk": ("Martin Luther King Jr. Drive", "A", 698.5, 5010.5),
    "boone": ("Joseph E. Boone Boulevard", "A", 795.5, 4364.5),
    "hollowell": ("Donald Lee Hollowell Parkway", "A", 688.5, 3669.5),
    "marietta_south": ("Marietta Boulevard South", "A", 495.5, 3231.5),
    "marietta_north": ("Marietta Boulevard North", "A", 519.5, 2646.5),
    "howell_mill": ("Howell Mill Road at CSX Howell Yard", "A", 1246.5, 2363.5),
    "northside": ("Northside Drive at CSX", "A", 1638.5, 2144.5),
    "collier": ("Collier Road at Piedmont Hospital", "A", 2142.5, 1499.5),
    "peachtree": ("Peachtree Street North", "A", 2458.5, 1319.5),
    # Crosstown West, from the Beltline to Downtown.
    "cw_westview": ("Westview Drive at Lawton Street", "M", 841.5, 5406.5),
    "cw_lowery": ("Westview Drive at Joseph E. Lowery Boulevard", "M", 1143.0, 5432.0),
    "cw_brawley": ("Atlanta Student Movement Boulevard at Chestnut Street", "M", 1392.5, 5260.5),
    "cw_northside": ("Atlanta Student Movement Boulevard at Northside Drive", "M", 1825.5, 5290.5),
    "cw_nelson": ("Walker Street at Nelson Street", "M", 2060.5, 5146.5),
    "cw_sec": ("Centennial Olympic Park Drive at Stadiums", "M", 2167.5, 4868.5),
    "cw_olympic": ("Centennial Olympic Park Drive at Walton Street", "M", 2443.5, 4686.5),
    # Atlanta Streetcar stops that exist today.
    "sc_olympic": ("Track point: Centennial Olympic Park", "J", 2487.5, 4622.5),
    "sc_luckie": ("Luckie Street at Cone Street", "S", 2574.5, 4709.5),
    "sc_park_place": ("Park Place", "S", 2685.5, 4900.5),
    "sc_hurt": ("Hurt Park", "S", 2839.5, 4935.5),
    "sc_sweet_auburn": ("Sweet Auburn Market", "S", 3125.5, 4940.5),
    "sc_hilliard": ("Edgewood Avenue at Hilliard Street", "S", 3307.5, 4940.5),
    "sc_king": ("King Historic District", "S", 3382.5, 4870.5),
    "sc_dobbs": ("Dobbs Plaza", "S", 3180.5, 4867.5),
    "sc_piedmont": ("Auburn Avenue at Piedmont Avenue", "S", 3010.5, 4869.5),
    "sc_woodruff": ("Woodruff Park", "S", 2685.5, 4838.5),
    "sc_peachtree_center": ("Peachtree Center", "S", 2720.5, 4708.5),
    "sc_carnegie": ("Carnegie Way at Ted Turner Drive", "S", 2613.5, 4613.5),
    # Crosstown East.
    "ce_boulevard": ("Edgewood Avenue at Boulevard", "M", 3530.5, 4945.5),
    # Junctions.
    "j_westview": ("Junction: Beltline and Westview Drive", "J", 552.0, 5327.0),
    "j_randolph": ("Junction: Edgewood Avenue and Randolph Street", "J", 3741.0, 4950.0),
}

LOOP = [
    "armour", "montgomery_ferry", "dutch_valley", "tenth_monroe", "ponce",
    "ralph_mcgill", "highland", "irwin", "j_randolph", "krog",
    "edgewood_spruce", "inman_park", "wylie", "memorial", "glenwood",
    "boulevard", "hill", "milton", "pryor", "metropolitan", "murphy_crossing",
    "lawton", "rda", "langhorn_enota", "j_westview", "mlk", "boone",
    "hollowell", "marietta_south", "marietta_north", "howell_mill",
    "northside", "collier", "peachtree", "armour",
]
CROSSTOWN_WEST = [
    "j_westview", "cw_westview", "cw_lowery", "cw_brawley", "cw_northside",
    "cw_nelson", "cw_sec", "cw_olympic", "sc_olympic",
]
# The streetcar loop is one-way. Eastbound trains use Luckie Street and
# Edgewood Avenue. Westbound trains use Auburn Avenue and Peachtree Street.
DOWNTOWN_EAST = [
    "sc_olympic", "sc_luckie", "sc_park_place", "sc_hurt", "sc_sweet_auburn",
    "sc_hilliard", "ce_boulevard", "j_randolph",
]
DOWNTOWN_WEST = [
    "ce_boulevard", "sc_king", "sc_dobbs", "sc_piedmont", "sc_woodruff",
    "sc_peachtree_center", "sc_carnegie", "sc_olympic",
]

# Reference points: fragment of the MARTA stop name -> rough pixel position.
RAIL_REFS = {
    "LINDBERGH CENTER STATION": (3664, 628),
    "ARTS CENTER STATION": (2752, 2748),
    "MIDTOWN STATION": (2776, 3272),
    "NORTH AVENUE STATION": (2756, 3848),
    "CIVIC CENTER STATION": (2720, 4180),
    "FIVE POINTS STATION": (2496, 4972),
    "GARNETT STATION": (2292, 5292),
    "WEST END STATION": (1344, 6112),
    "BANKHEAD STATION": (544, 3812),
    "ASHBY STATION": (1180, 4820),
    "VINE CITY STATION": (1812, 4804),
    "GEORGIA STATE STATION": (2808, 5220),
    "KING MEMORIAL STATION": (3348, 5228),
    "INMAN PARK-REYNOLDSTOWN STATION": (4548, 4748),
    "EDGEWOOD-CANDLER PARK STATION": (5224, 4468),
}
STREETCAR_REFS = {
    "CENTENNIAL OLYMPIC PARK": "sc_olympic",
    "LUCKIE ST @ CONE ST": "sc_luckie",
    "PARK PLACE": "sc_park_place",
    "HURT PARK": "sc_hurt",
    "SWEET AUBURN MARKET": "sc_sweet_auburn",
    "EDGEWOOD AVE @ HILLIARD ST": "sc_hilliard",
    "KING HISTORIC DISTRICT": "sc_king",
    "DOBBS PLAZA": "sc_dobbs",
    "AUBURN AVE @ PIEDMONT AVE": "sc_piedmont",
    "WOODRUFF PARK": "sc_woodruff",
    "CARNEGIE WAY @ TED TURNER DR": "sc_carnegie",
}

R_EARTH = 6378137.0


def merc(lat, lon):
    return R_EARTH * math.radians(lon), R_EARTH * math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))


def unmerc(x, y):
    return math.degrees(2 * math.atan(math.exp(y / R_EARTH)) - math.pi / 2), math.degrees(x / R_EARTH)


def find_station_dots(gray, white):
    """Return centres of round white dots with a grey ring (MARTA stations)."""
    lab, n = ndi.label(white)
    areas = ndi.sum(white, lab, index=np.arange(1, n + 1))
    dots = []
    for i, sl in enumerate(ndi.find_objects(lab)):
        h = sl[0].stop - sl[0].start
        w = sl[1].stop - sl[1].start
        if not (20 <= w <= 80 and 20 <= h <= 80) or abs(w - h) > 0.3 * max(w, h):
            continue
        if not 0.6 <= areas[i] / (w * h) <= 0.88:
            continue
        cy, cx, r = (sl[0].start + sl[0].stop) / 2, (sl[1].start + sl[1].stop) / 2, max(w, h) / 2
        ring = [
            gray[int(round(cy + (r + 5) * math.sin(t))), int(round(cx + (r + 5) * math.cos(t)))]
            for t in np.linspace(0, 2 * math.pi, 48, endpoint=False)
            if 0 <= cy + (r + 5) * math.sin(t) < gray.shape[0] and 0 <= cx + (r + 5) * math.cos(t) < gray.shape[1]
        ]
        if ring and 110 <= np.median(ring) <= 215:
            dots.append((cx, cy))
    return dots


def fit_transform(gray, white, gtfs_zip):
    with zipfile.ZipFile(gtfs_zip) as z:
        rows = list(csv.DictReader(io.TextIOWrapper(z.open("stops.txt"), encoding="utf-8-sig")))

    def mean_pos(name, rail):
        pts = [
            (float(r["stop_lat"]), float(r["stop_lon"]))
            for r in rows
            if r["stop_name"].strip().upper() == name and (r["stop_id"].startswith("90") == rail)
        ]
        return (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)) if pts else None

    dots = find_station_dots(gray, white)
    px, world, names = [], [], []
    for name, (gx, gy) in RAIL_REFS.items():
        pos = mean_pos(name, True)
        near = min(dots, key=lambda d: (d[0] - gx) ** 2 + (d[1] - gy) ** 2)
        if pos and math.hypot(near[0] - gx, near[1] - gy) < 60:
            px.append([near[0], near[1], 1]); world.append(merc(*pos)); names.append(name)
    for name, node in STREETCAR_REFS.items():
        pos = mean_pos(name, False)
        if pos:
            px.append([NODES[node][2], NODES[node][3], 1]); world.append(merc(*pos)); names.append(name)
    px, world = np.array(px), np.array(world)
    a, *_ = np.linalg.lstsq(px, world, rcond=None)
    scale = math.cos(math.radians(33.76))
    err = np.hypot(*(px @ a - world).T) * scale
    for name, e in zip(names, err):
        print(f"  reference {name:34s} error {e:5.1f} m")
    print(f"reference points: {len(names)}, RMS error {math.sqrt((err ** 2).mean()):.1f} m, "
          f"largest {err.max():.1f} m, pixel size {math.hypot(a[0, 0], a[0, 1]) * scale:.2f} m")
    return lambda x, y: unmerc(*(np.array([x, y, 1]) @ a))


def simplify(points, tol):
    """Douglas-Peucker on a list of (x, y)."""
    if len(points) < 3:
        return points
    keep = [0, len(points) - 1]
    stack = [(0, len(points) - 1)]
    pts = np.array(points, dtype=float)
    while stack:
        i, j = stack.pop()
        if j <= i + 1:
            continue
        seg = pts[j] - pts[i]
        length = np.hypot(*seg) or 1.0
        d = np.abs(seg[0] * (pts[i + 1:j, 1] - pts[i, 1]) - seg[1] * (pts[i + 1:j, 0] - pts[i, 0])) / length
        k = int(d.argmax())
        if d[k] > tol:
            m = i + 1 + k
            keep.append(m)
            stack += [(i, m), (m, j)]
    return [points[i] for i in sorted(keep)]


def main(image_path, gtfs_zip):
    rgb = np.asarray(Image.open(image_path).convert("RGB")).astype(np.int16)
    gray = rgb.mean(axis=2)
    h, w = gray.shape
    to_ll = fit_transform(gray, rgb.min(axis=2) >= 243, gtfs_zip)

    # Cost surface: cheap on the dark track line, cheapest on its centre line,
    # expensive elsewhere. A path can thus cross a short gap but stays on the line.
    dark = gray < 95
    depth = ndi.distance_transform_edt(dark)
    cost = np.where(dark, 1.0 + 30.0 / (depth + 1.0), 300.0)
    yy, xx = np.mgrid[0:h, 0:w]
    for _, kind, x, y in NODES.values():
        r = 34 if kind == "A" else 24
        x0, x1, y0, y1 = int(max(x - r, 0)), int(min(x + r + 1, w)), int(max(y - r, 0)), int(min(y + r + 1, h))
        disc = (xx[y0:y1, x0:x1] - x) ** 2 + (yy[y0:y1, x0:x1] - y) ** 2 <= r * r
        cost[y0:y1, x0:x1][disc] = 1.0

    def clamp(x, y):
        return min(max(int(round(y)), 0), h - 1), min(max(int(round(x)), 0), w - 1)

    def trace(a, b):
        (_, _, ax, ay), (_, _, bx, by) = NODES[a], NODES[b]
        pad = 450
        x0, x1 = int(max(min(ax, bx) - pad, 0)), int(min(max(ax, bx) + pad, w))
        y0, y1 = int(max(min(ay, by) - pad, 0)), int(min(max(ay, by) + pad, h))
        sa, sb = clamp(ax, ay), clamp(bx, by)
        path, _ = route_through_array(
            cost[y0:y1, x0:x1], (sa[0] - y0, sa[1] - x0), (sb[0] - y0, sb[1] - x0),
            fully_connected=True, geometric=True,
        )
        pts = [(c + x0, r + y0) for r, c in path]
        off_line = sum(1 for x, y in pts if not dark[y, x]) / len(pts)
        pts = simplify(pts, 2.5)
        pts[0], pts[-1] = (ax, ay), (bx, by)
        return pts, off_line

    pairs = []
    for seq in (LOOP, CROSSTOWN_WEST, DOWNTOWN_EAST, DOWNTOWN_WEST):
        for a, b in zip(seq, seq[1:]):
            if (a, b) not in pairs and (b, a) not in pairs:
                pairs.append((a, b))

    features, overlay = [], []
    for a, b in pairs:
        pts, off = trace(a, b)
        ll = [to_ll(x, y) for x, y in pts]
        length = sum(
            2 * 6371008.8 * math.asin(math.sqrt(
                math.sin(math.radians(q[0] - p[0]) / 2) ** 2
                + math.cos(math.radians(p[0])) * math.cos(math.radians(q[0])) * math.sin(math.radians(q[1] - p[1]) / 2) ** 2))
            for p, q in zip(ll, ll[1:])
        )
        print(f"  {a:20s} -> {b:20s} {length:7.0f} m, {len(pts):3d} points, {off * 100:4.1f}% off the line")
        features.append({
            "type": "Feature",
            "properties": {"from": a, "to": b, "length_m": round(length)},
            "geometry": {"type": "LineString", "coordinates": [[round(lon, 6), round(lat, 6)] for lat, lon in ll]},
        })
        overlay.append(pts)

    src = ROOT / "feed" / "src"
    src.mkdir(parents=True, exist_ok=True)
    with open(src / "segments.geojson", "w") as f:
        f.write('{"type": "FeatureCollection", "features": [\n')
        f.write(",\n".join(json.dumps(ft) for ft in features))
        f.write("\n]}\n")
    with open(src / "stops.csv", "w", newline="") as f:
        out = csv.writer(f)
        out.writerow(["stop_id", "stop_name", "kind", "stop_lat", "stop_lon"])
        for node, (name, kind, x, y) in NODES.items():
            lat, lon = to_ll(x, y)
            out.writerow([node, name, kind, f"{lat:.6f}", f"{lon:.6f}"])
    print(f"wrote {src / 'stops.csv'} and {src / 'segments.geojson'}")

    # A picture of the traced lines on top of the map, for a check by eye.
    check = Image.open(image_path).convert("RGB")
    draw = ImageDraw.Draw(check)
    for pts in overlay:
        draw.line(pts, fill=(255, 0, 200), width=6)
    for name, kind, x, y in NODES.values():
        colour = (0, 120, 255) if kind == "J" else (255, 120, 0)
        draw.ellipse((x - 9, y - 9, x + 9, y + 9), fill=colour)
    out_dir = ROOT / "build"
    out_dir.mkdir(exist_ok=True)
    check.save(out_dir / "trace_check.png")
    print(f"wrote {out_dir / 'trace_check.png'}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
