#!/usr/bin/env python3
"""Put the browser builder together in one folder that any static web server can serve.

Usage: python3 builder/make.py
Writes builder/build/site/ (git-ignored). Nothing is published.

The page needs Pyodide (Python compiled to WebAssembly). It is served from the same place as the page, so
visitors need no CDN. Its files are too large for the repository: this script downloads one fixed version,
compares it with a fixed checksum and keeps the archive in builder/build/ for the next run.
To update, change PYODIDE_VERSION and PYODIDE_SHA256 together; GitHub shows the checksum on the release page.
"""
import hashlib
import json
import pathlib
import shutil
import sys
import tarfile
import urllib.request
import zipfile

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
PYODIDE_VERSION = "314.0.8"
PYODIDE_SHA256 = "ff3e5f9d9bc8e98ff30b99515535fc24d375994f47a978c61975d653e162ca37"
PYODIDE_URL = ("https://github.com/pyodide/pyodide/releases/download/"
               f"{PYODIDE_VERSION}/pyodide-core-{PYODIDE_VERSION}.tar.bz2")
PYODIDE_FILES = ("pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.wasm", "python_stdlib.zip", "pyodide-lock.json")
ARCHIVE = HERE / "build" / f"pyodide-core-{PYODIDE_VERSION}.tar.bz2"
SITE = HERE / "build" / "site"
PAGE_FILES = ("index.html", "worker.mjs", "texts.json")


def say(msg):
    print(msg, file=sys.stderr)


def is_archive_good():
    return ARCHIVE.is_file() and hashlib.sha256(ARCHIVE.read_bytes()).hexdigest() == PYODIDE_SHA256


def get_archive():
    """Download the Pyodide archive, unless a good copy is already there."""
    if is_archive_good():
        say(f"1. Pyodide            {PYODIDE_VERSION} is already here and its checksum is right")
        return
    say(f"1. Pyodide            download {PYODIDE_URL} and compare its checksum")
    with urllib.request.urlopen(PYODIDE_URL, timeout=60) as response:
        data = response.read()
    found = hashlib.sha256(data).hexdigest()
    if found != PYODIDE_SHA256:
        raise SystemExit(f"Pyodide {PYODIDE_VERSION}: wrong checksum {found}, expected {PYODIDE_SHA256}. Nothing written.")
    ARCHIVE.parent.mkdir(parents=True, exist_ok=True)
    ARCHIVE.write_bytes(data)


def app_files():
    """The Python code and templates that run in the browser, as paths from the repository root."""
    files = [*(ROOT / "engine").glob("*.py"), *(ROOT / "engine" / "template").iterdir(),
             HERE / "__init__.py", HERE / "trainer.py", HERE / "texts.json"]
    return sorted(f for f in files if f.is_file())


def make_site(site):
    get_archive()
    say(f"2. site               page, engine and Pyodide into {site}")
    shutil.rmtree(site, ignore_errors=True)
    (site / "pyodide").mkdir(parents=True)
    with tarfile.open(ARCHIVE) as tar:
        for name in PYODIDE_FILES:
            (site / "pyodide" / name).write_bytes(tar.extractfile(f"pyodide/{name}").read())
    for name in PAGE_FILES:
        shutil.copyfile(HERE / name, site / name)
    with zipfile.ZipFile(site / "app.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for f in app_files():
            z.write(f, f.relative_to(ROOT).as_posix())
    # The page shows its loading progress with these sizes: a server that compresses does not send the real ones.
    sizes = {p.relative_to(site).as_posix(): p.stat().st_size for p in sorted(site.rglob("*")) if p.is_file()}
    (site / "sizes.json").write_text(json.dumps(sizes, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    make_site(SITE)
    say("3. try it             python3 -m http.server 8011 --bind 127.0.0.1 --directory builder/build/site")
    print(SITE)
