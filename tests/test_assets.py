"""Pages load nothing from other servers: fonts and Mermaid come with them; link to the privacy page."""
import json
import os
import re
import subprocess
import sys

import pytest

from engine import privacy

from .test_print import copy_example, run_print
from .test_smoke import ROOT, chrome, smoke
from .test_site import site

LOADS = privacy.LOADS_RE


def build(ex):
    return subprocess.run([sys.executable, str(ROOT / "engine" / "build.py"), str(ex)], capture_output=True, text=True)


def test_page_loads_no_font_or_script_from_another_server(tmp_path):
    ex = copy_example(tmp_path)
    assert build(ex).returncode == 0
    html = (ex / "build" / "index.html").read_text(encoding="utf-8")
    assert LOADS.findall(html) == [] and html.count("@font-face") == 5


def test_overview_loads_nothing_from_another_server(tmp_path):
    root, r = site(tmp_path)
    assert r.returncode == 0, r.stderr
    html = (root / "build" / "index.html").read_text(encoding="utf-8")
    assert LOADS.findall(html) == [] and html.count("@font-face") == 3


def test_mermaid_lies_next_to_a_page_with_diagrams_only(tmp_path):
    ex = copy_example(tmp_path)
    assert build(ex).returncode == 0 and (ex / "build" / "mermaid.min.js").is_file()
    for note in (ex / "notes").glob("*.md"):
        note.write_text(re.sub(r"```mermaid.*?```", "", note.read_text(encoding="utf-8"), flags=re.S), encoding="utf-8")
    assert build(ex).returncode == 0 and not (ex / "build" / "mermaid.min.js").exists()


def test_print_pages_use_the_mermaid_file_beside_them(tmp_path):
    ex = copy_example(tmp_path)
    assert run_print(ex, "--html-only").returncode == 0
    out = ex / "build" / "print"
    html = (out / "01-intro.html").read_text(encoding="utf-8")
    assert '<script src="mermaid.min.js">' in html and LOADS.findall(html) == [] and (out / "mermaid.min.js").is_file()


def with_privacy(tmp_path, url):
    ex = copy_example(tmp_path)
    exam = json.loads((ex / "exam.json").read_text(encoding="utf-8"))
    (ex / "exam.json").write_text(json.dumps({**exam, "privacy_url": url}), encoding="utf-8")
    return ex, build(ex)


def test_privacy_url_must_be_https(tmp_path):
    _, r = with_privacy(tmp_path, "javascript:alert(1)")
    assert r.returncode != 0 and "exam.privacy_url" in r.stderr


@pytest.mark.skipif(not chrome.find_chrome(), reason="no Chrome found")
def test_browser_privacy_link_only_with_an_address(tmp_path):
    js = "const a = document.getElementById('privacy'); d.dataset.p = [a.hidden, a.getAttribute('href')].join();"
    (tmp_path / "a").mkdir(), (tmp_path / "b").mkdir()
    ex, r = with_privacy(tmp_path / "a", "https://example.org/privacy")
    assert r.returncode == 0, r.stderr
    page = lambda e: (e / "build" / "index.html").read_text(encoding="utf-8")
    assert smoke(tmp_path, page(ex), extra_js=js)["p"] == "false,https://example.org/privacy"
    plain = copy_example(tmp_path / "b")
    assert build(plain).returncode == 0 and smoke(tmp_path, page(plain), extra_js=js)["p"] == "true,"


def asked_scripts(tmp_path, claude, event):
    """Addresses the notes tab asks for when every script request ends with this event and brings no Mermaid."""
    ex = copy_example(tmp_path)
    assert build(ex).returncode == 0
    js = f"""const srcs = []; {'window.claude = {};' if claude else ''}
    document.head.appendChild = s => {{ srcs.push(s.getAttribute('src')); s.{event}(); }};
    examkitShow('notes'); d.dataset.srcs = srcs.join(' ');"""
    return smoke(tmp_path, (ex / "build" / "index.html").read_text(encoding="utf-8"), extra_js=js)["srcs"].split()


@pytest.mark.skipif(not chrome.find_chrome(), reason="no Chrome found")
@pytest.mark.parametrize("event", ["onerror", "onload"])
def test_browser_only_claude_ai_may_ask_the_cdn(tmp_path, event):
    for n in "ab":
        (tmp_path / n).mkdir()
    assert asked_scripts(tmp_path / "a", False, event) == ["mermaid.min.js"]
    assert asked_scripts(tmp_path / "b", True, event) == ["mermaid.min.js", "https://cdn.jsdelivr.net/npm/mermaid@11.17.2/dist/mermaid.min.js"]


def test_licences_lie_next_to_page_and_overview(tmp_path):
    root, r = site(tmp_path)
    assert r.returncode == 0, r.stderr
    for folder in (root / "build", root / "build" / "t"):
        text = (folder / "licences.txt").read_text(encoding="utf-8")
        assert text.count("SIL OPEN FONT LICENSE") >= 2 and "Permission is hereby granted" in text and "Knut Sveidqvist" in text
        assert "licences.txt" in (folder / "index.html").read_text(encoding="utf-8")


