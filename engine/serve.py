#!/usr/bin/env python3
"""Show a built exam on a phone in the same Wi-Fi, for example to try listen mode with the screen locked.

Usage: python3 engine/serve.py <exam_dir> [--port 8000]

`python3 -m http.server` is not enough: Safari on the iPhone asks for parts of an audio file (HTTP "Range"),
and that server cannot answer this. Everybody in the same network can open the page while this runs, so do not
use it in a public Wi-Fi. With a VPN the address may be the one of the VPN: then the phone cannot open it.
"""
import argparse
import functools
import http.server
import os
import pathlib
import re
import socket
import sys


class Handler(http.server.SimpleHTTPRequestHandler):
    """Files of one folder, with support for one byte range per request."""
    # Some Python versions do not know this type without a list of the system
    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map, ".m4a": "audio/mp4"}
    left = None   # bytes of the range that are still to send

    def send_head(self):
        self.left = None
        wanted = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
        path = pathlib.Path(self.translate_path(self.path))
        if not wanted or wanted.group(0) == "bytes=-" or not path.is_file():
            return super().send_head()
        size, (first, last) = path.stat().st_size, wanted.groups()
        start = int(first) if first else max(0, size - int(last))
        end = min(int(last), size - 1) if first and last else size - 1
        if start > end:
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{size}")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return None
        f = path.open("rb")
        f.seek(start)
        self.left = end - start + 1
        self.send_response(206)
        self.send_header("Content-Type", self.guess_type(str(path)))
        self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Content-Length", str(self.left))
        self.end_headers()
        return f

    def copyfile(self, source, outputfile):
        if self.left is None:
            super().copyfile(source, outputfile)
        else:
            outputfile.write(source.read(self.left))

    def end_headers(self):
        self.send_header("Accept-Ranges", "bytes")
        super().end_headers()


def own_address():
    """Address of this computer in the local network; connecting a UDP socket sends nothing."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("exam_dir", type=pathlib.Path)
    ap.add_argument("--port", type=int, default=8000)
    a = ap.parse_args()
    folder = a.exam_dir.resolve() / "build"
    if not (folder / "index.html").is_file():
        sys.exit(f"{folder}/index.html not found: run engine/build.py first")
    address = own_address()
    with http.server.ThreadingHTTPServer((address, a.port), functools.partial(Handler, directory=os.fspath(folder))) as server:
        print(f"Open http://{address}:{server.server_port}/ on the phone. Everybody in this network can open it,"
              " so do not use it in a public Wi-Fi. Ctrl+C stops.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
