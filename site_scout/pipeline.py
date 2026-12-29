"""End-to-end orchestration for the Automated UK Commercial Site Scout pipeline."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from site_scout.export import default_output_csv, export_shortlist, sort_records
from site_scout.geometry import filter_candidates
from site_scout.imagery import fetch_satellite_tile
from site_scout.models import ScoutRecord
from site_scout.overpass import (
    DEFAULT_BBOX,
    DEFAULT_OVERPASS_URL,
    fetch_overpass_candidates,
)
from site_scout.triage import DEFAULT_MODEL, create_genai_client, triage_satellite_tile

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PipelineConfig:
    """Runtime options for a full or partial site scout run."""

    bbox: str = DEFAULT_BBOX
    min_area_ha: float = 0.5
    max_sites: int = 25
    out_csv: Path | None = None
    write_json: bool = True
    cache_dir: Path = Path("cache")
    zoom: int = 17
    draw_boundary: bool = False
    force_refresh_tiles: bool = False
    model: str = DEFAULT_MODEL
    overpass_url: str = DEFAULT_OVERPASS_URL
    timeout: int = 60
    road_buffer_m: int = 500
    dry_run: bool = False
    skip_ai: bool = False


@dataclass(frozen=True)
class PipelineSummary:
    """Summary counts and output paths returned after a pipeline run."""

    raw_elements: int
    filtered_candidates: int
    tiles_cached: int
    tiles_downloaded: int
    assessments_completed: int
    errors: int
    out_csv: Path
    out_json: Path | None
    records: list[ScoutRecord]


def run_pipeline(
    config: PipelineConfig,
    *,
    gemini_api_key: str | None = None,
    google_maps_api_key: str | None = None,
    http_session: Any | None = None,
    genai_client: Any | None = None,
) -> PipelineSummary:
    """Execute Steps 1 to 5 from bounding box query through CSV/JSON export."""
    load_dotenv()
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")

    maps_key = google_maps_api_key if google_maps_api_key is not None else os.getenv("GOOGLE_MAPS_API_KEY", "")
    ai_key = gemini_api_key if gemini_api_key is not None else os.getenv("GEMINI_API_KEY", "")

    if not config.dry_run and not maps_key:
        raise ValueError(
            "Missing GOOGLE_MAPS_API_KEY. Set it in .env or the environment, "
            "or run with --dry-run to test Overpass discovery and area filtering."
        )
    if not config.dry_run and not config.skip_ai and not ai_key and genai_client is None:
        raise ValueError(
            "Missing GEMINI_API_KEY. Set it in .env or the environment, "
            "or run with --skip-ai or --dry-run."
        )

    logger.info("Step 1: Querying Overpass API for bbox %s", config.bbox)
    raw_elements = fetch_overpass_candidates(
        config.bbox,
        overpass_url=config.overpass_url,
        timeout=config.timeout,
        road_buffer_m=config.road_buffer_m,
        session=http_session,
    )
    logger.info("Overpass returned %d raw elements.", len(raw_elements))

    logger.info(
        "Step 2: Filtering polygons >= %.2f ha using EPSG:27700 (max %d sites).",
        config.min_area_ha,
        config.max_sites,
    )
    candidates = filter_candidates(
        raw_elements,
        min_area_ha=config.min_area_ha,
        max_sites=config.max_sites,
    )
    logger.info("Retained %d candidate sites.", len(candidates))

    active_genai_client = None
    if not config.dry_run and not config.skip_ai:
        active_genai_client = genai_client or create_genai_client(ai_key)

    records: list[ScoutRecord] = []
    tiles_cached = 0
    tiles_downloaded = 0
    assessments_completed = 0
    errors = 0

    for index, candidate in enumerate(candidates, start=1):
        if config.dry_run:
            records.append(ScoutRecord(candidate=candidate))
            continue

        logger.info(
            "[%d/%d] Processing %s (%.2f ha, %s)",
            index,
            len(candidates),
            candidate.osm_id,
            candidate.area_ha,
            candidate.landuse_tag,
        )
        tile_path: Path | None = None
        assessment = None
        error_msg: str | None = None

        try:
            tile_result = fetch_satellite_tile(
                candidate,
                api_key=maps_key,
                cache_dir=config.cache_dir,
                zoom=config.zoom,
                draw_boundary=config.draw_boundary,
                force_refresh=config.force_refresh_tiles,
                session=http_session,
            )
            tile_path = tile_result.path
            if tile_result.from_cache:
                tiles_cached += 1
            else:
                tiles_downloaded += 1

            if not config.skip_ai:
                assessment = triage_satellite_tile(
                    tile_path,
                    candidate,
                    model=config.model,
                    draw_boundary=config.draw_boundary,
                    client=active_genai_client,
                )
                assessments_completed += 1
        except Exception as exc:  # noqa: BLE001
            errors += 1
            error_msg = str(exc)
            logger.error("Failed processing %s: %s", candidate.osm_id, exc)

        records.append(
            ScoutRecord(
                candidate=candidate,
                tile_path=str(tile_path) if tile_path else None,
                assessment=assessment,
                error=error_msg,
            )
        )

    out_csv = config.out_csv or default_output_csv()
    ranked_records = sort_records(records)
    csv_path, json_path = export_shortlist(
        ranked_records,
        out_csv,
        write_json=config.write_json,
    )

    logger.info("Exported %d records to %s", len(ranked_records), csv_path)
    return PipelineSummary(
        raw_elements=len(raw_elements),
        filtered_candidates=len(candidates),
        tiles_cached=tiles_cached,
        tiles_downloaded=tiles_downloaded,
        assessments_completed=assessments_completed,
        errors=errors,
        out_csv=csv_path,
        out_json=json_path,
        records=ranked_records,
    )
