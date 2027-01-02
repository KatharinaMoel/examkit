"""Verbatim quotes (exam.json "quotes", card "quote", sources.json): check, build, page."""
import json
import pathlib
import subprocess
import sys
import urllib.parse

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from engine import chrome  # noqa: E402
from engine import quotes as q  # noqa: E402
from tests.test_smoke import smoke  # noqa: E402

TEXT = ("# Pods\nA Pod is the smallest unit. It restarts only if the policy allows it.\n- Running the unit tests\n"
        "1. Building the image\n(a) The speed may not exceed 87 knots.\n| Fork | A new repository. | its owner |\n")
SRC = {"title": "Pods", "url": "https://example.org/pods", "license": "CC BY 4.0", "attribution": "The Authors",
       "license_url": "https://creativecommons.org/licenses/by/4.0/", "revision": "x@1"}


@pytest.mark.parametrize("quote", [
    "A Pod is the smallest unit.", "A  Pod is\nthe smallest unit.", "It restarts only if the policy allows it.",
    "Running the unit tests […] Building the image", "The speed may not exceed 87 knots.", "A new repository.",
    "| Fork | A new repository. |"])
def test_verbatim_passages_pass(quote):
    assert q.check_quote(quote, TEXT) is None


@pytest.mark.parametrize("quote,why", [
    ("A Pod is the smallest thing.", "word for word"),
    ("A pod is the smallest unit.", "word for word"),
    ("It restarts only if the policy", "middle of a sentence"),
    ("may not exceed 87 knots.", "middle of a sentence"),
    ("Building the image […] Running the unit tests", "after the passage before it"),
    ("A Pod is", "shorter than"), ("", "missing"), (None, "missing"), ("x" * 701, "at most"),
    ("Some \u27e6?\u27e7 text here.", "could not resolve")])
def test_wrong_quotes_are_named(quote, why):
    assert why in q.check_quote(quote, TEXT)


def card(**kw):
    return {"id": "pod", "deck": "core", "q": "What is a Pod?", "a": "The smallest unit.", "key": ["smallest unit"],
            "quote": "A Pod is the smallest unit.", "src": "source:k/pods.txt", "p": 1, "covers": ["1.1"], **kw}


def make(tmp_path, cards, manifest=None, **exam):
    ex = tmp_path / "ex"
    (ex / "cards").mkdir(parents=True)
    (ex / "sources" / "k").mkdir(parents=True)
    (ex / "sources" / "k" / "pods.txt").write_text(TEXT, encoding="utf-8")
    cfg = {"id": "t", "title": "Test", "languages": ["en"], "ui_language": "en", "decks": {"core": "Core"}, "notes_dir": "notes",
           "storage_key": "t-v1", "grading_prompt": "x", "quotes": "required", "notice": "Unofficial, not affiliated with Anyone.", **exam}
    (ex / "exam.json").write_text(json.dumps({k: v for k, v in cfg.items() if v is not None}), encoding="utf-8")
    (ex / "coverage.json").write_text(json.dumps({"domains": [{"id": "1", "title": "D", "tasks": [{"id": "1.1", "title": "T"}]}]}))
    (ex / "cards" / "c.json").write_text(json.dumps(cards), encoding="utf-8")
    (ex / "sources.json").write_text(json.dumps({"k/pods.txt": SRC} if manifest is None else manifest), encoding="utf-8")
    return ex


def build(ex, *args):
    return subprocess.run([sys.executable, str(ROOT / "engine" / "build.py"), str(ex), *args], capture_output=True, text=True)


def test_build_embeds_quote_and_source_and_counts_licences(tmp_path):
    ex = make(tmp_path, [card()])
    r = build(ex)
    assert r.returncode == 0, r.stderr
    m = json.loads((ex / "build" / "build.json").read_text())
    assert m["quotes"] == 1 and m["by_license"] == {"CC BY 4.0": 1} and m["coverage"]["tasks"]["green"] == 1
    page = (ex / "build" / "index.html").read_text(encoding="utf-8")
    assert "examkitQuotes.html(c, " in page and "https://example.org/pods" in page


