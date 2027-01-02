"""Overview page over several trainers (engine/site.py)."""
import json
import pathlib
import re
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from engine import chrome  # noqa: E402
from tests.test_quotes import card, make  # noqa: E402
from tests.test_smoke import smoke  # noqa: E402


def site(tmp_path, *args, cards=None, review=None):
    root = tmp_path / "trainers"
    make(root, [card()] if cards is None else cards).rename(root / "t")
    (root / "site.json").write_text(json.dumps({"title": "Trainers", "exams": ["t"]}))
    if review is not None:
        (root / "t" / "review.json").write_text(json.dumps(review))
    r = subprocess.run([sys.executable, str(ROOT / "engine" / "site.py"), str(root), *args], capture_output=True, text=True)
    return root, r


def data(root):
    html = (root / "build" / "index.html").read_text(encoding="utf-8")
    return json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>', html, re.S).group(1))


def test_overview_lists_exam_with_counts_and_sample(tmp_path):
    root, r = site(tmp_path, review={"date": "2027-01-02", "sample": 50, "supported": 49, "planted": 10, "found": 10})
    assert r.returncode == 0, r.stderr
    d = data(root)
    assert d["exams"][0]["cards"] == 1 and d["exams"][0]["covered"] == 1 and d["exams"][0]["review"]["supported"] == 49
    assert d["samples"][0]["quote"] == "A Pod is the smallest unit." and d["licenses"] == ["CC BY 4.0"]
    assert (root / "build" / "t" / "index.html").is_file()


def test_wrong_quote_stops_the_site(tmp_path):
    _, r = site(tmp_path, cards=[card(quote="A Pod is the biggest unit.")])
    assert r.returncode != 0 and "word for word" in r.stderr


def test_bad_review_is_refused(tmp_path):
    _, r = site(tmp_path, review={"date": "2027-01-02", "sample": 50, "supported": 51, "planted": 10, "found": 10})
    assert r.returncode != 0 and "review.json" in r.stderr


@pytest.mark.skipif(not chrome.find_chrome(), reason="no Chrome found")
def test_browser_sample_card_and_language(tmp_path):
    root, r = site(tmp_path)
    assert r.returncode == 0, r.stderr
    got = smoke(tmp_path, (root / "build" / "index.html").read_text(encoding="utf-8"), extra_js="""
      document.getElementById('ds').click();
      d.dataset.quote = document.querySelector('#demo blockquote').textContent;
      const b = document.getElementById('lang'); if(document.documentElement.lang !== 'de') b.click();
      d.dataset.head = document.querySelector('h1').textContent;
      d.dataset.link = document.querySelector('.go').getAttribute('href');
    """)
    assert json.loads(got["errors"]) == [] and got["quote"] == "A Pod is the smallest unit."
    assert got["head"] == "Lernen mit Beleg" and got["link"] == "t/"


@pytest.mark.skipif(not chrome.find_chrome(), reason="no Chrome found")
def test_browser_open_frame_makes_the_page_inert_and_escape_closes_it(tmp_path):
    root, r = site(tmp_path, "--embed")
    assert r.returncode == 0, r.stderr
    got = smoke(tmp_path, (root / "build" / "index.html").read_text(encoding="utf-8"), extra_js="""
      location.hash = 't'; route();
      d.dataset.open = [document.querySelector('main').inert, document.getElementById('frame').hidden].join();
      document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true})); route();
      d.dataset.closed = [document.querySelector('main').inert, document.getElementById('frame').hidden].join();
    """)
    assert json.loads(got["errors"]) == [] and got["open"] == "true,false" and got["closed"] == "false,true"


def test_source_text_that_no_card_quotes_stops_the_site(tmp_path):
    root = tmp_path / "trainers"
    ex = make(root, [card()])
    ex.rename(root / "t")
    folder = next(p for p in (root / "t" / "sources").iterdir() if p.is_dir())
    (folder / "dump.txt").write_text("text from elsewhere", encoding="utf-8")
    (root / "site.json").write_text(json.dumps({"title": "Trainers", "exams": ["t"]}))
    r = subprocess.run([sys.executable, str(ROOT / "engine" / "site.py"), str(root)], capture_output=True, text=True)
    assert r.returncode != 0 and "dump.txt" in r.stderr


def test_overview_counts_one_exam_in_the_singular_and_has_a_description(tmp_path):
    root, r = site(tmp_path)
    html = (root / "build" / "index.html").read_text(encoding="utf-8")
    assert '<meta name="description"' in html and "ten certification" not in html
    if chrome.find_chrome():
        got = smoke(tmp_path, html, extra_js="d.dataset.one = document.querySelector('#nums dt').textContent;")
        assert got["one"] in ("exam", "Prüfung")


def test_trainer_folder_that_site_json_does_not_list_stops_the_site(tmp_path):
    root = tmp_path / "trainers"
    make(root, [card()]).rename(root / "t")
    (root / "draft").mkdir()
    (root / "site.json").write_text(json.dumps({"title": "Trainers", "exams": ["t"]}))
    r = subprocess.run([sys.executable, str(ROOT / "engine" / "site.py"), str(root)], capture_output=True, text=True)
    assert r.returncode != 0 and "draft" in r.stderr


def test_build_drops_a_trainer_that_is_no_longer_listed(tmp_path):
    root, r = site(tmp_path)
    old = root / "build" / "gone"
    old.mkdir()
    subprocess.run([sys.executable, str(ROOT / "engine" / "site.py"), str(root)], check=True, capture_output=True)
    assert not old.exists()