def rebuild_site(root, **exam):
    f = root / "t" / "exam.json"
    f.write_text(json.dumps({**json.loads(f.read_text(encoding="utf-8")), **exam}), encoding="utf-8")
    return subprocess.run([sys.executable, str(ROOT / "engine" / "site.py"), str(root)], capture_output=True, text=True)


def test_trainer_with_a_diagram_keeps_the_mermaid_file(tmp_path):
    root, _ = site(tmp_path)
    assert not (root / "build" / "t" / "mermaid.min.js").exists()
    (root / "t" / "notes").mkdir(exist_ok=True)
    (root / "t" / "notes" / "d.md").write_text("# D\n\n```mermaid\nflowchart LR\n  A --> B\n```\n", encoding="utf-8")
    r = rebuild_site(root, notes_dir="notes")
    assert r.returncode == 0, r.stderr
    assert (root / "build" / "t" / "mermaid.min.js").is_file()


def test_public_trainer_with_formulas_is_refused(tmp_path):
    root, _ = site(tmp_path)
    r = rebuild_site(root, math="mathjax")
    assert r.returncode != 0 and "MathJax" in r.stderr


VALUES = {"PRIVACY_NAME": "A <b>", "PRIVACY_ADDRESS": "Street 1\nTown", "PRIVACY_EMAIL": "a@example.org", "PRIVACY_AUTHORITY": "Office"}


def publish(folder, *args, **env):
    return subprocess.run([sys.executable, str(ROOT / "engine" / "privacy.py"), str(folder), *args], capture_output=True, text=True,
                          env={k: v for k, v in os.environ.items() if not k.startswith("PRIVACY_")} | env)


def test_privacy_page_is_filled_from_the_environment(tmp_path):
    assert publish(tmp_path, "--strict", **VALUES).returncode == 0
    html = (tmp_path / "datenschutz.html").read_text(encoding="utf-8")
    assert "[[" not in html and "A &lt;b&gt;<br>Street 1<br>Town<br>" in html


def test_unknown_gap_counts_as_missing():
    assert privacy.fill("[[Datum]] [[NAME]]", {"PRIVACY_NAME": "A"}) == ("[[Datum]] A", ["PRIVACY_Datum"])


def test_missing_detail_stops_only_the_deployment(tmp_path):
    some = {**VALUES, "PRIVACY_EMAIL": " "}
    r = publish(tmp_path, "--strict", **some)
    assert r.returncode == 1 and "PRIVACY_EMAIL" in r.stderr and "PRIVACY_NAME" not in r.stderr
    assert publish(tmp_path, **some).returncode == 0
    yml = (ROOT / ".github" / "workflows" / "demo.yml").read_text(encoding="utf-8")
    assert '"$GITHUB_REF" = refs/heads/main ]; then python3 engine/privacy.py demo/build --strict' in yml
    assert all(f"{k}: ${{{{ github.ref == 'refs/heads/main' && secrets.{k} || '' }}}}" in yml for k in VALUES)


@pytest.mark.parametrize("html, ok", [
    (r'<script>{"html": "<img alt=\"x\" src=\"https://example.org/a.png\">"}</script>', False),
    ('<style>@font-face{src:url(//example.org/a.woff2)}</style>', False),
    ('<svg><image href="https://example.org/a.png"/></svg>', False),
    ('<img srcset="a.png 1x, https://example.org/b.png 2x">', False),
    ("<script>s.src = 'https://cdnjs.cloudflare.com/ajax/libs/mathjax/3.2.2/es5/tex-svg.js';</script>", False),
    ('<a href="https://example.org">x</a><script src="mermaid.min.js"></script>', True)])
def test_public_page_that_loads_from_elsewhere_is_refused(tmp_path, html, ok):
    (tmp_path / "t").mkdir()
    (tmp_path / "t" / "index.html").write_text(privacy.CHARSET + html, encoding="utf-8")
    r = publish(tmp_path, "--strict", **VALUES)
    assert (r.returncode == 0) is ok, r.stderr


@pytest.mark.skipif(not chrome.find_chrome(), reason="no Chrome found")
def test_browser_blocks_outside_loads_on_a_published_page(tmp_path):
    (tmp_path / "s").mkdir()
    page = tmp_path / "s" / "index.html"
    page.write_text(privacy.CHARSET + """<p id="o"></p><script>
        document.addEventListener('securitypolicyviolation', e => document.getElementById('o').textContent += e.blockedURI + ' ');
        const i = new Image(); i.src = 'https://' + 'example.org/a.png'; document.body.append(i);</script>""", encoding="utf-8")
    assert publish(tmp_path / "s").returncode == 0 and publish(tmp_path / "s").returncode == 0
    assert page.read_text(encoding="utf-8").count("Content-Security-Policy") == 1
    assert 'id="o">https://example.org/a.png' in chrome.dump_dom(page, tmp_path / "profile")


def test_every_public_page_links_to_the_privacy_page():
    for f in (ROOT / "demo" / "exam.json", ROOT / "trainers" / "site.json", *(ROOT / "trainers").glob("*/exam.json")):
        assert json.loads(f.read_text(encoding="utf-8")).get("privacy_url", "").endswith("/datenschutz.html"), f
