"""Faults a learner meets while studying, each checked in a real headless browser:
wide formulas, spoken TeX, lost focus, two open tabs, filters inside a box, undo after a reset, import while typing.
The page's functions are private, so every check goes through the DOM and localStorage. Skipped without Chrome."""
import json

import pytest

from .test_math import build, math_exam
from .test_smoke import PROGRESS, built, chrome, smoke  # noqa: F401  (built is a fixture)
from .test_tts import GUARD, VOICES, needs_speech, page

pytestmark = pytest.mark.skipif(chrome.find_chrome() is None, reason="no headless Chrome found (set EXAMKIT_CHROME)")
KEY = "examkit-example-v1"


@pytest.fixture(scope="module")
def built_math(tmp_path_factory):
    ex = math_exam(tmp_path_factory.mktemp("math"))
    assert build(ex).returncode == 0
    return (ex / "build" / "index.html").read_text(encoding="utf-8")


def test_wide_formula_scrolls_inside_its_block(tmp_path, built_math):
    """A formula wider than the screen can be scrolled to, on both sides and in notes, and never widens the page."""
    probe = """
  const wide = sel => { const el = document.querySelector(sel), f = document.createElement('span');
    f.style.cssText = 'display:inline-block;width:3000px;height:20px'; el.append(f);
    const ok = el.scrollWidth >= 3000 && ['auto','scroll'].includes(getComputedStyle(el).overflowX)
      && document.documentElement.scrollWidth <= document.documentElement.clientWidth;
    f.remove(); return ok; };
  const r = {q: wide('#stage .q')};
  document.getElementById('flip').click();
  r.a = wide('#stage .solution .a'); r.ctx = wide('#stage .solution .ctx > div');
  window.examkitShow('notes'); r.note = wide('#notes-out .notebody');
  d.dataset.wide = JSON.stringify(r);
"""
    got = smoke(tmp_path, built_math, extra_js=probe)
    assert json.loads(got["wide"]) == {"q": True, "a": True, "ctx": True, "note": True}
    assert json.loads(got["errors"]) == []


SPOKEN = [
    (r"$m=(2,3)\in M$", "m equals (2, 3) in M"),
    (r"$\sigma^\vee\cap\mathbb Z^2$", "sigma dual intersected with Z squared"),
    (r"$\chi^m\circ\lambda^u$", "chi to the m composed with lambda to the u"),
    (r"$t^{-10}$", "t to the minus 10"),
    (r"$x_1x_2=x_3^2$", "x 1 x 2 equals x 3 squared"),
    (r"$\operatorname{Cone}(e_1)\subset N_{\mathbb R}$", "Cone (e 1) subset of N R"),
    (r"$\dfrac{X_4}{X_1^2X_2}$", "X 4 over X 1 squared X 2"),
    (r"$\{(\tfrac a2,\tfrac b2)\mid a+b\text{ even}\}$", "the set (a over 2, b over 2) with a plus b even"),
    (r"$\widehat\phi:M_2\to M_1$", "phi hat: M 2 to M 1"),
    (r"$\begin{pmatrix}1&0\\0&-1\end{pmatrix}$", "matrix 1, 0; 0, minus 1"),
    (r"$\tau\preceq\sigma\in\Sigma$", "tau precedes or equals sigma in capital Sigma"),
    (r"$$\sum_{i=1}^n a_i$$", "sum over i equals 1 to n a i"),
    (r"$\frac12x^10$", "1 over 2 x to the 1 0"),
    (r"$\mathbb R^2_{\ge0}$", "R squared at least 0"),
    (r"$\phi|_{T_1}$", "phi restricted to T 1"),
    (r"$\langle m,\cdot\rangle$", "bracket m, dot"),
    (r"$k^\times$, $P^\circ$", "k star, P circle"),
    (r"$\sigma^{\vee\vee}$", "sigma double dual"),
    (r"$\sup_{x\in P} f(x)$", "supremum over x in P f (x)"),
    ("costs 5 $ today", "costs 5 $ today"),
]


def test_formulas_are_spoken_as_words(tmp_path, built_math):
    probe = f"d.dataset.said = JSON.stringify({json.dumps([t for t, _ in SPOKEN])}.map(t => window.examkitSayMath(t, 'en')));" \
            r"d.dataset.de = window.examkitSayMath('$a\\in B$', 'de');"
    got = smoke(tmp_path, built_math, extra_js=probe)
    assert json.loads(got["said"]) == [s for _, s in SPOKEN]
    assert got["de"] == "a in B"


