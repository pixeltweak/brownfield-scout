# Brownfield Scout: Search Parameters & Evaluation Brief

This document explains **what our automated UK commercial site scout searches for, how it filters and scores land parcels, and why each rule exists**. Share it with collaborators, land agents, or partners to review and agree changes before running new corridors.

---

## 1. Objective

Find **unlisted, large, flat, unused commercial land parcels** near major UK roads that are worth a **£3 HM Land Registry title check**. Examples include former HS2 or National Highways construction compounds, laydown yards, hardstanding pads, and vacant brownfield plots suitable for:

- Logistics or open commercial storage
- HGV parking / lorry parks
- EV charging hubs
- Modular commercial or industrial builds

---

## 2. Current Search Parameters (Stage by Stage)

### Stage 1: Geographic Corridor & Road Proximity (OpenStreetMap Overpass)

| Parameter | Current Setting | Why we use this | What we can change |
| :--- | :--- | :--- | :--- |
| **Search area (`--bbox`)** | `52.45,-2.05,52.60,-1.65` (Birmingham M6 corridor, J4 to J10) | High-density motorway corridor with major past infrastructure works (M6 / HS2) and strong commercial demand. | Any UK bounding box (`min_lat,min_lon,max_lat,max_lon`), e.g. M1, M4, M25, M62 corridors. |
| **Road classes** | `motorway`, `trunk`, `primary` | Commercial and HGV uses need fast strategic road access without pushing heavy traffic through residential streets. | Narrow to `motorway\|trunk` only, or include `secondary` B-roads for rural/edge-of-town yards. |
| **Distance from road (`--road-buffer`)** | `500 m` | Keeps candidates close to major junctions and feeder roads without grabbing deep rural or residential backland. | Tighten to `250 m` for roadside EV/HGV hubs, or widen to `1000 m` for open storage. |

### Stage 2: Candidate Land Types (OpenStreetMap Tags)

The query pulls polygons (`way` and `relation`) within the road buffer matching any of these tags:

| OSM Tag Filter | What it catches | Why it is included | Known trade-off |
| :--- | :--- | :--- | :--- |
| `landuse=construction` | Active or recently vacated construction compounds, earthworks, haul yards | Primary target for former HS2, National Highways, and utility laydown sites. | Can include active build sites not yet finished. |
| `landuse=brownfield` | Previously developed, cleared, or derelict land | Core target for unlisted vacant commercial plots. | Sometimes overgrown or constrained by nearby housing. |
| `landuse=depot` | Highways, rail, council, or utility depots | Often flat, surfaced, gated, and HGV-ready. | Many are still operational. |
| `landuse=industrial` | Industrial estates and commercial yards | Catches vacant plots inside wider industrial zones. | Live M6 test showed this also pulls whole 50 to 190 ha active industrial parks and water treatment works. |
| `surface=gravel\|asphalt\|compacted` + `area=yes` | Untagged hardstanding, laydown pads, crushed-stone yards | Surfaces informal or newly cleared compounds that have no `landuse` tag yet. | Occasional car parks or sports courts (filtered out by AI in Stage 4). |

### Stage 3: Size Filtering & Batch Cap (`EPSG:27700` British National Grid)

| Parameter | Current Setting | Why we use this | What we can change |
| :--- | :--- | :--- | :--- |
| **Coordinate system** | `EPSG:27700` (British National Grid) | Gives accurate area in square metres and hectares across the UK (no lat/lon distortion) and subtracts inner holes on multipolygons. | Keep fixed (`EPSG:27700` is the UK standard). |
| **Minimum area (`--min-area`)** | `0.5 ha` (5,000 m² / ~1.24 acres) | Below 0.5 ha is usually too tight for HGV turning circles, EV bays, or commercial yard layouts. | Raise to `1.0 ha+` for major logistics, or lower to `0.25 ha` for compact EV/storage hubs. |
| **Maximum area** | None currently | Ensures no large compound is excluded by default. | Add a cap (e.g. `15 ha` or `25 ha`) to exclude whole industrial estates. |
| **Batch limit (`--max-sites`)** | `25` sites default (largest first) | Controls Google Maps Static API and Gemini API spend during testing. | Increase for full corridor sweeps, or prioritise `brownfield`/`construction`/`depot` ahead of `industrial`. |

