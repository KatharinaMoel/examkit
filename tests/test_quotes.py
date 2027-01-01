"""Optional checked quotes (exam.json "quotes", card "quote"/"quote_url"): validator, build, page, browser."""
import json
import pathlib
import shutil
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from engine import chrome  # noqa: E402
from engine import validate as v  # noqa: E402
from tests.test_smoke import smoke  # noqa: E402

EX = ROOT / "example"
BUILD_PY = ROOT / "engine" / "build.py"
QUOTES = {"label": "Example Docs", "licence": "CC BY 4.0", "licence_url": "https://creativecommons.org/licenses/by/4.0/",
          "version": "abc1234", "checked": "2027-01-01"}
SOURCE = """# Branches

A **branch** is a [parallel version](https://example.org/v) of a
repository. It does not affect the `main` branch.

Guests are unable to push to a protected branch.

Use snake_case_names for files.
"""
GOOD = "A branch is a parallel version of a repository."


def check(tmp_path, quotes=QUOTES, source=SOURCE, tiers=None, **kw):
    (tmp_path / "docs").mkdir(exist_ok=True)
    (tmp_path / "docs" / "branches.md").write_text(source, encoding="utf-8")
    c = {"id": "x", "deck": "terms", "q": "q", "a": "a", "key": ["k"], "src": "source:docs/branches.md", "p": 1,
         "ctx": "c", "ctx_src": "source", "_file": "t.json", **kw}
    exam = {"decks": {"terms": "Terms"}, "languages": ["en"]}
    if quotes is not None:
        exam["quotes"] = quotes
    if tiers is not None:
        exam["source_tiers"] = tiers
    return v.validate([c], exam, {"domains": [{"id": "1", "tasks": [{"id": "1.1"}]}]}, EX / "notes", tmp_path)


# --- validator: the quote ----------------------------------------------------------------------

@pytest.mark.parametrize("quote", [
    GOOD,                                                  # markup and the line break in the source do not count
    "It does not affect the main branch.",
    "Use snake_case_names for files.",
])
def test_quote_found(tmp_path, quote):
    assert check(tmp_path, quote=quote) == []


@pytest.mark.parametrize("quote", [
    "A branch is a version of a repository.",              # an inner word is missing
    "A branch is a parallel copy of a repository.",        # another word
    "a branch is a parallel version of a repository.",     # letter case
    "A branch is a parallel version of a repository!",     # punctuation
    "able to push to a protected branch.",                 # starts inside "unable": says the opposite
    "It does not affect the main bran",                    # ends inside a word
    "affect the main branch. Guests are unable to push",   # runs over a paragraph break
    "Use snakecasenames for files.",                       # underscores inside a word count
    "A **branch** is a parallel version of a repository.", # the page would show the asterisks
])
def test_quote_that_is_not_in_the_source(tmp_path, quote):
    errs = check(tmp_path, quote=quote)
    assert len(errs) == 1 and errs[0].startswith("x (t.json): quote not found") and "docs/branches.md" in errs[0]


@pytest.mark.parametrize("source, quote", [
    # what the reader sees of typical GitHub Docs Markdown
    ("The `*` wildcard does not match `/` here.", "The * wildcard does not match / here."),
    ("See [`jobs.<id>.steps[*].with`](/en/x#y) for more inputs.", "See jobs.<id>.steps[*].with for more inputs."),
    ("Use [a [nested] link](https://example.org/a_(b)) in the text.", "Use a [nested] link in the text."),
    ("Set GITHUB\\_TOKEN to \\*any\\* value.", "Set GITHUB_TOKEN to *any* value."),
    ("Click **<svg aria-hidden=\"true\"><path d=\"M1\"/></svg> Settings** in the sidebar.", "Click Settings in the sidebar."),
    ("***Never*** share _your_ __own__ token with others.", "Never share your own token with others."),
    ("Multiply 2*3 minutes by the factor.", "Multiply 2*3 minutes by the factor."),
    ("> [!NOTE]\n> Forks keep the\n> visibility of their parent.", "Forks keep the visibility of their parent."),
    ("* Guests can read\n  every public page.\n* Members can write.", "Guests can read every public page."),
    ("Open the page ![icon](/x.png) and save the file.", "Open the page and save the file."),
    ("Open the **<svg><path/></svg>** menu, then click **Settings** there.", "Open the menu, then click Settings there."),
    ("```yaml\npaths: ['sub/**', '!docs/**'] # all\n\n# run the tests\nrun: make `all` now\n```", "paths: ['sub/**', '!docs/**'] # all"),
    ("~~~\na: 1\n\nrun: make `all` *now* please\n~~~", "run: make `all` *now* please"),
    ("Only non-admin users can push.\r\nIt costs 1.5 GB.", "Only non-admin users can push."),
])
def test_source_is_read_as_rendered(tmp_path, source, quote):
    assert check(tmp_path, source=source, quote=quote) == []


