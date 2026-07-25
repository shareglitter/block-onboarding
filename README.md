# Block Onboarding Tool

Generate block funding page data for new cleaning partners in Philadelphia. Pulls public street data from the city, filters to a partner's geographic boundary, and produces a ready-to-import block list for Airtable/Softr.

## Quick Start

```bash
# Download city street data (one-time, ~27 MB)
python process_blocks.py --download

# Generate blocks for a partner
python process_blocks.py --partner washington_west

# Generate as Excel
python process_blocks.py --partner washington_west --format xlsx

# List configured partners
python process_blocks.py --list-partners
```

## Adding a New Partner

1. Open `config/boundaries.json`
2. Add an entry under `partners` with GPS coordinates defining their territory
3. Run `python process_blocks.py --partner <key>`
4. Review the output in `output/`, then import to Airtable

### Boundary formats

**Envelope** (rectangle — good for grid neighborhoods):
```json
{
  "type": "envelope",
  "west": -75.1645,
  "east": -75.1525,
  "north": 39.9535,
  "south": 39.9425
}
```

**Polygon** (for irregular boundaries):
```json
{
  "type": "polygon",
  "coordinates": [
    [-75.164, 39.953],
    [-75.152, 39.953],
    [-75.152, 39.942],
    [-75.164, 39.942],
    [-75.164, 39.953]
  ]
}
```

## Output Fields

| Field | Source | Auto? |
|-------|--------|-------|
| Block Name | Street centerlines | Yes |
| Full Name | Derived | Yes |
| Cross Streets | Intersection nodes | ~90% |
| Zip Code | Street segment data | Yes |
| GPS Lat/Lng | Segment midpoint | Yes |
| Trash Day | Sanitation boundaries | Manual |
| Length (ft) | Calculated from geometry | Yes |
| Cost | Pricing tiers | Yes |

## Data Source

[Philadelphia Street Centerlines](https://opendataphilly.org/datasets/street-centerlines/) via [OpenDataPhilly](https://opendataphilly.org) — maintained by the Philadelphia Streets Department, free for public use.

## Requirements

- Python 3.8+
- No external packages for CSV output
- `openpyxl` for Excel output: `pip install openpyxl`
