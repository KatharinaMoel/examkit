"""Cards-tab header: filter summary with a filter sheet, a More sheet, boxes that fold after the first grade,
a listen bar that grows only while listen mode runs, icon-only colour scheme buttons."""
import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from engine import chrome  # noqa: E402
from tests.test_smoke import smoke  # noqa: E402
from tests.test_theme import built  # noqa: E402
from tests.test_origin import origin_exam, build  # noqa: E402

needs_chrome = pytest.mark.skipif(chrome.find_chrome() is None, reason="no headless Chrome found (set EXAMKIT_CHROME)")
shown = "el => !!el && el.getClientRects().length > 0"


@needs_chrome
def test_browser_filter_summary_and_clear(tmp_path):
    html = built(tmp_path)
    js = """
    const sum = () => document.getElementById('filtersum').textContent, clr = document.getElementById('filterclear');
    const btn = document.getElementById('filterbtn');
    d.dataset.start = sum() + '|' + clr.hidden + '|' + btn.getAttribute('aria-label');
    document.querySelector('#chips [data-deck=security]').click();
    document.getElementById('p1only').click();
    document.getElementById('weakonly').click();
    d.dataset.on = sum() + '|' + clr.hidden + '|' + btn.classList.contains('warn');
    const top = el => Math.round(el.getBoundingClientRect().top);
    d.dataset.ownrow = String(top(document.getElementById('hoerbtn')) > top(btn));
    d.dataset.saved = JSON.stringify(JSON.parse(localStorage.getItem(CONFIG.storage_key)).ui);
    clr.click();
    d.dataset.off = sum() + '|' + clr.hidden + '|' + btn.classList.contains('warn') + '|' + (document.activeElement === btn);
    d.dataset.chips = [...document.querySelectorAll('#filters [aria-pressed=true]')].map(b => b.dataset.deck || b.id).join();
    d.dataset.cleared = JSON.stringify(JSON.parse(localStorage.getItem(CONFIG.storage_key)).ui);
    """
    got = smoke(tmp_path, html, extra_js=js)
    assert json.loads(got["errors"]) == []
    assert got["start"] == "All decks|true|Choose cards: All decks"
    assert got["on"] == "Security · Priority 1 only · Mistakes only|false|true", got["on"]
    assert got["ownrow"] == "true"                    # an active filter pushes listen mode to the next row
    assert json.loads(got["saved"]) == {"deck": "security", "p1": True}       # storage protocol unchanged
    assert got["off"] == "All decks|true|false|true"
    assert got["chips"] == "alle"
    assert json.loads(got["cleared"]) == {"deck": "alle", "p1": False}


@needs_chrome
def test_browser_sheets_hold_filters_and_rare_actions(tmp_path):
    html = built(tmp_path)
    js = """
    const vis = %s, fs = document.getElementById('filtersheet'), ms = document.getElementById('moresheet');
    const fb = document.getElementById('filterbtn'), mb = document.getElementById('morebtn');
    d.dataset.closed = [fs.open, ms.open, vis(document.getElementById('chips')), vis(document.getElementById('export'))].join();
    fb.click();
    d.dataset.fopen = [fs.open, fb.getAttribute('aria-expanded'), vis(document.getElementById('chips')), vis(document.getElementById('weakonly'))].join();
    document.getElementById('p1only').click();
    d.dataset.stays = String(fs.open);
    fs.querySelector('[data-close]').click();
    d.dataset.fshut = [fs.open, fb.getAttribute('aria-expanded'), document.activeElement === fb].join();
    mb.click();
    d.dataset.inmore = ['histbtn','export','import','importfile','voices','reset','resetbox'].map(id => ms.contains(document.getElementById(id))).join();
    d.dataset.help = String(ms.querySelectorAll('details.help p').length);
    d.dataset.order = String(ms.querySelector('.danger').contains(document.getElementById('reset')) && !ms.querySelector('.danger').nextElementSibling);
    ms.dispatchEvent(new MouseEvent('click', {bubbles: true}));   // a tap on the backdrop hits the dialog itself
    d.dataset.mshut = [ms.open, mb.getAttribute('aria-expanded')].join();
    d.dataset.foot = String(!!document.querySelector('.foot'));
    """ % shown
    got = smoke(tmp_path, html, extra_js=js)
    assert json.loads(got["errors"]) == []
    assert got["closed"] == "false,false,false,false"
    assert got["fopen"] == "true,true,true,true"
    assert got["stays"] == "true"                    # a filter tap applies at once and leaves the sheet open
    assert got["fshut"] == "false,false,true"
    assert got["inmore"] == "true,true,true,true,true,true,true"
    assert got["help"] == "4" and got["order"] == "true"
    assert got["mshut"] == "false,false"
    assert got["foot"] == "false"