def test_reader_gets_no_tex(tmp_path, built_math):
    got = smoke(tmp_path, page(built_math, VOICES), extra_js=GUARD + """
  const all = [];
  for(let i = 0; i < 3; i++){ document.getElementById('speak').click(); document.getElementById('flip').click();
    document.querySelector('#stage [data-speak^="a:"]').click(); all.push(...__browserSaid.map(x => x[0]));
    document.querySelector('#stage [data-g="2"]').click(); }
  d.dataset.said = all.join(' | ');""")
    needs_speech(got)
    assert "x 1 squared" in got["said"] and "sum" in got["said"], got["said"]
    assert not any(ch in got["said"] for ch in "$\\{}^_"), got["said"]


def test_focus_survives_flip_tag_and_deck_chip(tmp_path, built):
    got = smoke(tmp_path, built[0], extra_js="""
  const act = () => document.activeElement, f = [];
  const press = b => { b.focus(); b.click(); };
  press(document.getElementById('flip')); f.push(act().classList.contains('solution'));
  press(document.querySelector('#stage [data-u="hoch"]')); f.push(act().dataset.u === 'hoch');
  document.getElementById('filterbtn').click();
  const k = [...document.querySelectorAll('#chips [data-deck]')].at(-1).dataset.deck;
  press(document.querySelector(`#chips [data-deck="${k}"]`)); f.push(act().dataset.deck === k);
  d.dataset.focus = JSON.stringify(f);""")
    assert json.loads(got["focus"]) == [True, True, True]


def test_languages_names_status_and_tab_keys(tmp_path, built):
    got = smoke(tmp_path, built[0], extra_js="""
  d.dataset.lang = document.documentElement.lang + '|' + document.querySelector('#stage .q').lang;
  d.dataset.names = String(['cov-q', 'notes-q'].every(i => document.getElementById(i).getAttribute('aria-label')));
  d.dataset.status = String(['aistate', 'fcount-t', 'repstate'].every(i => document.getElementById(i).getAttribute('role') === 'status'));
  const key = k => document.activeElement.dispatchEvent(new KeyboardEvent('keydown', {key: k, bubbles: true}));
  document.getElementById('tab-cards').focus(); key('ArrowRight'); const a = document.activeElement.id;
  key('End'); const b = document.activeElement.id; key('ArrowRight');
  d.dataset.tabs = [a, b, document.activeElement.id, document.querySelector('[role=tab][tabindex="0"]').id].join(',');""")
    assert got["lang"] == "en-US|en-US"
    assert got["names"] == "true" and got["status"] == "true"
    assert got["tabs"] == "tab-coverage,tab-plan,tab-cards,tab-cards"


OTHER_TAB = f"""
  const LS = '{KEY}', read = () => JSON.parse(localStorage.getItem(LS) || '{{}}').cards || {{}};
  const other = cards => {{ const old = localStorage.getItem(LS), neu = JSON.stringify({{cards, ui: {{deck: 'alle', p1: false}}}});
    localStorage.setItem(LS, neu); return [old, neu]; }};
  const tell = ([o, n]) => dispatchEvent(new StorageEvent('storage', {{key: LS, oldValue: o, newValue: n, storageArea: localStorage}}));
  const G = {{b: 1, r: 1, w: 0, t: Date.now() + 1000, k: 1, dn: 21}};
"""


def test_second_tab_does_not_wipe_grades(tmp_path, built):
    """Another tab saved a grade; this tab saves its filter (with or without a storage event) and must keep it."""
    got = smoke(tmp_path, built[0], extra_js=OTHER_TAB + """
  other({'ex-basic-def': G}); document.getElementById('p1only').click();
  d.dataset.silent = String(!!read()['ex-basic-def']);
  tell(other({'ex-basic-def': G, 'ex-model': G}));
  d.dataset.boxes = document.getElementById('n1').textContent;
  document.getElementById('p1only').click();
  d.dataset.event = Object.keys(read()).sort().join(',');""")
    assert got["silent"] == "true"
    assert got["event"] == "ex-basic-def,ex-model"


def test_reset_in_another_tab_is_not_undone_here(tmp_path, built):
    got = smoke(tmp_path, built[0], extra_js=PROGRESS + OTHER_TAB + """
  window.examkitImport(P({'ex-basic-def': G, 'ex-model': G}));
  localStorage.setItem(LS + '-sicherung', JSON.stringify({t: Date.now() + 2000, cards: read()}));   // a reset writes its backup first
  tell(other({'ex-model': G})); document.getElementById('p1only').click();
  d.dataset.left = Object.keys(read()).join(',');""")
    assert got["left"] == "ex-model"


def test_history_of_two_tabs_is_merged(tmp_path, built):
    got = smoke(tmp_path, built[0], extra_js=f"""
  localStorage.setItem('{KEY}-verlauf', JSON.stringify([{{id: 'ex-model', g: 2, prev: {{b:0,r:0,w:0,t:0}}, t: 5}}]));
  document.getElementById('flip').click(); document.querySelector('#stage [data-g="2"]').click();
  d.dataset.n = String(JSON.parse(localStorage.getItem('{KEY}-verlauf')).length);""")
    assert got["n"] == "2"


