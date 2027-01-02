"""builder/make.py: the archive of Pyodide is checked before it is used, and the site has all its files."""
import hashlib
import io
import json
import pathlib
import sys
import tarfile
import zipfile

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from builder import make  # noqa: E402


@pytest.fixture
def archive(tmp_path, monkeypatch):
    """A small stand-in for the download, so that this test needs no network."""
    source = tmp_path / "download.tar.bz2"
    with tarfile.open(source, "w:bz2") as tar:
        for name in (*make.PYODIDE_FILES, "python.exe"):
            info = tarfile.TarInfo(f"pyodide/{name}")
            info.size = len(name)
            tar.addfile(info, io.BytesIO(name.encode()))
    monkeypatch.setattr(make, "PYODIDE_URL", source.as_uri())
    monkeypatch.setattr(make, "PYODIDE_SHA256", hashlib.sha256(source.read_bytes()).hexdigest())
    monkeypatch.setattr(make, "ARCHIVE", tmp_path / "build" / "pyodide.tar.bz2")
    return source


def test_site_has_the_page_the_engine_and_only_the_needed_pyodide_files(tmp_path, archive):
    site = tmp_path / "site"
    make.make_site(site)
    assert {p.name for p in (site / "pyodide").iterdir()} == set(make.PYODIDE_FILES)
    assert {p.name for p in site.iterdir()} == {"index.html", "worker.mjs", "texts.json", "app.zip", "sizes.json", "pyodide"}
    with zipfile.ZipFile(site / "app.zip") as z:
        names = set(z.namelist())
        assert z.read("engine/build.py") == (ROOT / "engine" / "build.py").read_bytes()
    assert {"engine/validate.py", "engine/template/index.html", "engine/template/ui.de.json", "builder/trainer.py",
            "builder/texts.json"} <= names
    sizes = json.loads((site / "sizes.json").read_text(encoding="utf-8"))
    assert all((site / path).stat().st_size == size for path, size in sizes.items())


def test_wrong_checksum_stops_and_keeps_nothing(tmp_path, archive, monkeypatch):
    monkeypatch.setattr(make, "PYODIDE_SHA256", "0" * 64)
    with pytest.raises(SystemExit, match="checksum"):
        make.make_site(tmp_path / "site")
    assert not make.ARCHIVE.exists() and not (tmp_path / "site").exists()


def test_damaged_archive_from_an_earlier_run_is_not_used(tmp_path, archive):
    make.ARCHIVE.parent.mkdir(parents=True)
    make.ARCHIVE.write_bytes(b"damaged")
    make.make_site(tmp_path / "site")
    assert hashlib.sha256(make.ARCHIVE.read_bytes()).hexdigest() == make.PYODIDE_SHA256


def test_page_and_worker_contain_no_outside_address():
    for name in ("index.html", "worker.mjs"):
        text = (ROOT / "builder" / name).read_text(encoding="utf-8")
        assert "http://" not in text and "https://" not in text and 'src="//' not in text, name
