"""Step 2: Spatial conversion, EPSG:27700 area calculation, and candidate filtering."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

import numpy as np
from pyproj import Transformer
from shapely import transform as shapely_transform
from shapely.geometry import GeometryCollection, LineString, MultiPolygon, Polygon
from shapely.geometry.base import BaseGeometry
from shapely.ops import polygonize, unary_union
from shapely.validation import make_valid

from site_scout.models import CandidateSite

WGS84_TO_BNG = Transformer.from_crs("EPSG:4326", "EPSG:27700", always_xy=True)
BNG_TO_WGS84 = Transformer.from_crs("EPSG:27700", "EPSG:4326", always_xy=True)

SQUARE_METRES_PER_HECTARE = 10_000.0


def _extract_polygonal(geom: BaseGeometry) -> Polygon | MultiPolygon | None:
    """Normalise a geometry to a valid non-empty Polygon or MultiPolygon."""
    if geom.is_empty:
        return None
    if not geom.is_valid:
        geom = make_valid(geom)

    if isinstance(geom, (Polygon, MultiPolygon)):
        return geom if not geom.is_empty else None

    if isinstance(geom, GeometryCollection):
        polys: list[Polygon] = []
        for sub in geom.geoms:
            if isinstance(sub, Polygon) and not sub.is_empty:
                polys.append(sub)
            elif isinstance(sub, MultiPolygon) and not sub.is_empty:
                polys.extend(sub.geoms)
        if not polys:
            return None
        merged = unary_union(polys)
        if isinstance(merged, (Polygon, MultiPolygon)) and not merged.is_empty:
            return merged
    return None


def _way_to_polygon(element: dict[str, Any]) -> Polygon | MultiPolygon | None:
    """Convert an Overpass way element with geometry into a WGS84 Shapely polygon."""
    raw_geom = element.get("geometry")
    if not isinstance(raw_geom, list) or len(raw_geom) < 4:
        return None

    coords = [(float(pt["lon"]), float(pt["lat"])) for pt in raw_geom if "lat" in pt and "lon" in pt]
    if len(coords) < 4 or coords[0] != coords[-1]:
        return None

    return _extract_polygonal(Polygon(coords))


def _relation_to_polygon(element: dict[str, Any]) -> Polygon | MultiPolygon | None:
    """Assemble an Overpass multipolygon relation from outer and inner way members."""
    members = element.get("members")
    if not isinstance(members, list):
        return None

    outer_lines: list[LineString] = []
    inner_lines: list[LineString] = []

    for member in members:
        if member.get("type") != "way":
            continue
        raw_geom = member.get("geometry")
        if not isinstance(raw_geom, list) or len(raw_geom) < 2:
            continue
        coords = [
            (float(pt["lon"]), float(pt["lat"]))
            for pt in raw_geom
            if "lat" in pt and "lon" in pt
        ]
        if len(coords) < 2:
            continue

        line = LineString(coords)
        role = member.get("role", "")
        if role == "inner":
            inner_lines.append(line)
        elif role in ("outer", ""):
            outer_lines.append(line)

    if not outer_lines:
        return None

    outer_polys = list(polygonize(outer_lines))
    if not outer_polys:
        # Fallback for single closed outer rings when polygonize yields nothing
        for line in outer_lines:
            coords = list(line.coords)
            if len(coords) >= 4 and coords[0] == coords[-1]:
                poly = _extract_polygonal(Polygon(coords))
                if poly is not None:
                    outer_polys.append(poly)
    if not outer_polys:
        return None

    combined: BaseGeometry = unary_union(outer_polys)

    if inner_lines:
        inner_polys = list(polygonize(inner_lines))
        if inner_polys:
            combined = combined.difference(unary_union(inner_polys))

    return _extract_polygonal(combined)


def element_to_polygon(element: dict[str, Any]) -> Polygon | MultiPolygon | None:
    """Convert a supported Overpass element (way or relation) to a WGS84 polygon."""
    el_type = element.get("type")
    if el_type == "way":
        return _way_to_polygon(element)
    if el_type == "relation":
        return _relation_to_polygon(element)
    return None


def _extract_boundary_coords(
    geom: Polygon | MultiPolygon,
    max_vertices: int = 40,
) -> list[tuple[float, float]]:
    """Return simplified exterior ring coordinates as (lat, lon) pairs for map overlays."""
    primary = geom if isinstance(geom, Polygon) else max(geom.geoms, key=lambda p: p.area)
    coords = list(primary.exterior.coords)
    if len(coords) > max_vertices:
        simplified = primary.simplify(0.00005, preserve_topology=True)
        if isinstance(simplified, Polygon) and not simplified.is_empty:
            coords = list(simplified.exterior.coords)
    if len(coords) > max_vertices:
        step = max(1, len(coords) // (max_vertices - 1))
        coords = coords[::step]
        if coords[-1] != coords[0]:
            coords.append(coords[0])
    return [(round(lat, 6), round(lon, 6)) for lon, lat in coords]


def _landuse_label(tags: dict[str, str]) -> str:
    """Extract the most informative landuse or surface tag label."""
    if "landuse" in tags and tags["landuse"]:
        return tags["landuse"]
    if "surface" in tags and tags["surface"]:
        return f"surface:{tags['surface']}"
    return "unknown"


def _to_bng_coords(coords: np.ndarray) -> np.ndarray:
    x, y = WGS84_TO_BNG.transform(coords[:, 0], coords[:, 1])
    return np.column_stack((x, y))


def calculate_area_and_centroid(geom_wgs84: Polygon | MultiPolygon) -> tuple[float, float, float]:
    """Reproject a WGS84 polygon to EPSG:27700 and return (area_ha, centroid_lat, centroid_lon)."""
    geom_bng = shapely_transform(geom_wgs84, _to_bng_coords)
    area_ha = geom_bng.area / SQUARE_METRES_PER_HECTARE
    centroid_bng = geom_bng.centroid
    centroid_lon, centroid_lat = BNG_TO_WGS84.transform(centroid_bng.x, centroid_bng.y)
    return area_ha, float(centroid_lat), float(centroid_lon)


def filter_candidates(
    elements: Iterable[dict[str, Any]],
    *,
    min_area_ha: float = 0.5,
    max_sites: int | None = 25,
) -> list[CandidateSite]:
    """Convert Overpass elements to EPSG:27700-measured candidates above min_area_ha."""
    seen_ids: set[str] = set()
    candidates: list[CandidateSite] = []

    for element in elements:
        el_type = element.get("type")
        raw_id = element.get("id")
        if el_type not in ("way", "relation") or raw_id is None:
            continue

        osm_id = f"{el_type}/{raw_id}"
        if osm_id in seen_ids:
            continue

        poly_wgs84 = element_to_polygon(element)
        if poly_wgs84 is None:
            continue

        area_ha, centroid_lat, centroid_lon = calculate_area_and_centroid(poly_wgs84)
        if area_ha < min_area_ha:
            continue

        raw_tags = element.get("tags") or {}
        tags = {str(k): str(v) for k, v in raw_tags.items()}

        seen_ids.add(osm_id)
        candidates.append(
            CandidateSite(
                osm_id=osm_id,
                osm_type=el_type,
                numeric_id=int(raw_id),
                lat=round(centroid_lat, 6),
                lon=round(centroid_lon, 6),
                area_ha=round(area_ha, 4),
                landuse_tag=_landuse_label(tags),
                tags=tags,
                boundary_coords=_extract_boundary_coords(poly_wgs84),
            )
        )

    candidates.sort(key=lambda item: (-item.area_ha, item.osm_id))
    if max_sites is not None and max_sites > 0:
        return candidates[:max_sites]
    return candidates
