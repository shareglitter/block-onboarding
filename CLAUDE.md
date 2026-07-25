# Block Onboarding Tool

## What This Is

A tool for G Operations to generate block funding page data when onboarding new cleaning partners (civic associations, CDCs, etc.) in Philadelphia. It pulls public street data from the city, filters to a partner's geographic boundary, and produces a ready-to-import block list for Airtable/Softr.

## Architecture

- `process_blocks.py` — Main script. Takes a GeoJSON of Philly street centerlines + a boundary config, outputs a CSV/XLSX of blocks with all required fields.
- `config/boundaries.json` — Partner boundary definitions (GPS polygons).
- `config/pricing.json` — Pricing tiers by block length.
- `data/` — Downloaded city datasets (GeoJSON). Gitignored since they're large; the script downloads them automatically.
- `output/` — Generated block lists. Gitignored.

## Key Data Source

Philadelphia Street Centerlines from OpenDataPhilly:
- GitHub mirror: https://github.com/CityOfPhiladelphia/phl-open-geodata
- Raw GeoJSON: https://raw.githubusercontent.com/CityOfPhiladelphia/phl-open-geodata/master/street_centerline/street_centerline.geojson
- ~27MB, ~40,000 street segments covering the entire city

## Block Definition

A "block" = both sides of one street between two cross streets (e.g., the 1000 block of Walnut St from 10th to 11th).

## Pricing Tiers

| Length | Cost | Notes |
|--------|------|-------|
| < 150 ft | Skip | Too short |
| 150–300 ft | $100 | Only if specifically requested |
| 300–600 ft | $200 | Standard |
| 600–900 ft | $300 | |
| 900+ ft | $400 | |

Pricing config lives in `config/pricing.json` and can be updated without touching the script.

## Common Tasks

### Add a new partner

1. Get their boundary (map or cross streets describing their territory).
2. Add a polygon entry to `config/boundaries.json` with GPS corner coordinates.
3. Run: `python process_blocks.py --partner <name>`
4. Review the output CSV/XLSX, trim edge cases, then import to Airtable.

### Update pricing

Edit `config/pricing.json`. The tiers are `[min_ft, max_ft, cost]`.

### Refresh city data

Run: `python process_blocks.py --download`
This re-downloads the street centerlines GeoJSON from the city's GitHub.

## Known Gaps

- **Trash day**: Center City has 2x/week collection. Specific days require the Sanitation Collection Day Boundary GIS layer (spatial join). Not yet automated — set manually per block or by area.
- **Cross streets**: ~90% resolve automatically from intersection node mapping. The remaining ~10% (usually small/irregular streets) need manual entry.
- **Alleys/stubs**: Filtered out by street class, but some edge cases slip through. Review output for blocks < 300 ft.

## Dependencies

Python 3.8+. No external packages required (uses only stdlib: json, csv, math, collections, urllib).
Optional: `openpyxl` for XLSX output (`pip install openpyxl`).
