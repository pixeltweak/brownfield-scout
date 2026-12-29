"""Step 5: Shortlist ranking and CSV/JSON export."""

from __future__ import annotations

import json
from collections.abc import Iterable
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from site_scout.models import ScoutRecord

CSV_COLUMNS = [
    "osm_id",
    "lat",
    "lon",
    "area_ha",
    "landuse_tag",
    "google_maps_url",
    "site_classification",
    "surface_type",
    "estimated_clear_percentage",
    "apparent_status",
    "direct_bellmouth_or_gate_visible",
    "appears_hgv_suitable",
    "access_notes",
    "infrastructure_clues",
    "visual_dealbreakers",
    "confidence_score",
    "one_line_verdict",
    "tile_path",
    "error",
]


def default_output_csv(results_dir: Path = Path("results")) -> Path:
    """Build a timestamped default CSV output path."""
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    return results_dir / f"shortlist_{timestamp}.csv"


def _sort_key(record: ScoutRecord) -> tuple[int, int, int, float, float, str]:
    assessment = record.assessment
    if assessment is None:
        return (0, 0, 0, -1.0, record.candidate.area_ha, "")

    is_abandoned_empty = 1 if assessment.apparent_status == "abandoned_empty" else 0
    has_direct_access = (
        1 if assessment.road_access.direct_bellmouth_or_gate_visible else 0
    )
    return (
        1,
        is_abandoned_empty,
        has_direct_access,
        assessment.confidence_score,
        record.candidate.area_ha,
        record.candidate.osm_id,
    )


def sort_records(records: Iterable[ScoutRecord]) -> list[ScoutRecord]:
    """Sort shortlist records by abandoned_empty, direct road access, and confidence_score."""
    return sorted(records, key=_sort_key, reverse=True)


def export_shortlist(
    records: Iterable[ScoutRecord],
    out_csv: Path,
    *,
    write_json: bool = True,
    out_json: Path | None = None,
) -> tuple[Path, Path | None]:
    """Export sorted shortlist records to CSV and optional companion JSON."""
    ranked = sort_records(records)
    out_csv.parent.mkdir(parents=True, exist_ok=True)

    csv_rows = [record.to_flat_dict(join_lists=True) for record in ranked]
    df = pd.DataFrame(csv_rows, columns=CSV_COLUMNS)
    df.to_csv(out_csv, index=False)

    json_path: Path | None = None
    if write_json:
        json_path = out_json or out_csv.with_suffix(".json")
        json_path.parent.mkdir(parents=True, exist_ok=True)
        json_rows = [record.to_flat_dict(join_lists=False) for record in ranked]
        json_path.write_text(json.dumps(json_rows, indent=2), encoding="utf-8")

    return out_csv, json_path
