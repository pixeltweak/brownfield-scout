"""Unit tests for Gemini multimodal structured triage and Pydantic schema enforcement."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from site_scout.imagery import PNG_SIGNATURE
from site_scout.models import CandidateSite, SiteAssessment
from site_scout.triage import SYSTEM_PROMPT, triage_satellite_tile


def _sample_assessment_payload() -> dict:
    return {
        "site_classification": "former_construction_compound",
        "surface_type": "crushed_stone_gravel",
        "estimated_clear_percentage": 90,
        "apparent_status": "abandoned_empty",
        "road_access": {
            "direct_bellmouth_or_gate_visible": True,
            "appears_hgv_suitable": True,
            "access_notes": "Wide tarmac bellmouth off the A452 on the eastern edge.",
        },
        "infrastructure_clues": ["perimeter heras fencing", "haul road", "concrete pad"],
        "visual_dealbreakers": [],
        "confidence_score": 0.91,
        "one_line_verdict": "Strong vacant compound with direct HGV bellmouth; worth £3 Land Registry title check.",
    }


def _sample_candidate() -> CandidateSite:
    return CandidateSite(
        osm_id="way/42",
        osm_type="way",
        numeric_id=42,
        lat=52.5,
        lon=-1.8,
        area_ha=1.6,
        landuse_tag="construction",
    )


class _FakeModels:
    def __init__(self, response_obj):
        self.response_obj = response_obj
        self.captured_kwargs: dict | None = None

    def generate_content(self, **kwargs):
        self.captured_kwargs = kwargs
        return self.response_obj


def test_site_assessment_rejects_invalid_values() -> None:
    payload = _sample_assessment_payload()
    payload["confidence_score"] = 1.5
    with pytest.raises(ValidationError):
        SiteAssessment.model_validate(payload)

    payload = _sample_assessment_payload()
    payload["apparent_status"] = "probably_free"
    with pytest.raises(ValidationError):
        SiteAssessment.model_validate(payload)


def test_triage_satellite_tile_parses_json_response(tmp_path: Path) -> None:
    tile = tmp_path / "way_42.png"
    tile.write_bytes(PNG_SIGNATURE + b"\x00" * 128)

    payload = _sample_assessment_payload()
    fake_models = _FakeModels(SimpleNamespace(parsed=None, text=json.dumps(payload)))
    fake_client = SimpleNamespace(models=fake_models)

    result = triage_satellite_tile(
        tile,
        _sample_candidate(),
        model="gemini-3.5-flash-lite",
        client=fake_client,
    )

    assert isinstance(result, SiteAssessment)
    assert result.site_classification == "former_construction_compound"
    assert result.apparent_status == "abandoned_empty"
    assert result.road_access.direct_bellmouth_or_gate_visible is True
    assert fake_models.captured_kwargs is not None
    assert fake_models.captured_kwargs["model"] == "gemini-3.5-flash-lite"
    assert fake_models.captured_kwargs["config"].system_instruction == SYSTEM_PROMPT
    assert fake_models.captured_kwargs["config"].response_mime_type == "application/json"
    assert fake_models.captured_kwargs["config"].response_schema is SiteAssessment
