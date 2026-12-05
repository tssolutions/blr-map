"""Cut the street network of metro Atlanta out of a larger OpenStreetMap file.

OTP needs only the ways that people can walk or drive on, the platforms, and
the turn restrictions. The Georgia file is too large for OTP on a small
machine, so this script keeps those objects inside a bounding box.

Run with:  uv run --with osmium==4.3.2 scripts/extract_osm.py IN.osm.pbf OUT.osm.pbf
"""
import sys

import osmium

# West, south, east, north. The box covers the MARTA service area.
BBOX = (-84.75, 33.45, -84.05, 34.12)


def wanted(tags):
    return (
        "highway" in tags
        or tags.get("railway") == "platform"
        or tags.get("public_transport") == "platform"
        or tags.get("amenity") in ("parking", "bicycle_parking")
    )


def in_box(loc):
    return loc.valid() and BBOX[0] <= loc.lon <= BBOX[2] and BBOX[1] <= loc.lat <= BBOX[3]


def main(src, dst):
    way_ids, node_ids = set(), set()
    ways = (
        osmium.FileProcessor(src)
        .with_locations()
        .with_filter(osmium.filter.EntityFilter(osmium.osm.WAY))
    )
    for way in ways:
        if wanted(way.tags) and any(in_box(n.location) for n in way.nodes):
            way_ids.add(way.id)
            node_ids.update(n.ref for n in way.nodes)
    print(f"ways kept: {len(way_ids)}, nodes kept: {len(node_ids)}")

    rel_ids = set()
    rels = osmium.FileProcessor(src, osmium.osm.RELATION)
    for rel in rels:
        if rel.tags.get("type") == "restriction":
            members = [m for m in rel.members if m.type == "w"]
            if members and all(m.ref in way_ids for m in members):
                rel_ids.add(rel.id)
    print(f"turn restrictions kept: {len(rel_ids)}")

    with osmium.SimpleWriter(dst, overwrite=True) as out:
        for obj in osmium.FileProcessor(src):
            if obj.is_node():
                if obj.id in node_ids:
                    out.add_node(obj)
            elif obj.is_way():
                if obj.id in way_ids:
                    out.add_way(obj)
            elif obj.is_relation():
                if obj.id in rel_ids:
                    out.add_relation(obj)
    print(f"wrote {dst}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
