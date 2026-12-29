#!/usr/bin/env python3
"""Launch the local Site Scout Results Viewer web UI."""

from __future__ import annotations

import argparse
import sys
import webbrowser
from pathlib import Path

from site_scout.viewer import create_viewer_server


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="viewer.py",
        description="Launch the local BDS-styled Results Viewer for UK Commercial Site Scout outputs.",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Host interface to bind (default: 127.0.0.1).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8765,
        help="Port to serve the viewer on (default: 8765).",
    )
    parser.add_argument(
        "--results-dir",
        type=Path,
        default=Path("results"),
        help="Directory containing shortlist CSV/JSON files (default: ./results).",
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=Path("cache"),
        help="Directory containing cached satellite tiles (default: ./cache).",
    )
    parser.add_argument(
        "--open",
        action="store_true",
        help="Open the viewer URL automatically in the default browser.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    server = create_viewer_server(
        host=args.host,
        port=args.port,
        results_dir=args.results_dir,
        cache_dir=args.cache_dir,
    )
    actual_port = server.server_address[1]
    url = f"http://{args.host}:{actual_port}"
    print(f"Site Scout Viewer running at {url}")
    print(f"Results dir: {args.results_dir.resolve()}")
    print(f"Tiles dir:   {(args.cache_dir / 'tiles').resolve()}")
    print("Press Ctrl+C to stop.")

    if args.open:
        webbrowser.open(url)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nViewer stopped.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
