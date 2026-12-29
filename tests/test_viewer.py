"""Unit and HTTP integration tests for the Site Scout Results Viewer."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from site_scout.imagery import PNG_SIGNATURE
from site_scout.viewer import create_viewer_server, list_result_files, load_result_records


def _write_sample_outputs(tmp_path: Path) -> tuple[Path, Path]:
    results_dir = tmp_path / "results"
    tiles_dir = tmp_path / "cache" / "tiles"
    results_dir.mkdir(parents=True)
    tiles_dir.mkdir(parents=True)

    (tiles_dir / "way_101.png").write_bytes(PNG_SIGNATURE + b"\x00" * 128)

    json_rows = [
        {
            "osm_id": "way/101",
            "lat": 52.51,
            "lon": -1.85,
            "area_ha": 1.75,
            "landuse_tag": "brownfield",
            "google_maps_url": "https://www.google.com/maps/@52.510000,-1.850000,18z/data=!3m1!1e3",
            "site_classification": "vacant_brownfield",
            "surface_type": "crushed_stone_gravel",
            "estimated_clear_percentage": 92,
            "apparent_status": "abandoned_empty",
            "direct_bellmouth_or_gate_visible": True,
            "appears_hgv_suitable": True,
            "access_notes": "Wide gated bellmouth off A452.",
            "infrastructure_clues": ["heras fencing", "haul road"],
            "visual_dealbreakers": [],
            "confidence_score": 0.91,
            "one_line_verdict": "Strong candidate for £3 check.",
            "tile_path": "cache/tiles/way_101.png",
            "error": None,
        }
    ]
    (results_dir / "m6_birmingham.json").write_text(json.dumps(json_rows), encoding="utf-8")
    (results_dir / "m6_birmingham.csv").write_text("osm_id\nway/101\n", encoding="utf-8")

    csv_only = (
        "osm_id,lat,lon,area_ha,landuse_tag,apparent_status,"
        "direct_bellmouth_or_gate_visible,appears_hgv_suitable,"
        "infrastructure_clues,visual_dealbreakers,confidence_score,one_line_verdict\n"
        "way/202,52.52,-1.81,2.4,construction,abandoned_empty,True,False,"
        "cabins; fencing,pylons,0.84,Check pylon clearance.\n"
    )
    (results_dir / "csv_only.csv").write_text(csv_only, encoding="utf-8")
    return results_dir, tmp_path / "cache"


def test_list_and_load_results_prefers_json_and_parses_csv(tmp_path: Path) -> None:
    results_dir, cache_dir = _write_sample_outputs(tmp_path)
    tiles_dir = cache_dir / "tiles"

    files = list_result_files(results_dir)
    names = {item["name"] for item in files}
    assert names == {"m6_birmingham.json", "csv_only.csv"}

    json_records = load_result_records(results_dir / "m6_birmingham.json", tiles_dir)
    assert len(json_records) == 1
    assert json_records[0]["tile_url"] == "/tiles/way_101.png"
    assert json_records[0]["direct_bellmouth_or_gate_visible"] is True

    csv_records = load_result_records(results_dir / "csv_only.csv", tiles_dir)
    assert len(csv_records) == 1
    rec = csv_records[0]
    assert rec["osm_id"] == "way/202"
    assert rec["area_ha"] == 2.4
    assert rec["direct_bellmouth_or_gate_visible"] is True
    assert rec["appears_hgv_suitable"] is False
    assert rec["infrastructure_clues"] == ["cabins", "fencing"]
    assert rec["visual_dealbreakers"] == ["pylons"]
    assert rec["tile_url"] is None


def test_viewer_http_endpoints_and_path_traversal_guard(tmp_path: Path) -> None:
    results_dir, cache_dir = _write_sample_outputs(tmp_path)
    server = create_viewer_server(
        host="127.0.0.1",
        port=0,
        results_dir=results_dir,
        cache_dir=cache_dir,
    )
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        base = f"http://127.0.0.1:{port}"
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

        with opener.open(f"{base}/") as resp:
            assert resp.status == 200
            html = resp.read().decode("utf-8")
            assert "Site Scout Viewer" in html
            assert 'data-bds-theme="carbon" data-bds-style="sine"' in html

        with opener.open(f"{base}/bds/bds-tokens.css") as resp:
            assert resp.status == 200
            assert "--bds-yellow" in resp.read().decode("utf-8")

        with opener.open(f"{base}/api/files") as resp:
            payload = json.loads(resp.read().decode("utf-8"))
            assert len(payload["files"]) == 2

        with opener.open(f"{base}/api/results?file=m6_birmingham.json") as resp:
            payload = json.loads(resp.read().decode("utf-8"))
            assert payload["count"] == 1
            assert payload["records"][0]["tile_url"] == "/tiles/way_101.png"

        with opener.open(f"{base}/tiles/way_101.png") as resp:
            assert resp.status == 200
            assert resp.headers["Content-Type"].startswith("image/png")
            assert resp.read().startswith(PNG_SIGNATURE)

        # Path traversal must be rejected with HTTP 400
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            opener.open(f"{base}/api/results?file=../.env")
        assert exc_info.value.code == 400
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