@pytest.mark.parametrize("cards,kw,why", [
    ([card(quote="A Pod is the biggest unit.")], {}, "word for word"),
    ([card(src="guide:1.1")], {}, "src must be source:"),
    ([card(covers=[])], {}, "covers missing"),
    ([card(ctx="c", ctx_src="model")], {}, "'model' is not allowed"),
    ([card(), card(id="pod2", q="What is a pod")], {}, "same question as pod"),
    ([card(id=f"p{i}", q=f"Question {i}") for i in range(4)], {}, "backs 4 cards"),
    ([card()], {"notice": None}, "exam.notice"),
    ([card()], {"quotes": "maybe"}, "exam.quotes"),
    ([card()], {"manifest": {}}, "not described in sources.json"),
    ([card()], {"manifest": {"k/pods.txt": {**SRC, "license": "all rights reserved"}}}, "not on the list of checked licences"),
    ([card()], {"manifest": {"k/pods.txt": {**SRC, "url": "javascript:x"}}}, "must start with https://")])
def test_build_refuses(tmp_path, cards, kw, why):
    r = build(make(tmp_path, cards, **kw), "--check")
    assert r.returncode == 1 and why in r.stderr, r.stderr


def test_page_without_quotes_has_no_quote_code(tmp_path):
    import shutil
    ex = tmp_path / "ex"
    shutil.copytree(ROOT / "example", ex, ignore=shutil.ignore_patterns("build"))
    assert build(ex).returncode == 0
    page = (ex / "build" / "index.html").read_text(encoding="utf-8")
    assert "examkitQuotes" not in page and "quote_label" not in page


@pytest.mark.skipif(not chrome.find_chrome(), reason="no Chrome found")
def test_browser_shows_quote_link_licence_and_hides_empty_tabs(tmp_path):
    ex = make(tmp_path, [card()])
    assert build(ex).returncode == 0
    got = smoke(tmp_path, (ex / "build" / "index.html").read_text(encoding="utf-8"), extra_js="""
      document.getElementById('flip').click();
      const f = document.querySelector('#stage .quote'), a = f.querySelectorAll('a');
      d.dataset.quote = f.querySelector('blockquote').textContent;
      d.dataset.link = a[0].href; d.dataset.licence = a[1].textContent;
      d.dataset.notice = document.querySelector('.notice').textContent;
      d.dataset.tabs = [...document.querySelectorAll('.tab')].filter(t => t.offsetParent).length;
    """)
    assert json.loads(got["errors"]) == []
    assert got["quote"] == "A Pod is the smallest unit." and got["link"] == "https://example.org/pods#:~:text=A%20Pod%20is%20the%20smallest%20unit."
    assert got["licence"] == "CC BY 4.0" and got["tabs"] == "2" and "not affiliated" in got["notice"]


@pytest.mark.parametrize("source, quote, ok", [
    ("It is false that: Operators may fly above 400 feet.", "Operators may fly above 400 feet.", False),
    ("The pilot may fly over people; except that this is prohibited without a waiver.", "The pilot may fly over people;", False),
    ("You may fly at night according to Sec. 107.29 only with lights.", "You may fly at night according to Sec.", False),
    ("Do not assume, e.g. Pods may run as root in this cluster.", "Pods may run as root in this cluster.", False),
    ("Der Vertrag gilt bis zum 31. Dezember nicht.", "Der Vertrag gilt bis zum 31.", False),
    ("- Shared storage: Containers in a Pod can share files. It can be hard.", "Containers in a Pod can share files.", True),
    ("The server exposes the API. kube-apiserver is designed to scale.", "kube-apiserver is designed to scale.", True),
    ("Er gilt bis 1990. Danach gilt der neue Vertrag.", "Danach gilt der neue Vertrag.", True),
])
def test_passage_must_start_and_end_at_a_border(source, quote, ok):
    assert (q.check_quote(quote, source) is None) is ok