### Stage 4: Satellite Imagery Capture (Google Maps Static API)

| Parameter | Current Setting | Why we use this | What we can change |
| :--- | :--- | :--- | :--- |
| **Zoom level (`--zoom`)** | `17` (`640x640`, `scale=2`, satellite) | Shows both the parcel interior (surface, cabins, vehicles) and immediate road access in one frame. | Use `16` for very large compounds (>10 ha) or `18` for tight gate/bellmouth checks. |
| **Boundary outline (`--draw-boundary`)** | Off by default (optional flag) | Keeps raw satellite imagery unobstructed by default. | Turn on to draw a yellow OSM parcel boundary so the AI focuses strictly on the target polygon. |
| **Local tile cache** | `cache/tiles/` | Prevents duplicate Google Maps API billing when re-scoring or adjusting AI prompts. | Keep enabled (`--force-refresh-tiles` available when needed). |

### Stage 5: AI Visual Triage & Shortlist Ranking (`gemini-3.5-flash-lite`)

Every satellite tile is evaluated using a strict structured JSON schema and this exact brief:

> *"You are a UK commercial land acquisition scout inspecting satellite imagery of a candidate site near a major UK road corridor. Evaluate this image strictly for large, unused, flat commercial viability (e.g., logistics, HGV parking, EV hub, modular build) and output ONLY valid JSON matching the schema. Do not invent facts you cannot see."*

#### Fields scored on every parcel

- **Site classification:** `former_construction_compound`, `vacant_brownfield`, `active_industrial_yard`, `greenfield`, or `unusable_or_constrained`
- **Surface type:** `tarmac`, `crushed_stone_gravel`, `bare_earth`, `overgrown_scrub`, or `mixed`
- **Estimated clear percentage:** `0%` to `100%` usable open flat area
- **Apparent status:** `abandoned_empty`, `partially_used`, `actively_occupied`, or `unclear`
- **Road access:**
  - `direct_bellmouth_or_gate_visible` (`true` / `false`)
  - `appears_hgv_suitable` (`true` / `false`)
  - `access_notes` (plain description of where vehicles enter and exit)
- **Infrastructure clues:** visible evidence such as cabins, heras fencing, Jersey barriers, haul roads, or earthworks
- **Visual dealbreakers:** visible risks such as pylons, steep slopes, waterlogging, residential gardens, or active utility works
- **Confidence score:** `0.0` to `1.0`
- **One-line verdict:** pragmatic recommendation on whether the site is worth a £3 HM Land Registry title check

#### Automatic shortlist sort order

Results are ranked from highest to lowest priority in this exact order:

1. **`apparent_status == "abandoned_empty"`** (vacant sites rise to the top)
2. **`direct_bellmouth_or_gate_visible == True`** (existing vehicle access ahead of landlocked plots)
3. **`confidence_score`** (highest visual certainty first)
4. **`area_ha`** (largest area as tie-breaker)

Each row exports with a clickable zoom-18 Google Maps satellite link so humans can visually verify top picks before paying £3 at HM Land Registry.

---

## 3. Discussion Points for Collaborators

Use these questions to refine the next search run together:

1. **Target use case:** Are we optimising primarily for open storage / HGV parking, EV charging hubs, or modular industrial builds? (This changes ideal road access, surface requirements, and minimum size.)
2. **Size sweet spot:** Should we add a maximum parcel cap (for example `0.5 ha` to `15 ha`) so whole occupied industrial estates do not consume batch slots?
3. **OSM tags:** Should we drop `landuse=industrial` (or deprioritise it below `brownfield`, `construction`, `depot`, and `surface:gravel/asphalt/compacted`)?
4. **Target corridors:** Which UK motorways, A-roads, or post-construction corridors (e.g. HS2 Phase 1, M6, M1, M4, A14) should we scan next?
5. **Extra dealbreakers or signals:** Are there specific red flags we should add to the AI prompt (e.g. tight residential boundaries, solar farms, substations, visible flood/drainage basins, or minimum hardstanding percentage)?
