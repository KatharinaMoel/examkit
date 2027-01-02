#!/usr/bin/env python3
"""Show a built exam on a phone in the same Wi-Fi, for example to try listen mode with the screen locked.

Usage: python3 engine/serve.py <exam_dir> [--port 8000]

`python3 -m http.server` is not enough: Safari on the iPhone asks for parts of an audio file (HTTP "Range"),
and that server cannot answer this. While this runs, others in the same network can open all files in build/, also
the print PDFs, so do not use it in a public Wi-Fi. If the phone cannot open the address, a VPN on this computer can
be the reason: switch it off and start again.
"""
import argparse
import functools
import http.server
import os
import pathlib
import re
import socket
import sys


NO_NETWORK = "127.0.0.1"   # this address works only on the computer itself


class Handler(http.server.SimpleHTTPRequestHandler):
    """Files of one folder, with support for one byte range per request."""
    # Set here because Python does not know the type of .m4a on every computer
    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map, ".m4a": "audio/mp4"}
    left = None   # how many bytes of the file to send; None = the whole file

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
    """Address of this computer in the local network, or NO_NETWORK if there is no route."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))   # an address for documentation; connecting a UDP socket sends nothing
            return s.getsockname()[0]
        except OSError:
            return NO_NETWORK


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
        url = f"http://{address}:{server.server_port}/"
        if address == NO_NETWORK:
            print(f"No network found, so no phone can reach this page. {url} works only on this computer. Ctrl+C stops.", flush=True)
        else:
            print(f"Open {url} on the phone. Ctrl+C stops.\n"
                  "Others in this network can open all files in build/, also the print PDFs: do not use it in a public Wi-Fi.\n"
                  "If the phone cannot open the address, a VPN on this computer can be the reason: switch it off and start again.",
                  flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