def test_review_notes_point_at_risky_gaps(tmp_path):
    (tmp_path / "sources" / "k").mkdir(parents=True)
    (tmp_path / "sources" / "k" / "a.txt").write_text(
        "# A\nFirst rule is this one. Dies gilt nicht im Notfall. Second rule is that one.\n## B\nThird rule is another one.\n", encoding="utf-8")
    c = lambda t: {"id": "x", "src": "source:k/a.txt", "quote": t}
    assert q.review_notes([c("First rule is this one. […] Second rule is that one.")], tmp_path) == [("x", "[…] skips: Dies gilt nicht im Notfall")]
    assert q.review_notes([c("Second rule is that one. […] Third rule is another one.")], tmp_path) == [("x", "[…] crosses a heading")]
    assert q.review_notes([c("First rule is this one.")], tmp_path) == [("x", "goes on with: Dies gilt nicht im Notfall")]


# --- exact words, letters and lines ---

@pytest.mark.parametrize("source, quote", [
    ("Guests are unable to push to a protected branch.", "able to push to a protected branch."),
    ("It does not affect the main branch.", "It does not affect the main bran"),
    ("Only non-admin users can push to main.", "admin users can push to main."),
    ("You get 1.5 GB of free storage.", "5 GB of free storage."),
    ("The limit for files is 2.5 GB.", "The limit for files is 2"),
    ("You can\u2019t push to this branch.", "t push to this branch."),
    ("A branch is a parallel version.", "a branch is a parallel version."),
    ("A branch is a parallel version.", "A branch is a parallel version!"),
    ("Use snake_case_names for all files.", "Use snakecasenames for all files."),
])
def test_part_of_a_word_or_other_letters_are_refused(source, quote):
    assert q.check_quote(quote, source)


def test_deleting_any_inner_word_is_noticed():
    words = "A branch is a parallel version of a repository.".split()
    for i in range(1, len(words) - 1):
        assert q.check_quote(" ".join(words[:i] + words[i + 1:]), " ".join(words)), i


def test_same_letters_in_another_unicode_form_match():
    assert q.check_quote("Das Repository geh\u00f6rt dir allein.", "Das Repository geho\u0308rt dir allein.") is None


def test_short_quote_only_as_a_whole_line():
    assert q.check_quote("Bundesrecht bricht Landesrecht.", "# Art 31\nBundesrecht bricht Landesrecht.") is None
    assert "at least 4 words" in q.check_quote("Bundesrecht bricht Landesrecht.", "So ist es. Bundesrecht bricht Landesrecht. Immer.")


def test_lines_of_the_source_stay_apart():
    text = "Guests can not\n- Members can push to every branch\n- Admins can do more"
    assert q.shown("Guests can not - Members can push to every branch", text) == "Guests can not\n- Members can push to every branch"
    assert q.shown("Guests can not […] Admins can do more", text) == "Guests can not […] Admins can do more"


@pytest.mark.parametrize("bad", ["http://example.org/a", "https://", 'https://x.org/"onclick', "https://x.org/a b", "https://x.org/<b>", 3, ""])
def test_links_of_a_source_must_be_clean_https(tmp_path, bad):
    ex = make(tmp_path, [card()], {"k/pods.txt": {**SRC, "url": bad}})
    assert any("sources.json k/pods.txt: url" in e for e in q.load_manifest(ex)[1])


def test_source_that_is_not_text_is_an_error_not_a_crash(tmp_path):
    ex = make(tmp_path, [card()])
    (ex / "sources" / "k" / "pods.txt").write_bytes(b"%PDF\xff\xfe")
    r = build(ex, "--check")
    assert r.returncode == 1 and "cannot be read as UTF-8" in r.stderr and "Traceback" not in r.stderr


def test_a_file_outside_sources_is_never_read(tmp_path):
    ex = make(tmp_path, [card(src="source:../secret.txt", quote="This sentence stands in no file.")])
    (ex / "secret.txt").write_text("other text", encoding="utf-8")
    r = build(ex, "--check")
    assert r.returncode == 1 and "escape" in r.stderr and "word for word" not in r.stderr.split("escape", 1)[1]