@pytest.mark.parametrize("source, quote", [
    # text hidden in a link target of the quote would be shown to the learner
    ("People with read access can open issues.", "People with [read access](can push to main. Admins) can open issues."),
    ("A branch is a version.", "[](Guests may push to main.) A branch is a version."),
    # an asterisk in code is content, not emphasis
    ("The `*` wildcard does not match `/` here.", "The ** wildcard does not match / here."),
    ("The `**` wildcard does match `/` here.", "* wildcard does match / here."),
    ("`15 * * * *` runs at every minute 15.", "15 * runs at every minute 15."),
    ("Multiply 2*3 minutes by the factor.", "Multiply 23 minutes by the factor."),
    ("The file `__init__` marks a package.", "The file init marks a package."),
    # two list items, rows or headings are not one sentence
    ("* Guests can not\n* Members can push to every branch", "Guests can not Members can push to every branch"),
    ("1. Guests can not\n2. Members can push to every branch", "Guests can not 2. Members can push"),
    ("# Guests can not\nMembers can push to every branch", "Guests can not Members can push"),
    ("Guests can not\n## Members can push to every branch", "Guests can not ## Members can push"),
    ("| Guests | no |\n| Members | yes |", "Guests | no | | Members | yes"),
    # a code block or a quoted box ends the sentence before it, also without a blank line
    ("Never run\n```\ngit push --force\n```\nYou can run this at any time.", "Never run git push --force You can run this"),
    ("Never run\n```\ngit push --force\n```\nYou can run this at any time.", "git push --force You can run this at any time."),
    ("1. Never run\n   ~~~\n   git push --force\n   ~~~\n   You can run this.", "Never run git push --force You can run this."),
    ("Guests can not\n> Members can push to every branch.", "Guests can not Members can push to every branch."),
    ("```\npaths: ['a']\n\npaths: ['sub/**', '!docs/**'] # all\n```", "paths: ['sub/', '!docs/'] # all"),
    ("Guests write `<!--` but never push. Admins write `-->` and push to main.", "Guests write `` and push to main."),
    # parts of a word or number
    ("Only non-admin users can push to main.", "admin users can push to main."),
    ("You get 1.5 GB of free storage.", "5 GB of free storage."),
    ("You can\u2019t push to this branch.", "t push to this branch."),
    ("The limit for files is 2.5 GB.", "The limit for files is 2"),
    # not visible to a reader
    ("The branch <!-- is never deleted by anyone --> stays.", "is never deleted by anyone"),
    ("Open ![the settings of the repository](/x.png) now.", "the settings of the repository"),
])
def test_what_the_source_does_not_say_is_rejected(tmp_path, source, quote):
    errs = check(tmp_path, source=source, quote=quote)
    assert len(errs) == 1 and "quote not found" in errs[0], errs


def test_deleting_any_inner_word_is_noticed(tmp_path):
    words = GOOD.split()
    for i in range(1, len(words) - 1):
        quote = " ".join(words[:i] + words[i + 1:])
        assert check(tmp_path, quote=quote), quote


def test_same_letters_in_another_unicode_form_match(tmp_path):
    assert check(tmp_path, source="Das Repository geho\u0308rt dir allein.", quote="Das Repository geh\u00f6rt dir allein.") == []


