"""Local HTTP server and data loader for the Site Scout Results Viewer."""

from __future__ import annotations

import csv
import json
import mimetypes
import socketserver
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

UI_HTML_PATH = Path(__file__).with_name("viewer_ui.html")
BDS_TOKENS_PATH = (
    Path.home()
    / ".gemini"
    / "config"
    / "plugins"
    / "bds"
    / "skills"
    / "bds"
    / "resources"
    / "bds-tokens.css"
)

FALLBACK_BDS_TOKENS_CSS = """
:root {
  --bds-carbon: #111111;
  --bds-graphite: #1C1C1F;
  --bds-paper: #F6F4EE;
  --bds-white: #FFFFFF;
  --bds-red: #D62818;
  --bds-red-hover: #B51F12;
  --bds-blue: #134BB8;
  --bds-blue-hover: #0E3B94;
  --bds-yellow: #F5C400;
  --bds-yellow-hover: #DBAE00;
  --bds-font-sans: "Helvetica Neue", Helvetica, Arial, system-ui, sans-serif;
  --bds-font-mono: ui-monospace, "SF Mono", Menlo, Monaco, Consolas, monospace;
  --bds-radius: 0px;
  --bds-radius-lg: 0px;
  --bds-radius-pill: 0px;
  --bds-border-width: 2px;
  --bds-focus-ring: 3px solid #F5C400;
  --bds-heading-transform: uppercase;
  --bds-btn-transform: uppercase;
  --bds-surface: #111111;
  --bds-surface-alt: #1C1C1F;
  --bds-ink: #F6F4EE;
  --bds-ink-muted: #B8B4AA;
  --bds-border: #3A3A40;
  --bds-border-strong: #F6F4EE;
  --bds-shadow: 4px 4px 0 #F5C400;
  --bds-shadow-sm: 2px 2px 0 #F5C400;
  --bds-link: #F5C400;
  --bds-link-danger: #FF8A80;
  --bds-rail-bg: #111111;
  --bds-rail-ink: #F6F4EE;
  --bds-rail-muted: #B8B4AA;
  --bds-rail-border: #F5C400;
  --bds-rail-border-width: 3px;
}
[data-bds-theme="paper"] {
  --bds-surface: #F6F4EE;
  --bds-surface-alt: #FFFFFF;
  --bds-ink: #111111;
  --bds-ink-muted: #524F48;
  --bds-border: #111111;
  --bds-border-strong: #111111;
  --bds-shadow: 4px 4px 0 #111111;
  --bds-shadow-sm: 2px 2px 0 #111111;
  --bds-link: #134BB8;
  --bds-link-danger: #D62818;
}
[data-bds-style="sine"] {
  --bds-font-sans: -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", Roboto, sans-serif;
  --bds-radius: 8px;
  --bds-radius-lg: 14px;
  --bds-radius-pill: 999px;
  --bds-border-width: 1px;
  --bds-heading-transform: none;
  --bds-btn-transform: none;
  --bds-blue: #2563EB;
  --bds-red: #DC2626;
  --bds-yellow: #10B981;
  --bds-focus-ring: 3px solid #2563EB;
  --bds-rail-bg: #0F172A;
  --bds-rail-ink: #F8FAFC;
  --bds-rail-muted: #94A3B8;
  --bds-rail-border: #1E293B;
  --bds-rail-border-width: 1px;
}
[data-bds-style="sine"][data-bds-theme="paper"] {
  --bds-surface: #F8FAFC;
  --bds-surface-alt: #FFFFFF;
  --bds-ink: #0F172A;
  --bds-ink-muted: #64748B;
  --bds-border: #E2E8F0;
  --bds-border-strong: #CBD5E1;
  --bds-shadow: 0 4px 16px rgba(15, 23, 42, 0.06);
  --bds-shadow-sm: 0 6px 18px rgba(15, 23, 42, 0.08);
  --bds-link: #2563EB;
  --bds-link-danger: #DC2626;
}
[data-bds-style="sine"][data-bds-theme="carbon"] {
  --bds-surface: #0B1120;
  --bds-surface-alt: #111827;
  --bds-ink: #F8FAFC;
  --bds-ink-muted: #94A3B8;
  --bds-border: #1E293B;
  --bds-border-strong: #334155;
  --bds-shadow: 0 4px 16px rgba(0, 0, 0, 0.35);
  --bds-shadow-sm: 0 6px 18px rgba(0, 0, 0, 0.4);
  --bds-link: #60A5FA;
  --bds-link-danger: #F87171;
}
"""


