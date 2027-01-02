"""Private release preview. Serve only the assets linked by the supported releases."""
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import re
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parent / "release"
STABLE = Path("/workspace/output")
ASSETS = frozenset({
    "DigitalWin95.png", "WideWin95.png", "DigitalFoldWin95.png", "WideFoldWin95.png",
    "ScanWin95.png", "OPU-0.95.zip", "OPU-0.95.exe",
    "Digital933.png", "Wide933.png", "Ink933.png", "Tools933.png",
    "OPU-0.93.3.zip", "OPU-0.93.3.exe", "SHA256SUMS.txt", "OPU-0.93.1.zip",
    "OPU-0.93.zip","OPU-0.93.2.zip","OPU-0.93.2.exe",
    "OPU-0.92-tif.zip","OPU-0.92-tif.exe",
    "OPU-0.92.zip","OPU-0.92.exe","Digital092.png","Roll092.png","Wide092.png",
    "index.html", "mark.png", "wide.png", "OPU.png", "Wide.png", "Pages.png",
    "OPU.zip", "OPU.exe", "AttachmentDemo.exe", "AttachmentDemo.zip", "Preview.png",
    "OPU-0.91.zip", "OPU-0.91.exe", "Motion.mp4",
})
TYPES = {
    ".html": "text/html; charset=utf-8",
    ".png": "image/png",
    ".txt": "text/plain; charset=utf-8",
    ".mp4": "video/mp4",
    ".zip": "application/zip",
    ".exe": "application/octet-stream",
}


def byte_range(header, size):
    """Return one inclusive range. Unknown units or multipart requests use full response."""
    match = re.fullmatch(r"bytes=(\d{0,20})-(\d{0,20})", header.strip(), re.IGNORECASE)
    if not match or not any(match.groups()):
        return None
    start, end = match.groups()
    if not start:
        first, last = max(0, size - int(end)), size - 1
    else:
        first = int(start)
        last = min(int(end), size - 1) if end else size - 1
    if first > last:
        raise ValueError("unsatisfiable range")
    return first, last


class Handler(BaseHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()

    def do_HEAD(self):
        self.serve_asset(False)

    def do_GET(self):
        self.serve_asset(True)

    def serve_asset(self, body):
        path = urlsplit(self.path).path
        name = "index.html" if path == "/" else path[1:]
        if not path.startswith("/") or name not in ASSETS:
            self.send_error(404)
            return
        asset = ROOT / name
        if name in {"OPU-0.93.3.zip","OPU-0.93.3.exe","Digital933.png","Wide933.png","Ink933.png","Tools933.png"}:
            asset = ROOT.parent.parent / "v0933" / "release" / name
        if name in {"OPU-0.93.2.zip","OPU-0.93.2.exe","Digital092.png","Roll092.png","Wide092.png"}:
            asset = ROOT.parent.parent / "v0932" / "release" / name
        if name == "OPU-0.93.1.zip":
            asset = ROOT.parent.parent / "v0931" / "release" / name
        if name == "OPU-0.93.zip":
            asset = ROOT.parent.parent / "v093" / "release" / name
        if name in {"OPU-0.92-tif.exe","OPU-0.92-tif.zip"}:
            asset = ROOT.parent.parent / "v092tif" / "release" / name
        if name in {"OPU-0.92.exe","OPU-0.92.zip"}:
            asset = ROOT.parent.parent / "v092" / "release" / name
        if name in {"Motion.mp4","OPU.png","OPU-0.91.zip","OPU-0.91.exe"}:
            asset = ROOT.parent.parent / "v091" / "release" / name
        if name in {"OPU.zip", "OPU.exe", "Wide.png", "Pages.png", "AttachmentDemo.exe", "AttachmentDemo.zip", "Preview.png"}:
            asset = STABLE / name
        try:
            stream = asset.open("rb")
        except OSError:
            self.send_error(404)
            return
        with closing(stream):
            size = os.fstat(stream.fileno()).st_size
            try:
                requested = byte_range(self.headers.get("Range", ""), size)
            except ValueError:
                self.send_response(416)
                self.send_header("Content-Range", "bytes */%d" % size)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            first, last = requested if requested else (0, size - 1)
            remaining = last - first + 1
            self.send_response(206 if requested else 200)
            self.send_header("Content-Type", TYPES[asset.suffix])
            self.send_header("Content-Length", str(remaining))
            self.send_header("Accept-Ranges", "bytes")
            if requested:
                self.send_header("Content-Range", f"bytes {first}-{last}/{size}")
            if asset.suffix in (".zip", ".exe"):
                self.send_header("Content-Disposition", f'attachment; filename="{name}"')
            self.end_headers()
            if not body:
                return
            stream.seek(first)
            try:
                while remaining:
                    data = stream.read(min(remaining, 256 * 1024))
                    if not data:
                        break
                    self.wfile.write(data)
                    remaining -= len(data)
            except (BrokenPipeError, ConnectionResetError):
                # A seek or a paused download can abandon the current request.
                pass


if __name__ == "__main__":
    with ThreadingHTTPServer(("0.0.0.0", 3000), Handler) as server:
        server.serve_forever()
