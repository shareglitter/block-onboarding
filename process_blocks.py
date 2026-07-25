#!/usr/bin/env python3
"""
Block Onboarding Processor

Processes Philadelphia street centerline data into block records
for Airtable/Softr funding pages.

Usage:
    python process_blocks.py --partner washington_west
    python process_blocks.py --partner washington_west --format xlsx
    python process_blocks.py --download
    python process_blocks.py --list-partners

Data source: Philadelphia Street Centerlines (OpenDataPhilly)
    https://github.com/CityOfPhiladelphia/phl-open-geodata
"""

import json
import csv
import math
import os
import sys
import argparse
import urllib.request
from collections import defaultdict
from pathlib import Path

# Paths relative to script location
SCRIPT_DIR = Path(__file__).parent
DATA_DIR = SCRIPT_DIR / "data"
OUTPUT_DIR = SCRIPT_DIR / "output"
CONFIG_DIR = SCRIPT_DIR / "config"

GEOJSON_URL = "https://raw.githubusercontent.com/CityOfPhiladelphia/phl-open-geodata/master/street_centerline/street_centerline.geojson"
GEOJSON_PATH = DATA_DIR / "street_centerline.geojson"

# Street type expansions for full names
TYPE_EXPAND = {
    "ST": "Street", "AVE": "Avenue", "BLVD": "Boulevard", "DR": "Drive",
    "PL": "Place", "CT": "Court", "RD": "Road", "LN": "Lane", "WAY": "Way",
    "TER": "Terrace", "CIR": "Circle", "WALK": "Walk", "ALY": "Alley",
    "SQ": "Square", "PKWY": "Parkway", "HWY": "Highway",
}


def load_config():
    """Load boundary and pricing configs."""
    with open(CONFIG_DIR / "boundaries.json") as f:
        boundaries = json.load(f)
    with open(CONFIG_DIR / "pricing.json") as f:
        pricing = json.load(f)
    return boundaries, pricing


def download_data(force=False):
    """Download street centerline GeoJSON from city data."""
    DATA_DIR.mkdir(exist_ok=True)

    if GEOJSON_PATH.exists() and not force:
        size_mb = GEOJSON_PATH.stat().st_size / 1024 / 1024
        print(f"Data already exists: {GEOJSON_PATH} ({size_mb:.1f} MB)")
        print("Use --download --force to re-download.")
        return

    print(f"Downloading street centerlines (~27 MB)...")
    urllib.request.urlretrieve(GEOJSON_URL, GEOJSON_PATH)
    size_mb = GEOJSON_PATH.stat().st_size / 1024 / 1024
    print(f"Downloaded: {size_mb:.1f} MB -> {GEOJSON_PATH}")


def point_in_envelope(lat, lng, boundary):
    """Check if a point falls within a rectangular envelope."""
    return (boundary["south"] <= lat <= boundary["north"] and
            boundary["west"] <= lng <= boundary["east"])


def point_in_polygon(lat, lng, polygon):
    """Ray-casting point-in-polygon test."""
    n = len(polygon)
    inside = False
    j = n - 1
    for i in range(n):
        xi, yi = polygon[i]  # [lng, lat]
        xj, yj = polygon[j]
        if ((yi > lat) != (yj > lat)) and (lng < (xj - xi) * (lat - yi) / (yj - yi) + xi):
            inside = not inside
        j = i
    return inside


def point_in_boundary(lat, lng, boundary_config):
    """Check if a point falls within a boundary (envelope or polygon)."""
    btype = boundary_config.get("type", "envelope")
    if btype == "envelope":
        return point_in_envelope(lat, lng, boundary_config)
    elif btype == "polygon":
        return point_in_polygon(lat, lng, boundary_config["coordinates"])
    else:
        raise ValueError(f"Unknown boundary type: {btype}")


def calc_length_ft(coords):
    """Calculate length of a linestring in feet using haversine formula."""
    total = 0
    for i in range(len(coords) - 1):
        lon1, lat1 = math.radians(coords[i][0]), math.radians(coords[i][1])
        lon2, lat2 = math.radians(coords[i + 1][0]), math.radians(coords[i + 1][1])
        dlat, dlon = lat2 - lat1, lon2 - lon1
        a = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
        total += 2 * math.asin(math.sqrt(a)) * 20902000  # Earth radius in feet
    return total