@needs_chrome
def test_browser_boxes_fold_after_the_first_grade(tmp_path):
    html = built(tmp_path)
    js = """
    const vis = %s, boxes = document.getElementById('boxes'), bar = document.getElementById('boxbar');
    d.dataset.before = [vis(boxes), vis(bar)].join();
    document.getElementById('flip').click(); document.querySelector('#stage [data-g="2"]').click();
    d.dataset.folded = [vis(boxes), vis(bar)].join();
    d.dataset.line = document.getElementById('boxbar-t').textContent;
    d.dataset.label = bar.getAttribute('aria-label');
    d.dataset.segs = [...bar.querySelectorAll('[data-seg]')].map(i => i.hidden ? '-' : i.style.flexGrow).join();
    bar.click();
    d.dataset.opened = [vis(boxes), vis(bar)].join();
    document.getElementById('flip').click(); document.querySelector('#stage [data-g="0"]').click();
    d.dataset.after = [vis(boxes), vis(bar)].join();
    """ % shown
    got = smoke(tmp_path, html, extra_js=js)
    assert json.loads(got["errors"]) == []
    assert got["before"] == "true,false"
    assert got["folded"] == "false,true"
    assert got["line"] == "20 new · 0 shaky · 1 almost · 0 known", got["line"]
    assert got["label"] == "Show boxes: " + got["line"]
    assert got["segs"] == "20,-,1,-"
    assert got["opened"] == "true,false"
    assert got["after"] == "true,false"               # opened by hand: stays open for the session


@needs_chrome
def test_browser_listen_bar_grows_only_while_listening(tmp_path):
    html = built(tmp_path)
    js = """
    const vis = %s, hb = document.getElementById('headbar');
    d.dataset.idle = [hb.hasAttribute('data-listen'), vis(document.getElementById('hoerbtn')), vis(document.getElementById('hoervoice')), vis(document.getElementById('hoerpause'))].join();
    hb.setAttribute('data-listen', '');   // the state hoerUI sets while listen mode runs (no speech in headless Chrome)
    d.dataset.on = [vis(document.getElementById('hoervoice')), vis(document.getElementById('hoerpause'))].join();
    const top = el => Math.round(el.getBoundingClientRect().top);
    d.dataset.row = String(top(document.getElementById('listenbar')) > top(document.getElementById('filterbtn')));
    """ % shown
    got = smoke(tmp_path, html, extra_js=js)
    assert json.loads(got["errors"]) == []
    assert got["idle"] == "false,true,false,false"
    assert got["on"] == "true,true"
    assert got["row"] == "true"


@needs_chrome
def test_browser_theme_buttons_are_icons_with_names(tmp_path):
    html = built(tmp_path)
    js = """
    d.dataset.names = [...document.querySelectorAll('#theme button')].map(b => b.getAttribute('aria-label') + '=' + b.title + '=' + b.textContent.trim() + '=' + !!b.querySelector('svg')).join();
    """
    got = smoke(tmp_path, html, extra_js=js)
    assert json.loads(got["errors"]) == []
    assert got["names"] == "Auto=Auto==true,Light=Light==true,Dark=Dark==true"


@needs_chrome
def test_browser_summary_names_the_origin_and_clear_resets_it(tmp_path):
    ex = origin_exam(tmp_path)
    assert build(ex).returncode == 0
    html = (ex / "build" / "index.html").read_text(encoding="utf-8")
    js = """
    d.dataset.inside = String(document.getElementById('filtersheet').contains(document.getElementById('origins')));
    document.querySelector('#origins [data-origin=vl]').click();
    d.dataset.sum = document.getElementById('filtersum').textContent + '|' + document.getElementById('filterclear').hidden;
    document.getElementById('filterclear').click();
    d.dataset.after = document.getElementById('filtersum').textContent + '|' + document.querySelector('#origins [aria-pressed=true]').dataset.origin;
    d.dataset.saved = JSON.stringify(JSON.parse(localStorage.getItem(CONFIG.storage_key)).ui);
    """
    got = smoke(tmp_path, html, extra_js=js)
    assert json.loads(got["errors"]) == []
    assert got["inside"] == "true"
    assert got["sum"] == "All decks · Lecture|false"
    assert got["after"] == "All decks|"
    assert json.loads(got["saved"])["origin"] == ""