def _safe_resolve(base_dir: Path, filename: str) -> Path | None:
    """Resolve a single relative path inside base_dir, rejecting path traversal."""
    if not filename or "/" in filename or "\\" in filename or filename in (".", ".."):
        return None
    base_resolved = base_dir.resolve()
    candidate = (base_resolved / filename).resolve()
    if candidate.parent != base_resolved:
        return None
    return candidate


def _parse_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if value is None or value == "":
        return None
    lowered = str(value).strip().lower()
    if lowered in ("true", "1", "yes"):
        return True
    if lowered in ("false", "0", "no"):
        return False
    return None


def _parse_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _parse_int(value: Any) -> int | None:
    parsed = _parse_float(value)
    if parsed is None:
        return None
    return int(round(parsed))


def _parse_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if value is None or value == "":
        return []
    return [part.strip() for part in str(value).split(";") if part.strip()]


def _normalise_record(raw: dict[str, Any], tiles_dir: Path) -> dict[str, Any]:
    """Normalise a JSON or CSV record and attach a served tile_url if cached."""
    osm_id = str(raw.get("osm_id") or "").strip()
    tile_path_raw = str(raw.get("tile_path") or "").strip()

    tile_url: str | None = None
    candidate_filenames: list[str] = []
    if tile_path_raw:
        candidate_filenames.append(Path(tile_path_raw).name)
    if osm_id:
        safe_id = osm_id.replace("/", "_")
        candidate_filenames.extend([f"{safe_id}_boundary.png", f"{safe_id}.png"])

    for fname in candidate_filenames:
        resolved = _safe_resolve(tiles_dir, fname)
        if resolved is not None and resolved.is_file():
            tile_url = f"/tiles/{fname}"
            break

    def _clean_str(val: Any) -> str | None:
        if val is None:
            return None
        text = str(val).strip()
        return text if text and text.lower() != "nan" else None

    lat = _parse_float(raw.get("lat"))
    lon = _parse_float(raw.get("lon"))
    gmaps = _clean_str(raw.get("google_maps_url"))
    if not gmaps and lat is not None and lon is not None:
        gmaps = f"https://www.google.com/maps/@{lat:.6f},{lon:.6f},18z/data=!3m1!1e3"

    return {
        "osm_id": osm_id,
        "lat": lat,
        "lon": lon,
        "area_ha": _parse_float(raw.get("area_ha")),
        "landuse_tag": _clean_str(raw.get("landuse_tag")) or "unknown",
        "google_maps_url": gmaps,
        "site_classification": _clean_str(raw.get("site_classification")),
        "surface_type": _clean_str(raw.get("surface_type")),
        "estimated_clear_percentage": _parse_int(raw.get("estimated_clear_percentage")),
        "apparent_status": _clean_str(raw.get("apparent_status")),
        "direct_bellmouth_or_gate_visible": _parse_bool(
            raw.get("direct_bellmouth_or_gate_visible")
        ),
        "appears_hgv_suitable": _parse_bool(raw.get("appears_hgv_suitable")),
        "access_notes": _clean_str(raw.get("access_notes")),
        "infrastructure_clues": _parse_list(raw.get("infrastructure_clues")),
        "visual_dealbreakers": _parse_list(raw.get("visual_dealbreakers")),
        "confidence_score": _parse_float(raw.get("confidence_score")),
        "one_line_verdict": _clean_str(raw.get("one_line_verdict")),
        "tile_path": _clean_str(raw.get("tile_path")),
        "tile_url": tile_url,
        "error": _clean_str(raw.get("error")),
    }


def list_result_files(results_dir: Path) -> list[dict[str, Any]]:
    """List available shortlist datasets in results_dir, preferring JSON over duplicate CSV."""
    if not results_dir.exists():
        return []

    by_stem: dict[str, Path] = {}
    for path in sorted(results_dir.iterdir()):
        if not path.is_file():
            continue
        suffix = path.suffix.lower()
        if suffix not in (".json", ".csv"):
            continue
        existing = by_stem.get(path.stem)
        if existing is None or suffix == ".json":
            by_stem[path.stem] = path

    items: list[dict[str, Any]] = []
    for path in by_stem.values():
        stat = path.stat()
        mtime = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat()
        items.append(
            {
                "name": path.name,
                "stem": path.stem,
                "format": path.suffix.lstrip(".").lower(),
                "size_bytes": stat.st_size,
                "modified_at": mtime,
            }
        )

    items.sort(key=lambda item: item["modified_at"], reverse=True)
    return items


