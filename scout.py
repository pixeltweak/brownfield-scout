#!/usr/bin/env python3
"""CLI entrypoint for the Automated UK Commercial Site Scout."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from site_scout.overpass import DEFAULT_BBOX, DEFAULT_OVERPASS_URL
from site_scout.pipeline import PipelineConfig, run_pipeline
from site_scout.triage import DEFAULT_MODEL


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="scout.py",
        description=(
            "Automated UK Commercial Site Scout: discover, measure (EPSG:27700), "
            "retrieve satellite tiles, and run Gemini visual triage for candidate "
            "commercial land parcels near major UK roads."
        ),
    )
    parser.add_argument(
        "--bbox",
        default=DEFAULT_BBOX,
        help=(
            "Bounding box as 'min_lat,min_lon,max_lat,max_lon' "
            f"(default: {DEFAULT_BBOX}, Birmingham M6 corridor J4-J10)."
        ),
    )
    parser.add_argument(
        "--min-area",
        type=float,
        default=0.5,
        help="Minimum parcel area in hectares measured in EPSG:27700 (default: 0.5).",
    )
    parser.add_argument(
        "--max-sites",
        type=int,
        default=25,
        help="Maximum number of largest surviving candidates to process (default: 25).",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Output CSV path (default: results/shortlist_<timestamp>.csv).",
    )
    parser.add_argument(
        "--model",
        default=DEFAULT_MODEL,
        help=f"Gemini model for visual triage (default: {DEFAULT_MODEL}).",
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=Path("cache"),
        help="Directory for cached satellite tiles (default: ./cache).",
    )
    parser.add_argument(
        "--zoom",
        type=int,
        default=17,
        help="Google Maps Static API zoom level (default: 17).",
    )
    parser.add_argument(
        "--draw-boundary",
        action="store_true",
        help="Draw the OSM parcel polygon outline on downloaded satellite tiles.",
    )
    parser.add_argument(
        "--force-refresh-tiles",
        action="store_true",
        help="Ignore locally cached PNG tiles and re-download from Google Maps Static API.",
    )
    parser.add_argument(
        "--road-buffer",
        type=int,
        default=500,
        help="Distance buffer in metres from major roads in Overpass query (default: 500).",
    )
    parser.add_argument(
        "--overpass-url",
        default=DEFAULT_OVERPASS_URL,
        help=f"Overpass interpreter endpoint (default: {DEFAULT_OVERPASS_URL}).",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=60,
        help="Overpass query timeout in seconds (default: 60).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run Overpass discovery and EPSG:27700 filtering only; skip Google Maps and Gemini calls.",
    )
    parser.add_argument(
        "--skip-ai",
        action="store_true",
        help="Download and cache satellite tiles without calling Gemini visual triage.",
    )
    parser.add_argument(
        "--no-json",
        action="store_true",
        help="Export CSV only without writing the companion JSON shortlist.",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable verbose debug logging.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )

    config = PipelineConfig(
        bbox=args.bbox,
        min_area_ha=args.min_area,
        max_sites=args.max_sites,
        out_csv=args.out,
        write_json=not args.no_json,
        cache_dir=args.cache_dir,
        zoom=args.zoom,
        draw_boundary=args.draw_boundary,
        force_refresh_tiles=args.force_refresh_tiles,
        model=args.model,
        overpass_url=args.overpass_url,
        timeout=args.timeout,
        road_buffer_m=args.road_buffer,
        dry_run=args.dry_run,
        skip_ai=args.skip_ai,
    )

    try:
        summary = run_pipeline(config)
    except Exception as exc:  # noqa: BLE001
        logging.error("%s", exc)
        return 1

    print(
        f"Scout complete: {summary.filtered_candidates} candidates "
        f"(from {summary.raw_elements} Overpass elements) | "
        f"tiles cached={summary.tiles_cached}, downloaded={summary.tiles_downloaded} | "
        f"assessed={summary.assessments_completed}, errors={summary.errors}"
    )
    print(f"CSV shortlist:  {summary.out_csv}")
    if summary.out_json:
        print(f"JSON shortlist: {summary.out_json}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