def get_midpoint(coords):
    """Get the midpoint of a linestring as (lat, lng)."""
    mid = len(coords) // 2
    return coords[mid][1], coords[mid][0]


def get_price(length_ft, pricing_tiers):
    """Look up price from pricing tiers config."""
    for tier in pricing_tiers:
        if tier["min_ft"] <= length_ft < tier["max_ft"]:
            return tier["cost"], tier.get("label", "")
    return None, "Out of range"


def build_cross_street_lookup(features, boundary_config):
    """Build a mapping of segment IDs to cross streets using node intersections."""
    node_streets = defaultdict(set)

    for feat in features:
        props = feat["properties"]
        geom = feat["geometry"]
        coords = geom.get("coordinates", [])
        if geom["type"] == "MultiLineString":
            coords = [c for part in coords for c in part]
        if not coords:
            continue

        mid_lat, mid_lng = get_midpoint(coords)
        if not point_in_boundary(mid_lat, mid_lng, boundary_config):
            continue

        stname = (props.get("STNAME") or "").strip()
        fnode = int(props.get("FNODE_", 0) or 0)
        tnode = int(props.get("TNODE_", 0) or 0)

        if fnode:
            node_streets[fnode].add(stname)
        if tnode:
            node_streets[tnode].add(stname)

    # Build segment -> cross streets
    segment_cross = {}
    for feat in features:
        props = feat["properties"]
        geom = feat["geometry"]
        coords = geom.get("coordinates", [])
        if geom["type"] == "MultiLineString":
            coords = [c for part in coords for c in part]
        if not coords:
            continue

        mid_lat, mid_lng = get_midpoint(coords)
        if not point_in_boundary(mid_lat, mid_lng, boundary_config):
            continue

        stname = (props.get("STNAME") or "").strip()
        fnode = int(props.get("FNODE_", 0) or 0)
        tnode = int(props.get("TNODE_", 0) or 0)
        seg_id = props.get("SEG_ID")

        cross_start = sorted([s for s in node_streets.get(fnode, set()) if s != stname])
        cross_end = sorted([s for s in node_streets.get(tnode, set()) if s != stname])

        segment_cross[seg_id] = (
            cross_start[0] if cross_start else "",
            cross_end[0] if cross_end else ""
        )

    return segment_cross


