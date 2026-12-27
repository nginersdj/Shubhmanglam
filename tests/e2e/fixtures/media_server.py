"""Tiny fixture HTTP server serving crisis.ogg for fake-mode E2E media fetch."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

_OGG_BYTES = (Path(__file__).resolve().parent / "crisis.ogg").read_bytes()


class _FixtureHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "audio/ogg")
        self.send_header("Content-Length", str(len(_OGG_BYTES)))
        self.end_headers()
        self.wfile.write(_OGG_BYTES)

    def log_message(self, format: str, *args: object) -> None:
        pass


if __name__ == "__main__":
    HTTPServer(("0.0.0.0", 8089), _FixtureHandler).serve_forever()