def test_quote_needs_four_words(tmp_path):
    assert check(tmp_path, quote="affect the main branch.") == []
    errs = check(tmp_path, quote="the main branch.")
    assert len(errs) == 1 and "at least 4 words" in errs[0]


@pytest.mark.parametrize("bad", ["", "  ", 3, ["A branch is a"], None])
def test_quote_must_be_text(tmp_path, bad):
    errs = check(tmp_path, quote=bad)
    assert len(errs) == 1 and "quote must be a non-empty string" in errs[0]


def test_quote_needs_a_source_file(tmp_path):
    for src in ("note:intro#What a basic is", "guide:1.1"):
        errs = check(tmp_path, src=src, quote=GOOD)
        assert len(errs) == 1 and "quote needs a source:<path> src" in errs[0], src


def test_broken_src_is_reported_once_and_the_file_is_not_read(tmp_path):
    (tmp_path.parent / "outside.md").write_text(SOURCE, encoding="utf-8")
    for src in ("source:docs/gone.md", "source:../outside.md", "source:docs"):
        errs = check(tmp_path, src=src, quote="This sentence stands in no file.")
        assert len(errs) == 1 and "quote" not in errs[0], errs
    errs = check(tmp_path, tiers={"docs": "hypothesis"}, quote=GOOD)
    assert len(errs) == 1 and "hypothesis-tier" in errs[0]


def test_source_that_is_not_text_is_an_error_not_a_crash(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "scan.pdf").write_bytes(b"%PDF\xff\xfe")
    errs = check(tmp_path, src="source:docs/scan.pdf", quote=GOOD)
    assert len(errs) == 1 and "not a UTF-8 text file" in errs[0]


@pytest.mark.parametrize("bad", ["http://example.org/a", "javascript:alert(1)", "https://", 'https://x.org/"onclick', "https://x.org/a b", "https://x.org/\ud800", 3, ""])
def test_quote_url_must_be_https(tmp_path, bad):
    errs = check(tmp_path, quote=GOOD, quote_url=bad)
    assert len(errs) == 1 and "quote_url" in errs[0]


def test_quote_url_accepted_and_needs_a_quote(tmp_path):
    assert check(tmp_path, quote=GOOD, quote_url="https://example.org/branches#what") == []
    errs = check(tmp_path, quote_url="https://example.org/branches")
    assert len(errs) == 1 and "quote_url needs quote" in errs[0]


# --- validator: exam.quotes --------------------------------------------------------------------

def test_quote_is_optional_unless_required(tmp_path):
    assert check(tmp_path) == []
    assert check(tmp_path, quotes={**QUOTES, "required": False}) == []
    must = {**QUOTES, "required": True}
    errs = check(tmp_path, quotes=must)
    assert len(errs) == 1 and "quote missing" in errs[0] and "x (t.json)" in errs[0]
    errs = check(tmp_path, quotes=must, quote=GOOD)
    assert len(errs) == 1 and "quote_url missing" in errs[0]
    assert check(tmp_path, quotes=must, quote=GOOD, quote_url="https://example.org/b") == []


def test_folder_keeps_quotes_of_another_source_out(tmp_path):
    """The page shows one label and licence for all quotes, so a quote from elsewhere would carry a false licence."""
    assert check(tmp_path, quotes={**QUOTES, "folder": "docs"}, quote=GOOD) == []
    for other in ("doc", "law"):
        errs = check(tmp_path, quotes={**QUOTES, "folder": other}, quote=GOOD)
        assert len(errs) == 1 and f"sources/{other}/" in errs[0], errs
    (tmp_path / "blog").mkdir()
    (tmp_path / "blog" / "post.md").write_text(GOOD, encoding="utf-8")
    (tmp_path / "docs" / "link.md").symlink_to(tmp_path / "blog" / "post.md")
    errs = check(tmp_path, quotes={**QUOTES, "folder": "docs"}, src="source:docs/link.md", quote=GOOD)
    assert len(errs) == 1 and "sources/docs/" in errs[0], errs


