"""Unit tests for EPSG:27700 area calculations and Overpass geometry conversion."""

from __future__ import annotations

from pyproj import Transformer

from site_scout.geometry import filter_candidates

BNG_TO_WGS84 = Transformer.from_crs("EPSG:27700", "EPSG:4326", always_xy=True)


def _bng_rect_to_overpass_coords(
    x0: float, y0: float, width_m: float, height_m: float
) -> list[dict[str, float]]:
    """Build a closed WGS84 coordinate ring from exact BNG metre dimensions."""
    bng_ring = [
        (x0, y0),
        (x0 + width_m, y0),
        (x0 + width_m, y0 + height_m),
        (x0, y0 + height_m),
        (x0, y0),
    ]
    coords: list[dict[str, float]] = []
    for x, y in bng_ring:
        lon, lat = BNG_TO_WGS84.transform(x, y)
        coords.append({"lat": lat, "lon": lon})
    return coords


def test_exact_one_hectare_way_in_epsg27700() -> None:
    # 100m x 100m near Birmingham (BNG Easting 407000, Northing 287000) == 1.0000 ha
    element = {
        "type": "way",
        "id": 1001,
        "tags": {"landuse": "brownfield"},
        "geometry": _bng_rect_to_overpass_coords(407000, 287000, 100, 100),
    }

    candidates = filter_candidates([element], min_area_ha=0.5, max_sites=25)
    assert len(candidates) == 1
    site = candidates[0]
    assert site.osm_id == "way/1001"
    assert site.landuse_tag == "brownfield"
    assert abs(site.area_ha - 1.0) < 0.001
    assert 52.45 <= site.lat <= 52.60
    assert -2.05 <= site.lon <= -1.65


def test_filters_below_min_area_and_caps_max_sites() -> None:
    elements = [
        {
            "type": "way",
            "id": 1,
            "tags": {"landuse": "brownfield"},
            "geometry": _bng_rect_to_overpass_coords(407000, 287000, 50, 50),  # 0.25 ha
        },
        {
            "type": "way",
            "id": 2,
            "tags": {"landuse": "construction"},
            "geometry": _bng_rect_to_overpass_coords(407500, 287000, 100, 100),  # 1.0 ha
        },
        {
            "type": "way",
            "id": 3,
            "tags": {"surface": "gravel", "area": "yes"},
            "geometry": _bng_rect_to_overpass_coords(408000, 287000, 200, 150),  # 3.0 ha
        },
    ]

    candidates = filter_candidates(elements, min_area_ha=0.5, max_sites=1)
    assert len(candidates) == 1
    assert candidates[0].osm_id == "way/3"
    assert candidates[0].landuse_tag == "surface:gravel"
    assert abs(candidates[0].area_ha - 3.0) < 0.002


def test_relation_multipolygon_subtracts_inner_hole() -> None:
    # 200m x 200m outer (4.0 ha) minus 100m x 100m inner hole (1.0 ha) == 3.0 ha
    outer = _bng_rect_to_overpass_coords(407000, 287000, 200, 200)
    inner = _bng_rect_to_overpass_coords(407050, 287050, 100, 100)

    # Split outer ring into two open way segments to test polygonize stitching
    relation = {
        "type": "relation",
        "id": 5002,
        "tags": {"landuse": "depot"},
        "members": [
            {"type": "way", "role": "outer", "geometry": outer[:3]},
            {"type": "way", "role": "outer", "geometry": outer[2:]},
            {"type": "way", "role": "inner", "geometry": inner},
        ],
    }

    candidates = filter_candidates([relation], min_area_ha=0.5, max_sites=10)
    assert len(candidates) == 1
    assert candidates[0].osm_id == "relation/5002"
    assert candidates[0].landuse_tag == "depot"
    assert abs(candidates[0].area_ha - 3.0) < 0.002


def test_unclosed_way_is_ignored() -> None:
    ring = _bng_rect_to_overpass_coords(407000, 287000, 100, 100)
    open_way = {
        "type": "way",
        "id": 999,
        "tags": {"landuse": "industrial"},
        "geometry": ring[:-1],  # Not closed
    }

    assert filter_candidates([open_way], min_area_ha=0.1) == []
