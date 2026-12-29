"""Step 4: Multimodal Gemini visual triage with strict Pydantic structured outputs."""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any

from google import genai
from google.genai import types

from site_scout.models import CandidateSite, SiteAssessment

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "gemini-2.5-flash"

SYSTEM_PROMPT = (
    "You are a UK commercial land acquisition scout inspecting satellite imagery "
    "of a candidate site near a major UK road corridor. Evaluate this image strictly "
    "for large, unused, flat commercial viability (e.g., logistics, HGV parking, EV hub, "
    "modular build) and output ONLY valid JSON matching the schema. Do not invent facts "
    "you cannot see."
)


def _detect_mime_type(image_bytes: bytes) -> str:
    if image_bytes.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    return "image/png"


def build_user_prompt(candidate: CandidateSite, *, draw_boundary: bool = False) -> str:
    """Build concise parcel context to accompany the satellite image."""
    boundary_note = (
        " The yellow outline marks the candidate OSM parcel boundary."
        if draw_boundary
        else " Focus on the land parcel centred in this satellite tile."
    )
    return (
        f"Inspect this satellite tile for candidate {candidate.osm_id} "
        f"(OSM tag: {candidate.landuse_tag}, measured area: {candidate.area_ha:.2f} ha, "
        f"centroid: {candidate.lat:.6f}, {candidate.lon:.6f})."
        f"{boundary_note} "
        "Return strict JSON matching SiteAssessment and assess whether this parcel "
        "warrants a £3 HM Land Registry title check."
    )


def create_genai_client(api_key: str) -> genai.Client:
    """Create a configured google-genai client (supporting AI Studio and Vertex Express keys)."""
    if not api_key:
        raise ValueError("GEMINI_API_KEY is required for AI visual triage.")
    use_vertex_express = api_key.startswith("AQ.")
    if use_vertex_express:
        return genai.Client(vertexai=True, api_key=api_key)
    return genai.Client(api_key=api_key)


def triage_satellite_tile(
    tile_path: Path,
    candidate: CandidateSite,
    *,
    api_key: str | None = None,
    model: str = DEFAULT_MODEL,
    draw_boundary: bool = False,
    max_retries: int = 3,
    backoff_seconds: float = 2.0,
    client: Any | None = None,
) -> SiteAssessment:
    """Run Gemini multimodal structured output triage on a satellite tile image."""
    image_bytes = tile_path.read_bytes()
    mime_type = _detect_mime_type(image_bytes)
    active_client = client or create_genai_client(api_key or "")

    user_prompt = build_user_prompt(candidate, draw_boundary=draw_boundary)
    image_part = types.Part.from_bytes(data=image_bytes, mime_type=mime_type)
    config = types.GenerateContentConfig(
        system_instruction=SYSTEM_PROMPT,
        response_mime_type="application/json",
        response_schema=SiteAssessment,
        temperature=0.1,
    )

    last_error: Exception | None = None
    for attempt in range(1, max_retries + 1):
        try:
            response = active_client.models.generate_content(
                model=model,
                contents=[image_part, user_prompt],
                config=config,
            )
            parsed = getattr(response, "parsed", None)
            if isinstance(parsed, SiteAssessment):
                return parsed
            if isinstance(parsed, dict):
                return SiteAssessment.model_validate(parsed)

            raw_text = getattr(response, "text", None)
            if not raw_text:
                raise ValueError("Gemini returned an empty response body.")
            return SiteAssessment.model_validate_json(raw_text)
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            if attempt >= max_retries:
                break
            sleep_for = backoff_seconds * (2 ** (attempt - 1))
            logger.warning(
                "Gemini triage failed for %s (attempt %d/%d): %s. Retrying in %.1fs.",
                candidate.osm_id,
                attempt,
                max_retries,
                exc,
                sleep_for,
            )
            time.sleep(sleep_for)

    raise RuntimeError(
        f"Gemini triage failed for {candidate.osm_id} after {max_retries} attempts: {last_error}"
    ) from last_error