def test_quote_without_config_is_a_clear_error(tmp_path):
    errs = check(tmp_path, quotes=None, quote=GOOD)
    assert len(errs) == 1 and "needs exam.quotes" in errs[0]


def test_exam_without_quotes_is_checked_as_before(tmp_path):
    assert check(tmp_path, quotes=None) == []


@pytest.mark.parametrize("bad, msg", [
    ([], "must be an object"), ("yes", "must be an object"),
    ({**QUOTES, "requierd": True}, "unknown key(s) requierd"),
    ({**QUOTES, "required": "yes"}, "'required' must be true or false"),
    ({**QUOTES, "label": ""}, "'label'"), ({k: x for k, x in QUOTES.items() if k != "licence"}, "'licence'"),
    ({**QUOTES, "licence_url": "http://example.org"}, "'licence_url'"),
    ({**QUOTES, "version": 7}, "'version'"), ({**QUOTES, "folder": "a/b"}, "'folder'"), ({**QUOTES, "folder": ".."}, "'folder'"), ({**QUOTES, "checked": "01.01.2027"}, "'checked'"),
    ({**QUOTES, "checked": "2027-02-30"}, "'checked'"),
])
def test_bad_quotes_config(tmp_path, bad, msg):
    assert any(e.startswith("exam.quotes:") and msg in e for e in check(tmp_path, quotes=bad))


def test_broken_config_is_reported_once_and_quotes_are_still_checked(tmp_path):
    assert [e[:12] for e in check(tmp_path, quotes=[], quote=GOOD)] == ["exam.quotes:"]
    errs = check(tmp_path, quotes=[], quote="This sentence stands in no file.")
    assert len(errs) == 2 and "quote not found" in errs[1]


def test_unreadable_source_is_an_error_not_a_crash(tmp_path, monkeypatch):
    real = pathlib.Path.read_text
    def deny(self, *a, **kw):
        if self.name == "branches.md":
            raise PermissionError(13, "Permission denied")
        return real(self, *a, **kw)
    monkeypatch.setattr(pathlib.Path, "read_text", deny)
    errs = check(tmp_path, quote=GOOD)
    assert len(errs) == 1 and "cannot be read" in errs[0]


def test_label_and_licence_are_enough(tmp_path):
    assert check(tmp_path, quotes={"label": "Docs", "licence": "public domain"}, quote=GOOD) == []


# --- build -------------------------------------------------------------------------------------

EVIL = "Tags like <b>this</b> stay text."


def quote_exam(tmp_path, quotes=QUOTES):
    ex = tmp_path / "ex"
    shutil.copytree(EX, ex, ignore=shutil.ignore_patterns("build"))
    (ex / "sources" / "dummy.md").write_text(EVIL + "\n", encoding="utf-8")
    exam = json.loads((ex / "exam.json").read_text(encoding="utf-8"))
    if quotes is not None:
        exam["quotes"] = quotes
    (ex / "exam.json").write_text(json.dumps(exam), encoding="utf-8")
    cf = ex / "cards" / "basics.json"
    cards = json.loads(cf.read_text(encoding="utf-8"))
    if quotes is not None:
        cards[0].update(src="source:dummy.md", quote=EVIL, quote_url="https://example.org/a?b=1&c=2")
    cf.write_text(json.dumps(cards), encoding="utf-8")
    return ex


def build(ex, *args):
    return subprocess.run([sys.executable, str(BUILD_PY), str(ex), *args], capture_output=True, text=True)


def test_build_counts_quotes(tmp_path):
    ex = quote_exam(tmp_path)
    r = build(ex)
    assert r.returncode == 0, r.stderr
    assert "quotes: 1 card(s) with a quote found in its source, 2 without" in r.stderr
    m = json.loads((ex / "build" / "build.json").read_text(encoding="utf-8"))
    assert m["quotes"] == {"with": 1, "without": 2}