def process_partner(partner_key, boundaries, pricing, output_format="csv"):
    """Process street data for a single partner and generate block list."""
    if partner_key not in boundaries["partners"]:
        print(f"Error: Partner '{partner_key}' not found in boundaries.json")
        print(f"Available partners: {', '.join(boundaries['partners'].keys())}")
        sys.exit(1)

    partner = boundaries["partners"][partner_key]
    boundary = partner["boundary"]
    exclude_classes = set(partner.get("exclude_classes", [1, 6, 7, 8, 9]))
    include_classes = {c for c in range(1, 10) if c not in exclude_classes}

    print(f"Partner: {partner['name']}")
    print(f"Boundary: {boundary.get('notes', boundary['type'])}")
    print(f"Including street classes: {sorted(include_classes)}")

    # Load data
    if not GEOJSON_PATH.exists():
        print(f"\nStreet data not found at {GEOJSON_PATH}")
        print("Run: python process_blocks.py --download")
        sys.exit(1)

    print(f"\nLoading street data...")
    with open(GEOJSON_PATH) as f:
        data = json.load(f)

    features = data["features"]
    print(f"Total city segments: {len(features)}")

    # Build cross street lookup
    print("Building cross street lookup...")
    segment_cross = build_cross_street_lookup(features, boundary)

    # Group segments into blocks
    blocks = defaultdict(lambda: {
        "segments": [], "total_length_ft": 0, "coords": [],
        "zips": set(), "class": 5, "cross_streets": set()
    })

    skipped = {"bounds": 0, "class": 0, "no_addr": 0}

    for feat in features:
        props = feat["properties"]
        geom = feat["geometry"]
        coords = geom.get("coordinates", [])
        if geom["type"] == "MultiLineString":
            coords = [c for part in coords for c in part]
        if not coords:
            continue

        mid_lat, mid_lng = get_midpoint(coords)
        if not point_in_boundary(mid_lat, mid_lng, boundary):
            skipped["bounds"] += 1
            continue

        seg_class = props.get("CLASS", 5)
        if seg_class not in include_classes:
            skipped["class"] += 1
            continue

        l_f = props.get("L_F_ADD", 0) or 0
        r_f = props.get("R_F_ADD", 0) or 0
        adds = [a for a in [l_f, r_f] if a > 0]
        hundred = min(adds) // 100 * 100 if adds else 0
        if hundred == 0:
            skipped["no_addr"] += 1
            continue

        stname = (props.get("STNAME") or "").strip()
        st_name = (props.get("ST_NAME") or "").strip()
        st_type = (props.get("ST_TYPE") or "").strip()
        pre_dir = ""
        if stname:
            parts = stname.split()
            if parts and parts[0] in ("N", "S", "E", "W"):
                pre_dir = parts[0]

        block_key = (hundred, pre_dir, st_name, st_type)
        seg_len = calc_length_ft(coords)
        seg_id = props.get("SEG_ID")

        blocks[block_key]["segments"].append(seg_id)
        blocks[block_key]["total_length_ft"] += seg_len
        blocks[block_key]["coords"].extend(coords)
        blocks[block_key]["zips"].add(str(props.get("ZIP_LEFT", "")))
        blocks[block_key]["zips"].add(str(props.get("ZIP_RIGHT", "")))
        blocks[block_key]["class"] = seg_class

        if seg_id in segment_cross:
            c1, c2 = segment_cross[seg_id]
            if c1:
                blocks[block_key]["cross_streets"].add(c1)
            if c2:
                blocks[block_key]["cross_streets"].add(c2)

    print(f"\nFiltering results:")
    print(f"  Out of bounds: {skipped['bounds']}")
    print(f"  Excluded class: {skipped['class']}")
    print(f"  No address range: {skipped['no_addr']}")
    print(f"  Blocks found: {len(blocks)}")

    # Build output records
    pricing_tiers = pricing["tiers"]
    records = []

    for block_key, bd in sorted(blocks.items()):
        hundred, pre_dir, st_name, st_type = block_key
        length_ft = bd["total_length_ft"]

        price, note = get_price(length_ft, pricing_tiers)
        if price is None:
            continue

        mid_idx = len(bd["coords"]) // 2
        lat = bd["coords"][mid_idx][1]
        lng = bd["coords"][mid_idx][0]

        zips = sorted([z for z in bd["zips"] if z and z != "0"])
        zip_code = zips[0] if zips else ""

        # Block name
        parts = [str(hundred)]
        if pre_dir:
            parts.append(pre_dir)
        parts.append(st_name)
        if st_type:
            parts.append(st_type)
        block_name = " ".join(parts)

        # Full name
        fparts = [f"{hundred} Block of"]
        if pre_dir:
            fparts.append(pre_dir)
        fparts.append(st_name)
        fparts.append(TYPE_EXPAND.get(st_type, st_type))
        full_name = " ".join(fparts)

        # Cross streets
        cross = sorted(bd["cross_streets"])
        if len(cross) >= 2:
            cross_str = f"{cross[0]} & {cross[-1]}"
        elif len(cross) == 1:
            cross_str = cross[0]
        else:
            cross_str = ""

        records.append({
            "Block Name": block_name,
            "Full Name": full_name,
            "Cross Streets": cross_str,
            "Zip Code": zip_code,
            "GPS Latitude": round(lat, 6),
            "GPS Longitude": round(lng, 6),
            "Trash Day": "",
            "Length (ft)": round(length_ft),
            "Cost": price,
            "Notes": note,
        })

    # Sort by street name then hundred block
    def sort_key(r):
        name = r["Block Name"]
        parts = name.split(" ", 1)
        return (parts[1] if len(parts) > 1 else "", int(parts[0]))

    records.sort(key=sort_key)

    # Stats
    print(f"\nFinal: {len(records)} blocks")
    prices = defaultdict(int)
    for r in records:
        prices[r["Cost"]] += 1
    print("Pricing breakdown:")
    for p in sorted(prices):
        print(f"  ${p}: {prices[p]} blocks")
    total = sum(r["Cost"] for r in records)
    print(f"Total potential revenue: ${total:,}")

    # Write output
    OUTPUT_DIR.mkdir(exist_ok=True)

    if output_format == "xlsx":
        output_path = OUTPUT_DIR / f"{partner_key}_blocks.xlsx"
        write_xlsx(records, output_path, partner)
    else:
        output_path = OUTPUT_DIR / f"{partner_key}_blocks.csv"
        write_csv(records, output_path)

    print(f"\nOutput: {output_path}")
    return records


