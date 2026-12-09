"""Stdlib web server for the motion board (no aiohttp/websocket dependency).

REST endpoints for commands, one SSE stream for telemetry at 10 Hz.
Serves the static GUI from ../gui/. The board object must expose:
  snapshot() -> dict                    (telemetry + state, JSON-safe)
  web_command(cmd, payload) -> (bool, str)
"""
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

GUI_DIR = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "gui"))
SSE_PERIOD_S = 0.1
SSE_KEEPALIVE_S = 15.0

MIME = {".html": "text/html", ".js": "application/javascript",
        ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png"}


class BoardHTTPHandler(BaseHTTPRequestHandler):
    board = None
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj, default=float).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _static(self, rel):
        path = os.path.normpath(os.path.join(GUI_DIR, rel))
        if not path.startswith(GUI_DIR) or not os.path.isfile(path):
            self._json({"error": "not found"}, 404)
            return
        with open(path, "rb") as f:
            body = f.read()
        ext = os.path.splitext(path)[1]
        self.send_response(200)
        self.send_header("Content-Type", MIME.get(ext, "application/octet-stream"))
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            self._static("index.html")
        elif self.path == "/api/state":
            self._json(self.board.snapshot())
        elif self.path == "/api/telemetry":
            self._sse()
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0) or 0)
        payload = {}
        if length:
            try:
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                self._json({"ok": False, "message": "invalid JSON body"}, 400)
                return
        route = self.path[len("/api/"):] if self.path.startswith("/api/") else ""
        ok, message = self.board.web_command(route, payload)
        self._json({"ok": ok, "message": message})

    def _sse(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()
        try:
            last_keepalive = time.monotonic()
            while True:
                data = json.dumps(self.board.snapshot(), default=float)
                self.wfile.write(f"data: {data}\n\n".encode("utf-8"))
                self.wfile.flush()
                now = time.monotonic()
                if now - last_keepalive >= SSE_KEEPALIVE_S:
                    self.wfile.write(b": keepalive\n\n")
                    self.wfile.flush()
                    last_keepalive = now
                time.sleep(SSE_PERIOD_S)
        except (BrokenPipeError, ConnectionResetError, OSError):
            return


def start_web_server(board, host, port):
    BoardHTTPHandler.board = board
    httpd = ThreadingHTTPServer((host, port), BoardHTTPHandler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True, name="web")
    thread.start()
    return httpd
