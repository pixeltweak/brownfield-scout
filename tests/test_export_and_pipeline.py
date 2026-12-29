"""Integration tests for Overpass query validation, ranking, export, and full pipeline."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest
from pyproj import Transformer

from site_scout.export import export_shortlist, sort_records
from site_scout.imagery import PNG_SIGNATURE
from site_scout.models import CandidateSite, RoadAccess, ScoutRecord, SiteAssessment
from site_scout.overpass import build_overpass_query, parse_bbox
from site_scout.pipeline import PipelineConfig, run_pipeline

BNG_TO_WGS84 = Transformer.from_crs("EPSG:27700", "EPSG:4326", always_xy=True)


def _rect_geometry(x0: float, y0: float, width_m: float, height_m: float) -> list[dict[str, float]]:
    pts = [
        (x0, y0),
        (x0 + width_m, y0),
        (x0 + width_m, y0 + height_m),
        (x0, y0 + height_m),
        (x0, y0),
    ]
    return [
        {"lon": lon, "lat": lat}
        for lon, lat in (BNG_TO_WGS84.transform(x, y) for x, y in pts)
    ]


def test_parse_bbox_and_overpass_query() -> None:
    assert parse_bbox("52.45,-2.05,52.60,-1.65") == (52.45, -2.05, 52.60, -1.65)
    query = build_overpass_query("52.45,-2.05,52.60,-1.65")
    assert "[bbox:52.45,-2.05,52.6,-1.65]" in query
    assert 'way["highway"~"motorway|trunk|primary"]->.roads;' in query
    assert 'way["landuse"~"construction|brownfield|depot|industrial"](around.roads:500);' in query
    assert 'relation["landuse"~"construction|brownfield|depot|industrial"](around.roads:500);' in query
    assert 'way["surface"~"gravel|asphalt|compacted"]["area"="yes"](around.roads:500);' in query

    with pytest.raises(ValueError):
        parse_bbox("52.60,-2.05,52.45,-1.65")


def _make_record(
    osm_id: str,
    *,
    apparent_status: str,
    bellmouth: bool,
    confidence: float,
    area_ha: float = 1.0,
) -> ScoutRecord:
    candidate = CandidateSite(
        osm_id=osm_id,
        osm_type="way",
        numeric_id=int(osm_id.split("/")[1]),
        lat=52.51,
        lon=-1.85,
        area_ha=area_ha,
        landuse_tag="brownfield",
    )
    assessment = SiteAssessment(
        site_classification="vacant_brownfield",
        surface_type="tarmac",
        estimated_clear_percentage=80,
        apparent_status=apparent_status,  # type: ignore[arg-type]
        road_access=RoadAccess(
            direct_bellmouth_or_gate_visible=bellmouth,
            appears_hgv_suitable=bellmouth,
            access_notes="Access from A-road.",
        ),
        infrastructure_clues=["gate", "hardstanding"],
        visual_dealbreakers=[],
        confidence_score=confidence,
        one_line_verdict="Worth £3 check.",
    )
    return ScoutRecord(candidate=candidate, tile_path=f"cache/tiles/{osm_id.replace('/', '_')}.png", assessment=assessment)


def test_sorting_and_csv_json_export(tmp_path: Path) -> None:
    records = [
        _make_record("way/1", apparent_status="actively_occupied", bellmouth=True, confidence=0.99),
        _make_record("way/2", apparent_status="abandoned_empty", bellmouth=False, confidence=0.95),
        _make_record("way/3", apparent_status="abandoned_empty", bellmouth=True, confidence=0.72),
        _make_record("way/4", apparent_status="abandoned_empty", bellmouth=True, confidence=0.91),
    ]

    ranked = sort_records(records)
    assert [r.candidate.osm_id for r in ranked] == ["way/4", "way/3", "way/2", "way/1"]

    csv_path, json_path = export_shortlist(records, tmp_path / "m6.csv")
    assert csv_path.exists()
    assert json_path is not None and json_path.exists()

    df = pd.read_csv(csv_path)
    assert list(df["osm_id"]) == ["way/4", "way/3", "way/2", "way/1"]
    assert df.loc[0, "google_maps_url"] == "https://www.google.com/maps/@52.510000,-1.850000,18z/data=!3m1!1e3"
    assert df.loc[0, "infrastructure_clues"] == "gate; hardstanding"

    loaded_json = json.loads(json_path.read_text(encoding="utf-8"))
    assert [row["osm_id"] for row in loaded_json] == ["way/4", "way/3", "way/2", "way/1"]
    assert loaded_json[0]["infrastructure_clues"] == ["gate", "hardstanding"]


def test_end_to_end_pipeline_with_cache_reuse(tmp_path: Path) -> None:
    overpass_payload = {
        "elements": [
            {
                "type": "way",
                "id": 101,
                "tags": {"landuse": "brownfield"},
                "geometry": _rect_geometry(407000, 287000, 120, 100),  # 1.2 ha
            },
            {
                "type": "way",
                "id": 102,
                "tags": {"landuse": "construction"},
                "geometry": _rect_geometry(407500, 287000, 150, 100),  # 1.5 ha
            },
            {
                "type": "way",
                "id": 103,
                "tags": {"landuse": "depot"},
                "geometry": _rect_geometry(408000, 287000, 40, 40),  # 0.16 ha (filtered out)
            },
        ]
    }

    class _MockHTTPResponse:
        def __init__(self, *, json_data=None, content: bytes = b"", content_type: str = "application/json"):
            self._json = json_data
            self.content = content
            self.headers = {"Content-Type": content_type}
            self.status_code = 200

        def raise_for_status(self) -> None:
            return None

        def json(self):
            return self._json

    class _MockSession:
        def __init__(self) -> None:
            self.post_calls = 0
            self.get_calls = 0

        def post(self, url: str, data=None, headers=None, timeout: int = 60):
            self.post_calls += 1
            return _MockHTTPResponse(json_data=overpass_payload)

        def get(self, url: str, timeout: int = 30):
            self.get_calls += 1
            return _MockHTTPResponse(
                content=PNG_SIGNATURE + b"\x00" * 128,
                content_type="image/png",
            )

    class _MockGenAIModels:
        def generate_content(self, *, model, contents, config):
            prompt_text = contents[1]
            is_best = "way/101" in prompt_text
            assessment = SiteAssessment(
                site_classification="former_construction_compound" if is_best else "active_industrial_yard",
                surface_type="crushed_stone_gravel",
                estimated_clear_percentage=95 if is_best else 20,
                apparent_status="abandoned_empty" if is_best else "actively_occupied",
                road_access=RoadAccess(
                    direct_bellmouth_or_gate_visible=True,
                    appears_hgv_suitable=True,
                    access_notes="Direct entrance off A-road.",
                ),
                infrastructure_clues=["fencing"],
                visual_dealbreakers=[],
                confidence_score=0.92 if is_best else 0.85,
                one_line_verdict="Worth £3 check." if is_best else "Occupied yard; skip.",
            )
            return SimpleNamespace(parsed=assessment, text=assessment.model_dump_json())

    session = _MockSession()
    genai_client = SimpleNamespace(models=_MockGenAIModels())
    config = PipelineConfig(
        bbox="52.45,-2.05,52.60,-1.65",
        min_area_ha=0.5,
        max_sites=20,
        out_csv=tmp_path / "results" / "m6_birmingham.csv",
        cache_dir=tmp_path / "cache",
    )

    first = run_pipeline(
        config,
        gemini_api_key="TEST_GEMINI",
        google_maps_api_key="TEST_MAPS",
        http_session=session,
        genai_client=genai_client,
    )
    assert first.raw_elements == 3
    assert first.filtered_candidates == 2
    assert first.tiles_downloaded == 2
    assert first.tiles_cached == 0
    assert first.assessments_completed == 2
    assert first.errors == 0
    assert first.records[0].candidate.osm_id == "way/101"
    assert session.get_calls == 2

    # Second run reuses cached satellite tiles with zero new Static Maps requests
    second = run_pipeline(
        config,
        gemini_api_key="TEST_GEMINI",
        google_maps_api_key="TEST_MAPS",
        http_session=session,
        genai_client=genai_client,
    )
    assert second.tiles_downloaded == 0
    assert second.tiles_cached == 2
    assert session.get_calls == 2