def write_csv(records, output_path):
    """Write block records to CSV."""
    with open(output_path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(records[0].keys()))
        writer.writeheader()
        writer.writerows(records)


def write_xlsx(records, output_path, partner):
    """Write block records to a formatted XLSX file."""
    try:
        import openpyxl
        from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    except ImportError:
        print("openpyxl not installed. Install with: pip install openpyxl")
        print("Falling back to CSV output.")
        csv_path = output_path.with_suffix(".csv")
        write_csv(records, csv_path)
        return

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Block List"

    headers = list(records[0].keys())
    col_widths = [22, 35, 30, 10, 14, 14, 22, 12, 10, 38]

    header_font = Font(name="Arial", bold=True, color="FFFFFF", size=11)
    header_fill = PatternFill(start_color="2B579A", end_color="2B579A", fill_type="solid")
    data_font = Font(name="Arial", size=10)
    thin_border = Border(bottom=Side(style="thin", color="D9D9D9"))

    for i, (header, width) in enumerate(zip(headers, col_widths), 1):
        cell = ws.cell(row=1, column=i, value=header)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center")
        from openpyxl.utils import get_column_letter
        ws.column_dimensions[get_column_letter(i)].width = width

    for row_idx, r in enumerate(records, 2):
        for col_idx, key in enumerate(headers, 1):
            val = r[key]
            if key in ("GPS Latitude", "GPS Longitude"):
                val = float(val)
            elif key in ("Length (ft)", "Cost"):
                val = int(val)
            cell = ws.cell(row=row_idx, column=col_idx, value=val)
            cell.font = data_font
            cell.border = thin_border
            if key == "Cost":
                cell.number_format = "$#,##0"
            elif key in ("GPS Latitude", "GPS Longitude"):
                cell.number_format = "0.000000"

    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{len(records) + 1}"
    wb.save(output_path)


def list_partners(boundaries):
    """List all configured partners."""
    print("Configured partners:\n")
    for key, partner in boundaries["partners"].items():
        print(f"  {key}")
        print(f"    Name: {partner['name']}")
        if partner.get("website"):
            print(f"    Website: {partner['website']}")
        print(f"    Boundary: {partner['boundary'].get('notes', partner['boundary']['type'])}")
        print()


def main():
    parser = argparse.ArgumentParser(description="Block Onboarding Processor")
    parser.add_argument("--partner", help="Partner key from boundaries.json")
    parser.add_argument("--format", choices=["csv", "xlsx"], default="csv",
                        help="Output format (default: csv)")
    parser.add_argument("--download", action="store_true",
                        help="Download/refresh street centerline data")
    parser.add_argument("--force", action="store_true",
                        help="Force re-download even if data exists")
    parser.add_argument("--list-partners", action="store_true",
                        help="List configured partners")
    args = parser.parse_args()

    if args.download:
        download_data(force=args.force)
        return

    boundaries, pricing = load_config()

    if args.list_partners:
        list_partners(boundaries)
        return

    if not args.partner:
        parser.print_help()
        print("\nAvailable partners:")
        for key in boundaries["partners"]:
            print(f"  --partner {key}")
        return

    process_partner(args.partner, boundaries, pricing, args.format)


if __name__ == "__main__":
    main()