def test_quote_without_config_and_old_config_are_clear_errors(tmp_path):
    r = build(make(tmp_path / "a", [card(ctx="c", ctx_src="source")], quotes=None), "--check")
    assert r.returncode == 1 and "quote needs exam.quotes" in r.stderr
    r = build(make(tmp_path / "b", [card(quote_url="https://example.org")], quotes={"label": "Docs", "licence": "CC BY 4.0"}), "--check")
    assert r.returncode == 1 and "describe each quoted file in sources.json" in r.stderr


@pytest.mark.skipif(not chrome.find_chrome(), reason="no Chrome found")
def test_browser_breaks_lines_sets_language_and_scrolls_wide_formulas(tmp_path):
    ex = make(tmp_path, [card(quote="- Running the unit tests 1. Building the image", a="Both.")], math="mathjax")
    assert build(ex).returncode == 0
    got = smoke(tmp_path, (ex / "build" / "index.html").read_text(encoding="utf-8"), extra_js="""
      document.getElementById('flip').click();
      const b = document.querySelector('#stage .quote blockquote');
      d.dataset.text = JSON.stringify(b.textContent); d.dataset.lang = b.lang; d.dataset.ws = getComputedStyle(b).whiteSpace;
      d.dataset.link = document.querySelector('#stage .quote a').href;
      const f = document.createElement('span'); f.style.cssText = 'display:inline-block;width:3000px;height:20px'; b.append(f);
      d.dataset.scrolls = String(b.scrollWidth >= 3000 && getComputedStyle(b).overflowX === 'auto');
      d.dataset.pagewide = String(document.documentElement.scrollWidth > document.documentElement.clientWidth);
    """)
    assert json.loads(got["text"]) == "Running the unit tests\n1. Building the image" and got["lang"] == "en-US" and got["ws"].startswith("pre-line")
    assert got["scrolls"] == "true" and got["pagewide"] == "false"
    assert "Running%20the%20unit%20tests" in got["link"]


REPORT = "https://github.com/owner/repo/issues/new"


def test_report_url_must_be_an_https_address(tmp_path):
    for bad in ("http://example.org/new", "javascript:alert(1)", 'https://example.org/"x', 5):
        r = build(make(tmp_path / str(abs(hash(str(bad)))), [card()], report_url=bad))
        assert r.returncode != 0 and "exam.report_url" in r.stderr, bad


@pytest.mark.skipif(not chrome.find_chrome(), reason="no Chrome found")
def test_browser_report_link_names_the_card_on_both_sides(tmp_path):
    ex = make(tmp_path, [card(q='What is a "Pod" & why?')], report_url=REPORT)
    r = build(ex)
    assert r.returncode == 0, r.stderr
    got = smoke(tmp_path, (ex / "build" / "index.html").read_text(encoding="utf-8"), extra_js="""
      const link = () => document.querySelector('#stage a.reportlink');
      d.dataset.front = link().href; d.dataset.box = String(document.querySelector('#rep'));
      document.getElementById('flip').click();
      d.dataset.back = link().href; d.dataset.rel = link().rel;
    """)
    assert json.loads(got["errors"]) == [] and got["front"] == got["back"] and got["box"] == "null"
    url = urllib.parse.urlsplit(got["front"])
    sent = urllib.parse.parse_qs(url.query)
    assert got["front"].startswith(REPORT + "?") and "noopener" in got["rel"]
    assert "pod" in sent["title"][0] and 'What is a "Pod" & why?' in sent["body"][0]


@pytest.mark.skipif(not chrome.find_chrome(), reason="no Chrome found")
def test_browser_without_report_url_the_note_for_claude_stays(tmp_path):
    ex = make(tmp_path, [card()])
    assert build(ex).returncode == 0
    got = smoke(tmp_path, (ex / "build" / "index.html").read_text(encoding="utf-8"),
                extra_js="d.dataset.n = [!!document.querySelector('#rep'), !!document.querySelector('a.reportlink')].join();")
    assert json.loads(got["errors"]) == [] and got["n"] == "true,false"