def test_filter_inside_a_box_skips_no_card(tmp_path, built):
    got = smoke(tmp_path, built[0], extra_js="""
  document.querySelector('[data-fach="0"]').click();
  const open = () => document.getElementById('fachinfo').textContent.match(/\\d+/)[0];
  const a = open(); for(const id of ['p1only', 'p1only', 'weakonly', 'weakonly']) document.getElementById(id).click();
  d.dataset.open = a + ',' + open();""")
    a, b = got["open"].split(",")
    assert a == b == "3"


def test_import_keeps_a_typed_answer_and_drops_broken_counters(tmp_path, built):
    got = smoke(tmp_path, built[0], extra_js=PROGRESS + """
  document.getElementById('ans').value = 'my answer';
  const r = window.examkitImport(P({'ex-model': {b:1, r:1, w:0, t:5, k:1, dn:21}, 'ex-basic-def': {b:1, r:1, w:0, t:5, k:'x', dn:21}}));
  d.dataset.n = String(r.cards); d.dataset.k = String(window.examkitExport().cards['ex-basic-def'].k); d.dataset.ans = document.getElementById('ans').value;""")
    assert got["n"] == "2" and got["ans"] == "my answer"
    assert got["k"] == "undefined"      # the broken counter goes, the card stays


def test_undo_after_reset_keeps_newer_grades(tmp_path, built):
    """setTimeout is shortened so that the three-second lock of the last reset step opens at once."""
    fast = "<script>{const s = window.setTimeout; window.setTimeout = (f, ms, ...a) => s(f, ms === 1000 ? 0 : ms, ...a);}</script>"
    got = smoke(tmp_path, page(built[0], fast), extra_js=PROGRESS + """
  window.examkitImport(P({'ex-basic-def': {b:2, r:2, w:0, t:5, k:2, dn:102}, 'ex-model': {b:2, r:2, w:0, t:5, k:1, dn:101}}));
  const step = r => document.querySelector(`#resetbox [data-r=${r}]`);
  document.getElementById('weakonly').click(); document.getElementById('reset').click();
  d.dataset.where = document.getElementById('resetbox').textContent;
  step('nein').click(); document.getElementById('weakonly').click();
  document.getElementById('reset').click(); step('weiter').click();
  window.__later = new Promise(ok => { const w = () => step('los') && !step('los').disabled ? ok() : setTimeout(w, 20); w(); }).then(() => {
    step('los').click(); return new Promise(ok => setTimeout(ok, 50)); }).then(() => {
    document.getElementById('flip').click(); document.querySelector('#stage [data-g="0"]').click();
    step('undo').click();
    const c = window.examkitExport().cards; d.dataset.cards = String(Object.keys(c).length);
    d.dataset.wrong = String(Object.values(c).filter(S => S.w > 0).length); });""")
    assert "mistakes" in got["where"].lower(), got["where"]
    assert int(got["cards"]) >= 2 and got["wrong"] == "1", got


def test_regrade_updates_last_graded(tmp_path, built):
    got = smoke(tmp_path, built[0], extra_js="""
  document.getElementById('flip').click(); document.querySelector('#stage [data-g="0"]').click();
  const line = () => document.querySelector('#stage .prev summary').textContent, before = line();
  document.getElementById('histbtn').click(); document.querySelector('#hist [data-hg="2"]').click();
  d.dataset.changed = String(before !== line());""")
    assert got["changed"] == "true"


def test_stale_tab_without_a_reset_deletes_nothing(tmp_path, built):
    """A tab still showing an older page writes its old state: that looks like a reset but has no backup."""
    got = smoke(tmp_path, built[0], extra_js=PROGRESS + OTHER_TAB + """
  window.examkitImport(P({'ex-basic-def': G, 'ex-model': G}));
  tell(other({}));
  d.dataset.kept = Object.keys(window.examkitExport().cards).sort().join(',');
  d.dataset.stored = Object.keys(read()).sort().join(',');""")
    assert got["kept"] == got["stored"] == "ex-basic-def,ex-model"