def test_build_without_quotes_says_nothing_about_them(tmp_path):
    ex = quote_exam(tmp_path, quotes=None)
    r = build(ex)
    assert r.returncode == 0 and "quotes:" not in r.stderr, r.stderr
    assert "quotes" not in json.loads((ex / "build" / "build.json").read_text(encoding="utf-8"))


def test_changed_source_stops_the_build(tmp_path):
    ex = quote_exam(tmp_path)
    (ex / "sources" / "dummy.md").write_text("Tags like <b>this</b> never stay text.\n", encoding="utf-8")
    r = build(ex)
    assert r.returncode == 1 and "ex-basic-def (basics.json): quote not found" in r.stderr
    assert not (ex / "build" / "index.html").exists()


# --- browser -----------------------------------------------------------------------------------

@pytest.mark.skipif(chrome.find_chrome() is None, reason="no headless Chrome found (set EXAMKIT_CHROME)")
@pytest.mark.parametrize("quotes", [QUOTES, {"label": "Example Docs <i>x</i>", "licence": "public domain"}], ids=["full", "minimal"])
def test_browser_shows_the_quote_on_the_back_only(tmp_path, quotes):
    ex = quote_exam(tmp_path, quotes)
    assert build(ex).returncode == 0
    html = (ex / "build" / "index.html").read_text(encoding="utf-8")
    js = """
    const Q = s => document.querySelector('#stage .quote ' + s);
    d.dataset.front = String(!!document.querySelector('#stage .quote'));
    document.getElementById('flip').click();
    d.dataset.text = Q('blockquote').textContent;
    d.dataset.lang = Q('blockquote').lang;
    d.dataset.tags = String(!!Q('blockquote b'));
    d.dataset.meta = Q('.qmeta').textContent;
    d.dataset.links = JSON.stringify([...document.querySelectorAll('#stage .quote a')].map(a => [a.href, a.target, a.rel]));
    document.querySelector('#stage [data-g="2"]').click();
    document.getElementById('flip').click();
    d.dataset.other = String(!!document.querySelector('#stage .card .solution:not(.flat) .quote'));
    """
    got = smoke(tmp_path, html, extra_js=js)
    assert json.loads(got["errors"]) == []
    assert got["front"] == "false" and got["text"] == EVIL and got["tags"] == "false"
    assert got["lang"] == "en-US" and "excerpt" in got["meta"]
    source = ["https://example.org/a?b=1&c=2", "_blank", "noopener"]
    if quotes is QUOTES:
        assert "Example Docs" in got["meta"] and "CC BY 4.0" in got["meta"] and "abc1234" in got["meta"] and "2027-01-01" in got["meta"]
        assert json.loads(got["links"]) == [source, [QUOTES["licence_url"], "_blank", "noopener"]]
    else:
        assert "Example Docs <i>x</i>" in got["meta"] and "public domain" in got["meta"] and "undefined" not in got["meta"]
        assert json.loads(got["links"]) == [source]
    assert got["other"] == "false"     # a card without a quote has no empty block


@pytest.mark.skipif(chrome.find_chrome() is None, reason="no headless Chrome found (set EXAMKIT_CHROME)")
def test_wide_formula_in_a_quote_scrolls_inside_its_block(tmp_path):
    ex = quote_exam(tmp_path)
    exam = json.loads((ex / "exam.json").read_text(encoding="utf-8"))
    (ex / "exam.json").write_text(json.dumps({**exam, "math": "mathjax"}), encoding="utf-8")
    assert build(ex).returncode == 0
    js = """
    document.getElementById('flip').click();
    const el = document.querySelector('#stage .quote blockquote'), f = document.createElement('span');
    f.style.cssText = 'display:inline-block;width:3000px;height:20px'; el.append(f);
    d.dataset.scrolls = String(el.scrollWidth >= 3000 && getComputedStyle(el).overflowX === 'auto');
    d.dataset.pagewide = String(document.documentElement.scrollWidth > document.documentElement.clientWidth);
    """
    got = smoke(tmp_path, (ex / "build" / "index.html").read_text(encoding="utf-8"), extra_js=js)
    assert got["scrolls"] == "true" and got["pagewide"] == "false"
