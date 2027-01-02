"""Colour scheme: WCAG contrast of the colour tokens, the Auto/Light/Dark switch, the tour pop-up arrow."""
import json
import pathlib
import re
import shutil
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from engine import chrome  # noqa: E402
from tests.test_smoke import smoke  # noqa: E402

TPL = (ROOT / "engine" / "template" / "index.html").read_text(encoding="utf-8")
needs_chrome = pytest.mark.skipif(chrome.find_chrome() is None, reason="no headless Chrome found (set EXAMKIT_CHROME)")


def tokens(block):
    return dict(re.findall(r"--([a-z-]+):(#[0-9A-Fa-f]{6})", block))


def schemes():
    light = tokens(TPL[TPL.index(":root{"):TPL.index("@media (prefers-color-scheme: dark)")])
    media = TPL[TPL.index("@media (prefers-color-scheme: dark)"):TPL.index(':root[data-theme="dark"]')]
    forced = TPL[TPL.index(':root[data-theme="dark"]'):TPL.index("html,body{")]
    return light, {**light, **tokens(media)}, {**light, **tokens(forced)}


def lum(h):
    c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def ratio(a, b):
    la, lb = lum(a), lum(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def test_dark_tokens_are_the_same_in_media_query_and_forced_dark():
    _, media, forced = schemes()
    assert media == forced


@pytest.mark.parametrize("name", ["light", "dark"])
def test_contrast_meets_wcag(name):
    light, dark, _ = schemes()
    t = light if name == "light" else dark
    # WCAG 1.4.11: borders of controls need 3:1 against what they sit on; 1.4.3: text 4.5:1
    assert ratio(t["edge"], t["ground"]) >= 3 and ratio(t["edge"], t["card"]) >= 3
    for bg in ("card", "ground", "line", "pop"):
        assert ratio(t["muted"], t[bg]) >= 4.5, bg
        assert ratio(t["ink"], t[bg]) >= 4.5, bg
    assert ratio(t["accent"], t["card"]) >= 4.5 and ratio(t["on-accent"], t["accent"]) >= 4.5


def test_controls_use_the_edge_token():
    for sel in (".chip{", ".box{", ".btn{", "textarea{", ".search{", ".mode{", ".pausesel select{", ".switch .track{"):
        rule = TPL[TPL.index(sel):TPL.index("}", TPL.index(sel))]
        assert "var(--edge)" in rule, sel


def built(tmp_path, name="demo"):
    ex = tmp_path / name
    shutil.copytree(ROOT / name, ex, ignore=shutil.ignore_patterns("build"))
    r = subprocess.run([sys.executable, str(ROOT / "engine" / "build.py"), str(ex)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return (ex / "build" / "index.html").read_text(encoding="utf-8")


def test_head_script_carries_the_storage_key(tmp_path):
    html = built(tmp_path, "example")
    head = html[:html.index("<style>")]
    assert "localStorage.getItem(\"examkit-example-v1\"+'-theme')" in head and "/*THEME_KEY*/" not in html


@needs_chrome
def test_browser_switch_stores_and_applies_the_choice(tmp_path):
    html = built(tmp_path)
    js = """
    const r = document.documentElement, k = CONFIG.storage_key + '-theme';
    const st = () => [r.dataset.theme || '', localStorage.getItem(k) || '', [...document.querySelectorAll('#theme [aria-pressed=true]')].map(b => b.dataset.themeSet).join()].join('|');
    d.dataset.start = st();
    document.querySelector('[data-theme-set=dark]').click(); d.dataset.dark = st();
    d.dataset.ground = getComputedStyle(r).getPropertyValue('--ground').trim();
    document.querySelector('[data-theme-set=light]').click(); d.dataset.light = st();
    document.querySelector('[data-theme-set=auto]').click(); d.dataset.auto = st();
    """
    got = smoke(tmp_path, html, extra_js=js)
    assert json.loads(got["errors"]) == []
    assert got["start"] == "||auto"
    assert got["dark"] == "dark|dark|dark" and got["ground"] == "#0E1218"
    assert got["light"] == "light|light|light"
    assert got["auto"] == "||auto"


@needs_chrome
def test_browser_saved_choice_applies_before_the_page_scripts_and_auto_restores_the_host_theme(tmp_path):
    html = built(tmp_path)
    key = json.loads((ROOT / "demo" / "exam.json").read_text(encoding="utf-8"))["storage_key"]
    # planted before the head script: a saved choice "dark" and a theme the host (claude.ai) set on <html>
    plant = (f'<script>localStorage.setItem("{key}-theme","dark");document.documentElement.dataset.theme="light";</script>')
    html = html.replace('<meta name="viewport"', plant + '<meta name="viewport"', 1)
    seen = '<script>window.__themeAtBody = document.documentElement.dataset.theme;</script>'
    html = html.replace('<div class="wrap">', seen + '<div class="wrap">', 1)
    js = """
    d.dataset.atbody = window.__themeAtBody;
    d.dataset.pressed = document.querySelector('#theme [aria-pressed=true]').dataset.themeSet;
    document.querySelector('[data-theme-set=auto]').click();
    d.dataset.auto = document.documentElement.dataset.theme || '';
    """
    got = smoke(tmp_path, html, extra_js=js)
    assert json.loads(got["errors"]) == []
    assert got["atbody"] == "dark" and got["pressed"] == "dark"
    assert got["auto"] == "light"     # Auto gives the host's theme back instead of dropping it


@needs_chrome
def test_browser_tour_pop_up_points_at_its_target(tmp_path):
    html = built(tmp_path)
    js = """
    const t = window.examkitTour; t.start(); t.next();
    const p = document.querySelector('.tour-pop');
    d.dataset.side = p.dataset.side || '';
    d.dataset.ax = String(parseFloat(p.style.getPropertyValue('--ax')) > 0);
    d.dataset.border = getComputedStyle(p).borderTopWidth;
    """
    # Tall enough for every card of the demo (the first one is random): in a low window the pop-up rightly has no arrow
    got = smoke(tmp_path, html, extra_js=js, window=(1000, 1000))
    assert json.loads(got["errors"]) == []
    assert got["side"] in ("below", "above") and got["ax"] == "true" and got["border"] == "2px"


@needs_chrome
def test_browser_diagrams_follow_the_theme_switch(tmp_path):
    """Regression: the notes scope once lacked the theme helper."""
    ex = tmp_path / "demo"
    shutil.copytree(ROOT / "demo", ex, ignore=shutil.ignore_patterns("build"))
    assert subprocess.run([sys.executable, str(ROOT / "engine" / "build.py"), str(ex)], capture_output=True).returncode == 0
    probe = """<script>addEventListener('load',()=>{examkitShow('notes');
    const fill=()=>{const n=document.querySelector('#notes-out pre.mermaid svg .node rect');return n?getComputedStyle(n).fill:'none';};
    const out=(v)=>{const d=document.createElement('div');d.id='probe';d.dataset.v=JSON.stringify(v);document.body.appendChild(d);};
    setTimeout(()=>{ if(!window.mermaid) return out({net:false}); const a=fill(); examkitTheme('dark');
      setTimeout(()=>{ const b=fill(); examkitTheme('auto'); setTimeout(()=>out({net:true,a,b,c:fill()}),2500); },2500); },4000);})</script>"""
    page = ex / "build" / "merm.html"   # next to mermaid.min.js
    page.write_text((ex / "build" / "index.html").read_text(encoding="utf-8") + probe, encoding="utf-8")
    dom = chrome.dump_dom(page, tmp_path / "profile", budget_ms=14000, timeout=120)
    m = re.search(r'id="probe" data-v="([^"]*)"', dom)
    assert m, "probe missing"
    import html as html_mod
    v = json.loads(html_mod.unescape(m.group(1)))
    assert v["net"], "mermaid.min.js next to the page did not load"
    assert v["a"] != "none" and v["b"] != "none"
    assert v["a"] != v["b"] and v["c"] == v["a"]


@needs_chrome
def test_browser_modes_have_their_own_controls(tmp_path):
    """Filters stay pills; listen mode, answer by voice and the thinking pause live in #listenbar with their own types."""
    html = built(tmp_path)
    js = """
    const bar = document.getElementById('listenbar'), sel = document.getElementById('hoerpause'), v = document.getElementById('hoervoice');
    d.dataset.inbar = ['hoerbtn','hoervoice','hoerpause'].map(id => bar.contains(document.getElementById(id))).join();
    d.dataset.filters = [document.getElementById('filters').contains(document.getElementById('chips'))].concat(['p1only','weakonly'].map(id => document.getElementById('qfilters').contains(document.getElementById(id)))).join();
    d.dataset.opts = [...sel.options].map(o => o.value + '=' + o.textContent).join();
    d.dataset.pause = sel.value;
    sel.value = '20'; sel.dispatchEvent(new Event('change'));
    d.dataset.saved = String(JSON.parse(localStorage.getItem(CONFIG.storage_key + '-hoer')).pause);
    d.dataset.role = v.getAttribute('role') + ':' + v.getAttribute('aria-checked');
    d.dataset.label = document.getElementById('hoerlabel').textContent;
    d.dataset.tick = getComputedStyle(document.querySelector('#chips .chip[aria-pressed=true]'), '::before').content;
    """
    got = smoke(tmp_path, html, extra_js=js)
    assert json.loads(got["errors"]) == []
    assert got["inbar"] == "true,true,true" and got["filters"] == "true,true,true"
    assert got["opts"] == "5=5 s,10=10 s,20=20 s" and got["pause"] == "10"
    assert got["saved"] == "20"
    assert got["role"] == "switch:false" and got["label"] == "Listen mode"
    assert "✓" in got["tick"]