def test_undo_after_reset_restores_cards_that_were_only_postponed(tmp_path, built):
    fast = "<script>{const s = window.setTimeout; window.setTimeout = (f, ms, ...a) => s(f, ms === 1000 ? 0 : ms, ...a);}</script>"
    got = smoke(tmp_path, page(built[0], fast), extra_js=PROGRESS + """
  const C = {b:2, r:2, w:0, t:5, k:2, dn:102};
  window.examkitImport(P({'ex-basic-def': C, 'ex-model': C, 'ex-svc-thing': C}));
  const step = r => document.querySelector(`#resetbox [data-r=${r}]`);
  document.getElementById('reset').click(); step('weiter').click();
  new Promise(ok => { const w = () => step('los') && !step('los').disabled ? ok() : setTimeout(w, 20); w(); }).then(() => {
    step('los').click(); return new Promise(ok => setTimeout(ok, 50)); }).then(() => {
    for(let i = 0; i < 3; i++) document.getElementById('skip').click();
    step('undo').click(); document.getElementById('p1only').click();
    d.dataset.boxes = Object.values(JSON.parse(localStorage.getItem('examkit-example-v1')).cards).map(S => S.b).join(','); });""")
    assert got["boxes"] == "2,2,2"


# The artifact database, faked: documents in memory, every write of the progress document is recorded
DB = """<script>
window.__docs = {'fortschritt/stand': {v: 1, cards: {'ex-model': {b:2, r:2, w:0, t:5, k:7, dn:107}, 'gone-card': {b:3, r:3, w:0, t:5, k:6, dn:256}}}};
window.__writes = [];
const doc = p => ({
  get: async () => ({exists: p in __docs, data: () => JSON.parse(JSON.stringify(__docs[p]))}),
  set: async v => { __docs[p] = JSON.parse(JSON.stringify(v)); if(p === 'fortschritt/stand') __writes.push(Object.keys(v.cards)); },
  update: async v => { Object.assign(__docs[p].cards, JSON.parse(JSON.stringify(v.cards))); },
  onSnapshot: () => () => {}});
window.claude = {use: async n => n === 'db' ? {doc, collection: () => ({add: async () => {}})} : null};
</script>"""


def test_database_progress_survives_the_new_page(tmp_path, built):
    """Progress stored online by an older page: loaded, kept with one more grade, also cards this build does not know."""
    got = smoke(tmp_path, page(built[0], DB), extra_js="""
  document.getElementById('flip').click(); document.querySelector('#stage [data-g="2"]').click();
  setTimeout(() => { const c = __docs['fortschritt/stand'].cards;
    d.dataset.ids = String(Object.keys(c).length); d.dataset.old = JSON.stringify([c['ex-model'].b >= 2, c['gone-card']]);
    d.dataset.full = String(__writes.every(w => w.includes('ex-model') && w.includes('gone-card'))); }, 100);""")
    assert int(got["ids"]) in (2, 3) and got["full"] == "true"
    assert json.loads(got["old"]) == [True, {"b": 3, "r": 3, "w": 0, "t": 5, "k": 6, "dn": 256}]
    assert json.loads(got["errors"]) == []


def test_import_cleans_the_state_kept_in_history_entries(tmp_path, built):
    got = smoke(tmp_path, built[0], extra_js=PROGRESS + """
  const p = P({}), good = {b:1, r:1, w:2, t:5, k:1, dn:21};
  p.hist = [{id:'ex-model', g:0, t:6, prev:{...good, w:'<i id=x>'}}, {id:'ex-basic-def', g:0, t:7, prev:{b:'1'}}, {id:'ex-svc-thing', g:0, t:8, prev:good}];
  window.examkitImport(p);
  d.dataset.hist = JSON.stringify(window.examkitExport().hist);""")
    assert json.loads(got["errors"]) == []
    hist = {h["id"]: h["prev"] for h in json.loads(got["hist"])}
    assert hist == {"ex-model": {"b": 1, "r": 1, "w": 0, "t": 5, "k": 1, "dn": 21},
                    "ex-svc-thing": {"b": 1, "r": 1, "w": 2, "t": 5, "k": 1, "dn": 21}}


def test_regrade_of_a_history_entry_without_an_earlier_state(tmp_path, built):
    got = smoke(tmp_path, built[0], extra_js=PROGRESS + """
  const p = P({}); p.hist = [{id:'ex-model', g:0, t:6}]; window.examkitImport(p);
  document.getElementById('histbtn').click(); document.querySelector('#hist [data-hg="1"]').click();
  d.dataset.b = String(window.examkitExport().cards['ex-model'].b);""")
    assert json.loads(got["errors"]) == [] and got["b"] == "1"


def test_stored_counters_are_shown_as_numbers(tmp_path, built):
    import re
    key = re.search(r'"storage_key": ?"([^"]+)"', built[0]).group(1)
    stored = json.dumps({"cards": {i: {"b": "<i class=x>", "r": 0, "w": "<i class=x>", "t": 5} for i in ("ex-model", "ex-basic-def", "ex-svc-thing")}})
    first = f"<script>localStorage.setItem({json.dumps(key)}, {json.dumps(stored).replace('<', chr(92) + 'u003c')})</script>"
    got = smoke(tmp_path, page(built[0], first), extra_js="d.dataset.n = String(document.querySelectorAll('#stage i.x').length);")
    assert got["n"] == "0"
