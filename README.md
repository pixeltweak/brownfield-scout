# Brownfield Scout (Automated UK Commercial Site Scout MVP)

Self-contained Python CLI pipeline that discovers candidate unused commercial land parcels (former construction compounds, brownfield sites, depots, industrial hardstanding) within 500 m of major UK roads, measures exact area in hectares using British National Grid (`EPSG:27700`), caches satellite tiles from Google Maps Static API, triages each parcel with Gemini structured outputs, and exports a ranked CSV and JSON shortlist ready for HM Land Registry title checks.

For a plain-English, shareable breakdown of every search parameter, tag filter, AI evaluation rubric, and collaborator discussion questions, see [SEARCH_CRITERIA.md](SEARCH_CRITERIA.md).

## Setup

Requires Python 3.11 or newer.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Add your keys to `.env`:

```env
GEMINI_API_KEY=your_gemini_api_key
GOOGLE_MAPS_API_KEY=your_google_maps_static_api_key
```

## Usage

Run the full pipeline on the default Birmingham M6 J4-J10 corridor:

```bash
python scout.py \
  --bbox "52.45,-2.05,52.60,-1.65" \
  --min-area 0.5 \
  --max-sites 20 \
  --out results/m6_birmingham.csv
```

### Useful flags

- `--dry-run`: Run Overpass discovery and `EPSG:27700` area filtering without calling Google Maps or Gemini APIs.
- `--skip-ai`: Download and cache satellite tiles without calling Gemini.
- `--draw-boundary`: Overlay the OSM parcel boundary onto fetched satellite tiles.
- `--model gemini-3.5-flash-lite`: Choose the Gemini model for visual triage.
- `--cache-dir cache`: Directory for cached tiles (`cache/tiles/{osm_id}.png`).
- `--no-json`: Write only the CSV shortlist without the companion `.json` file.

## Output ranking

Shortlists are sorted descending by:

1. `apparent_status == "abandoned_empty"`
2. `direct_bellmouth_or_gate_visible == True`
3. `confidence_score`

Each row includes a clickable `google_maps_url` centred at zoom 18 in satellite view (`https://www.google.com/maps/@{lat},{lon},18z/data=!3m1!1e3`).

## Results viewer

Launch the local web viewer to inspect ranked parcels, satellite tiles, filters, and personal £3 Land Registry shortlisting:

```bash
python viewer.py --port 8765 --open
```

- Automatically discovers `.json` and `.csv` shortlists in `results/` and serves cached tiles from `cache/tiles/`.
- Supports Cards and Table views, search, status/classification/area filters, keyboard navigation (`J`/`K`, `1`/`2`/`3`, `Esc`), and exporting your starred shortlist to CSV.

## Running tests

```bash
pip install pytest
pytest
```
