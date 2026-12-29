"""Pydantic data models for candidates, AI assessments, and shortlist records."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

SiteClassification = Literal[
    "former_construction_compound",
    "vacant_brownfield",
    "active_industrial_yard",
    "greenfield",
    "unusable_or_constrained",
]

SurfaceType = Literal[
    "tarmac",
    "crushed_stone_gravel",
    "bare_earth",
    "overgrown_scrub",
    "mixed",
]

ApparentStatus = Literal[
    "abandoned_empty",
    "partially_used",
    "actively_occupied",
    "unclear",
]


class RoadAccess(BaseModel):
    """Assessment of vehicle access visible in satellite imagery."""

    direct_bellmouth_or_gate_visible: bool = Field(
        description="Whether a direct bellmouth, gated entrance, or hardstanding road access is visible."
    )
    appears_hgv_suitable: bool = Field(
        description="Whether the entrance geometry and internal surface appear suitable for HGVs."
    )
    access_notes: str = Field(
        description="Brief description of where vehicles enter or exit the site."
    )


class SiteAssessment(BaseModel):
    """Strict structured output schema returned by Gemini visual triage."""

    site_classification: SiteClassification
    surface_type: SurfaceType
    estimated_clear_percentage: int = Field(ge=0, le=100)
    apparent_status: ApparentStatus
    road_access: RoadAccess
    infrastructure_clues: list[str] = Field(default_factory=list)
    visual_dealbreakers: list[str] = Field(default_factory=list)
    confidence_score: float = Field(ge=0.0, le=1.0)
    one_line_verdict: str


class CandidateSite(BaseModel):
    """Geospatially filtered OSM land parcel candidate."""

    osm_id: str
    osm_type: Literal["way", "relation"]
    numeric_id: int
    lat: float
    lon: float
    area_ha: float
    landuse_tag: str
    tags: dict[str, str] = Field(default_factory=dict)
    boundary_coords: list[tuple[float, float]] = Field(default_factory=list)

    @property
    def google_maps_url(self) -> str:
        """Direct satellite Google Maps link centred on the parcel centroid."""
        return (
            f"https://www.google.com/maps/@{self.lat:.6f},{self.lon:.6f},"
            "18z/data=!3m1!1e3"
        )


class ScoutRecord(BaseModel):
    """Combined candidate metadata, cached tile path, and AI triage outcome."""

    candidate: CandidateSite
    tile_path: str | None = None
    assessment: SiteAssessment | None = None
    error: str | None = None

    def to_flat_dict(self, *, join_lists: bool = True) -> dict[str, Any]:
        """Flatten candidate and assessment fields for CSV or JSON export."""
        assessment = self.assessment
        clues: list[str] | str = (
            assessment.infrastructure_clues if assessment else []
        )
        dealbreakers: list[str] | str = (
            assessment.visual_dealbreakers if assessment else []
        )
        if join_lists:
            clues = "; ".join(clues)
            dealbreakers = "; ".join(dealbreakers)

        return {
            "osm_id": self.candidate.osm_id,
            "lat": round(self.candidate.lat, 6),
            "lon": round(self.candidate.lon, 6),
            "area_ha": round(self.candidate.area_ha, 4),
            "landuse_tag": self.candidate.landuse_tag,
            "google_maps_url": self.candidate.google_maps_url,
            "site_classification": (
                assessment.site_classification if assessment else None
            ),
            "surface_type": assessment.surface_type if assessment else None,
            "estimated_clear_percentage": (
                assessment.estimated_clear_percentage if assessment else None
            ),
            "apparent_status": assessment.apparent_status if assessment else None,
            "direct_bellmouth_or_gate_visible": (
                assessment.road_access.direct_bellmouth_or_gate_visible
                if assessment
                else None
            ),
            "appears_hgv_suitable": (
                assessment.road_access.appears_hgv_suitable
                if assessment
                else None
            ),
            "access_notes": (
                assessment.road_access.access_notes if assessment else None
            ),
            "infrastructure_clues": clues,
            "visual_dealbreakers": dealbreakers,
            "confidence_score": (
                round(assessment.confidence_score, 3) if assessment else None
            ),
            "one_line_verdict": (
                assessment.one_line_verdict if assessment else None
            ),
            "tile_path": self.tile_path,
            "error": self.error,
        }