def load_result_records(path: Path, tiles_dir: Path) -> list[dict[str, Any]]:
    """Load and normalise records from a JSON or CSV shortlist file."""
    suffix = path.suffix.lower()
    if suffix == ".json":
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, list):
            raise ValueError(f"Expected JSON array in {path.name}.")
        raw_rows = [row for row in payload if isinstance(row, dict)]
    elif suffix == ".csv":
        with path.open("r", encoding="utf-8", newline="") as handle:
            raw_rows = list(csv.DictReader(handle))
    else:
        raise ValueError(f"Unsupported result file format: {path.name}")

    return [_normalise_record(row, tiles_dir) for row in raw_rows]


class _FastThreadingHTTPServer(ThreadingHTTPServer):
    """ThreadingHTTPServer that avoids slow reverse-DNS getfqdn() calls on bind."""

    allow_reuse_address = True

    def server_bind(self) -> None:
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name = str(host)
        self.server_port = int(port)


def create_viewer_server(
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    results_dir: Path = Path("results"),
    cache_dir: Path = Path("cache"),
) -> ThreadingHTTPServer:
    """Create a configured ThreadingHTTPServer for inspecting Site Scout outputs."""
    resolved_results = results_dir.resolve()
    resolved_tiles = (cache_dir / "tiles").resolve()

    class SiteScoutViewerHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _send_bytes(
            self,
            data: bytes,
            *,
            content_type: str,
            status: HTTPStatus = HTTPStatus.OK,
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _send_json(
            self,
            payload: Any,
            *,
            status: HTTPStatus = HTTPStatus.OK,
        ) -> None:
            body = json.dumps(payload, indent=2).encode("utf-8")
            self._send_bytes(
                body,
                content_type="application/json; charset=utf-8",
                status=status,
            )

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            route = parsed.path

            if route in ("/", "/index.html"):
                html = UI_HTML_PATH.read_bytes()
                self._send_bytes(html, content_type="text/html; charset=utf-8")
                return

            if route == "/bds/bds-tokens.css":
                css = (
                    BDS_TOKENS_PATH.read_bytes()
                    if BDS_TOKENS_PATH.is_file()
                    else FALLBACK_BDS_TOKENS_CSS.encode("utf-8")
                )
                self._send_bytes(css, content_type="text/css; charset=utf-8")
                return

            if route == "/api/files":
                files = list_result_files(resolved_results)
                self._send_json(
                    {
                        "results_dir": str(resolved_results),
                        "tiles_dir": str(resolved_tiles),
                        "files": files,
                    }
                )
                return

            if route == "/api/results":
                query = parse_qs(parsed.query)
                requested = query.get("file", [""])[0]
                if not requested:
                    files = list_result_files(resolved_results)
                    if not files:
                        self._send_json({"file": None, "count": 0, "records": []})
                        return
                    requested = files[0]["name"]

                target = _safe_resolve(resolved_results, requested)
                if target is None:
                    self._send_json(
                        {"error": "Invalid result filename."},
                        status=HTTPStatus.BAD_REQUEST,
                    )
                    return
                if not target.is_file():
                    self._send_json(
                        {"error": f"Result file not found: {requested}"},
                        status=HTTPStatus.NOT_FOUND,
                    )
                    return

                try:
                    records = load_result_records(target, resolved_tiles)
                except Exception as exc:  # noqa: BLE001
                    self._send_json(
                        {"error": str(exc)},
                        status=HTTPStatus.INTERNAL_SERVER_ERROR,
                    )
                    return

                self._send_json(
                    {
                        "file": target.name,
                        "count": len(records),
                        "records": records,
                    }
                )
                return

            if route.startswith("/tiles/"):
                filename = unquote(route[len("/tiles/") :])
                target = _safe_resolve(resolved_tiles, filename)
                if target is None:
                    self._send_json(
                        {"error": "Invalid tile path."},
                        status=HTTPStatus.BAD_REQUEST,
                    )
                    return
                if not target.is_file():
                    self._send_json(
                        {"error": f"Tile not found: {filename}"},
                        status=HTTPStatus.NOT_FOUND,
                    )
                    return

                mime, _ = mimetypes.guess_type(target.name)
                self._send_bytes(
                    target.read_bytes(),
                    content_type=mime or "image/png",
                )
                return

            self._send_json({"error": "Not found."}, status=HTTPStatus.NOT_FOUND)

    return _FastThreadingHTTPServer((host, port), SiteScoutViewerHandler)
