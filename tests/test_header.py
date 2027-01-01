"""Cards-tab header: deck filter button with a sheet (decks can be mixed), priority 1 and mistakes as switches below, a More sheet, boxes that fold after the first grade,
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
def test_browser_filter_summary_mix_and_clear(tmp_path):
    html = built(tmp_path)
    js = """
    const sum = () => document.getElementById('filtersum').textContent, cnt = document.getElementById('fcount');
    const btn = document.getElementById('filterbtn'), saved = () => JSON.stringify(JSON.parse(localStorage.getItem(CONFIG.storage_key)).ui);
    const top = el => Math.round(el.getBoundingClientRect().top);
    d.dataset.start = sum() + '|' + cnt.hidden + '|' + btn.getAttribute('aria-label');
    const chip = k => document.querySelector('#chips [data-deck=' + k + ']');
    chip('security').click();
    d.dataset.one = sum() + '|' + saved();
    chip('concepts').click();
    d.dataset.mix = sum() + '|' + saved() + '|' + [...document.querySelectorAll('#chips [aria-pressed=true]')].map(b => b.dataset.deck).join();
    document.getElementById('p1only').click();
    const cards = JSON.parse(document.getElementById('cards').textContent);
    const want = cards.filter(c => ['security','concepts'].includes(c.deck) && c.p === 1).length;
    d.dataset.count = [cnt.hidden, document.getElementById('fcount-t').textContent === want + ' of ' + cards.length + ' cards'].join();
    d.dataset.rows = [top(document.getElementById('hoerbtn')) === top(btn), top(document.getElementById('p1only')) > top(btn)].join();
    document.getElementById('weakonly').click();
    d.dataset.saved = saved();
    document.getElementById('filterclear').click();
    d.dataset.off = sum() + '|' + cnt.hidden + '|' + document.getElementById('p1only').getAttribute('aria-pressed') + document.getElementById('weakonly').getAttribute('aria-pressed') + '|' + (document.activeElement === btn);
    d.dataset.cleared = saved();
    chip('security').click(); chip('concepts').click(); chip('scenarios').click();
    d.dataset.all = sum() + '|' + document.querySelector('#chips [data-deck=alle]').getAttribute('aria-pressed');
    """
    got = smoke(tmp_path, html, extra_js=js)
    assert json.loads(got["errors"]) == []
    assert got["start"] == "All decks|true|Choose cards: All decks"
    assert got["one"] == 'Security|{"deck":"security","p1":false}'      # one deck: stored exactly as before
    assert got["mix"] == 'Concepts, Security|{"deck":"alle","decks":["security","concepts"],"p1":false}|concepts,security', got["mix"]
    assert got["count"] == "false,true"
    assert got["rows"] == "true,true"                 # listen stays beside the filter button, the switches below
    assert json.loads(got["saved"]) == {"deck": "alle", "decks": ["security", "concepts"], "p1": True}   # mistakes only is never stored
    assert got["off"] == "All decks|true|falsefalse|true"
    assert json.loads(got["cleared"]) == {"deck": "alle", "p1": False}
    assert got["all"] == "All decks|true"             # every deck picked is the same as all


@needs_chrome
@pytest.mark.parametrize("ui, want", [
    ({"deck": "alle", "decks": ["scenarios", "security", "gone"], "p1": False}, "Security, Scenarios"),
    ({"deck": "security", "p1": False}, "Security"),
    ({"deck": "gone", "p1": False}, "All decks"),          # a deck that no longer exists falls back to all
])
def test_browser_stored_decks_load(tmp_path, ui, want):
    html = built(tmp_path)
    key = json.loads((ROOT / "demo" / "exam.json").read_text(encoding="utf-8"))["storage_key"]
    plant = "<script>localStorage.setItem(%s, %s)</script>" % (json.dumps(key), json.dumps(json.dumps({"cards": {}, "ui": ui})))
    html = html.replace('<meta charset="utf-8">', '<meta charset="utf-8">' + plant, 1)
    got = smoke(tmp_path, html, extra_js="d.dataset.sum = document.getElementById('filtersum').textContent;")
    assert json.loads(got["errors"]) == []
    assert got["sum"] == want


@needs_chrome
def test_browser_mistakes_only_ends_when_answered_right(tmp_path):
    html = built(tmp_path)
    js = """
    const stage = document.getElementById('stage'), weak = document.getElementById('weakonly');
    document.getElementById('flip').click(); document.querySelector('#stage [data-g="0"]').click();
    weak.click();
    d.dataset.pool = [document.getElementById('fcount-t').textContent, weak.getAttribute('aria-pressed')].join('|');
    document.getElementById('flip').click(); document.querySelector('#stage [data-g="2"]').click();
    d.dataset.done = [document.getElementById('fcount-t').textContent, stage.textContent.includes('No open mistakes'), !!document.getElementById('weakoff')].join('|');
    document.getElementById('weakoff').click();
    d.dataset.back = [weak.getAttribute('aria-pressed'), !!document.querySelector('#stage .card'), document.getElementById('fcount').hidden].join();
    """
    got = smoke(tmp_path, html, extra_js=js)
    assert json.loads(got["errors"]) == []
    assert got["pool"] == "1 of 21 cards|true"
    assert got["done"] == "0 of 21 cards|true|true"   # one right answer after the mistake ends it
    assert got["back"] == "false,true,true"


@needs_chrome
def test_browser_sheets_hold_filters_and_rare_actions(tmp_path):
    html = built(tmp_path)
    js = """
    const vis = %s, fs = document.getElementById('filtersheet'), ms = document.getElementById('moresheet');
    const fb = document.getElementById('filterbtn'), mb = document.getElementById('morebtn');
    d.dataset.closed = [fs.open, ms.open, vis(document.getElementById('chips')), vis(document.getElementById('export'))].join();
    fb.click();
    d.dataset.fopen = [fs.open, fb.getAttribute('aria-expanded'), vis(document.getElementById('chips')), fs.contains(document.getElementById('weakonly'))].join();
    document.querySelector('#chips [data-deck=security]').click();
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
    assert got["fopen"] == "true,true,true,false"   # the quick switches live in the header row, not in the sheet
    assert got["stays"] == "true"                    # a filter tap applies at once and leaves the sheet open
    assert got["fshut"] == "false,false,true"
    assert got["inmore"] == "true,true,true,true,true,true,true"
    assert got["help"] == "4" and got["order"] == "true"
    assert got["mshut"] == "false,false"
    assert got["foot"] == "false"


@needs_chrome
def test_browser_boxes_start_folded(tmp_path):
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
    assert got["before"] == "false,true"               # a thin bar from the start: the card is on the first screen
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
    d.dataset.sum = document.getElementById('filtersum').textContent + '|' + document.getElementById('fcount').hidden;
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
