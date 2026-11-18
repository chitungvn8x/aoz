"""
Local Update Delivery Test Server for Layer B testing and offline validation.
Allows testing update check, streaming download, and signature verification without external servers.
"""
from __future__ import annotations

import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import parse_qs, urlparse

from .models import ReleaseManifest

logger = logging.getLogger(__name__)


class _UpdateRequestHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        # Suppress noisy HTTP request logging during tests
        pass

    @property
    def server_instance(self) -> LocalDeliveryServer:
        return self.server.delivery_server  # type: ignore

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path

        if self.server_instance.simulate_error_status is not None:
            self.send_response(self.server_instance.simulate_error_status)
            self.end_headers()
            self.wfile.write(b"Simulated server error")
            return

        if path.endswith("/check"):
            self._handle_check()
        elif "/download/" in path or path.endswith(".zip"):
            self._handle_download(path)
        else:
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b"Not Found")

    def _handle_check(self):
        manifest = self.server_instance.active_manifest
        if manifest is None:
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"manifest": None}).encode("utf-8"))
            return

        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"manifest": manifest.to_dict()}).encode("utf-8"))

    def _handle_download(self, path: str):
        package_bytes = self.server_instance.package_bytes
        if package_bytes is None:
            pkg_path = self.server_instance.package_path
            if pkg_path and pkg_path.exists():
                package_bytes = pkg_path.read_bytes()

        if package_bytes is None:
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b"Package Not Found")
            return

        if self.server_instance.simulate_partial_download:
            # Send only half the bytes to simulate network disconnect
            cut_bytes = package_bytes[: len(package_bytes) // 2]
            self.send_response(200)
            self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Length", str(len(package_bytes)))
            self.end_headers()
            self.wfile.write(cut_bytes)
            return

        self.send_response(200)
        self.send_header("Content-Type", "application/zip")
        self.send_header("Content-Length", str(len(package_bytes)))
        self.end_headers()
        self.wfile.write(package_bytes)


class LocalDeliveryServer:
    """
    Test delivery server serving signed release manifests and packages.
    """

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 0,
        manifest: Optional[ReleaseManifest] = None,
        package_bytes: Optional[bytes] = None,
        package_path: Optional[Path] = None,
    ):
        self.host = host
        self.requested_port = port
        self.active_manifest = manifest
        self.package_bytes = package_bytes
        self.package_path = package_path
        self.simulate_error_status: Optional[int] = None
        self.simulate_partial_download: bool = False

        self._server: Optional[HTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self.port: int = port

    def start(self) -> str:
        """Start the server in background thread and return base endpoint URL."""
        self._server = HTTPServer((self.host, self.requested_port), _UpdateRequestHandler)
        self._server.delivery_server = self  # type: ignore
        self.port = self._server.server_port

        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        logger.info("[LocalDeliveryServer] Started on port %d", self.port)
        return self.endpoint_url

    @property
    def endpoint_url(self) -> str:
        return f"http://{self.host}:{self.port}/api/v1/update"

    def stop(self):
        """Shutdown the HTTP server."""
        if self._server:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread:
            self._thread.join(timeout=2.0)
            self._thread = None
        logger.info("[LocalDeliveryServer] Stopped.")
