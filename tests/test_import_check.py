"""Progress from the browser storage, a file, another tab or the database: broken values are repaired, a valid file
arrives unchanged, and saved values are escaped when shown. Skipped without Chrome."""
import json

import pytest

from .test_smoke import PROGRESS, built, chrome, smoke  # noqa: F401  (built is a fixture)
from .test_study_bugs import DB, KEY, OTHER_TAB
from .test_tts import page

pytestmark = pytest.mark.skipif(chrome.find_chrome() is None, reason="no headless Chrome found (set EXAMKIT_CHROME)")

IDS = ["ex-basic-def", "ex-model", "ex-svc-thing"]
# Text where a number belongs; the <b> shows whether the page escapes it
TEXT = "4<b>x</b>"
HEAD = """
  const head = () => document.querySelector('#stage .card-head');
  const report = () => { d.dataset.tags = String(head().querySelectorAll('b').length); d.dataset.head = head().textContent; };
"""


def bad_cards(**fields):
    return json.dumps({i: {"b": 1, "r": 1, "w": 1, "t": 5, "k": 1, "dn": 21, **fields} for i in IDS})


@pytest.mark.parametrize("take", [
    "const f = P({}); f.hist = [entry]; window.examkitImport(f);",
    "dispatchEvent(new StorageEvent('storage', {key: LS + '-verlauf', newValue: JSON.stringify([entry])}));",
], ids=["file", "tab"])
def test_corrected_history_entry_gives_a_clean_card(tmp_path, built, take):
    """The state before a grade comes back when the grade is corrected: broken numbers in it count as 0."""
    got = smoke(tmp_path, built[0], extra_js=PROGRESS + OTHER_TAB + HEAD + f"""
  const id = document.getElementById('ans').dataset.cid;
  const entry = {{id, g: 0, prev: {{b: 1, r: '{TEXT}', w: '{TEXT}', t: 5, k: 1, dn: 21}}, t: 5}};
  {take}
  document.getElementById('histbtn').click(); document.querySelector('#hist [data-hg="2"]').click();
  d.dataset.same = String(document.getElementById('ans').dataset.cid === id); report();
  d.dataset.card = JSON.stringify(window.examkitExport().cards[id]);""")
    assert got["same"] == "true" and got["tags"] == "0", got
    card = json.loads(got["card"])
    assert (card["b"], card["r"], card["w"]) == (2, 1, 0)
    assert json.loads(got["errors"]) == []


def test_import_repairs_the_earlier_state_in_the_history(tmp_path, built):
    got = smoke(tmp_path, built[0], extra_js=PROGRESS + f"""
  const f = P({{}});
  f.hist = [{{id: 'ex-model', g: 0, prev: {{b: '{TEXT}', r: 2, w: '{TEXT}', t: '{TEXT}', k: '{TEXT}', dn: null, u: 'hoch'}}, t: 9, m: '{TEXT}'}},
            {{id: 'ex-model', g: 2, prev: '{TEXT}', t: 8}}, {{id: 'ex-model', g: 2, prev: {{b: 0}}, t: '{TEXT}'}}];
  window.examkitImport(f); d.dataset.hist = JSON.stringify(window.examkitExport().hist);""")
    assert json.loads(got["hist"]) == [
        {"id": "ex-model", "g": 0, "prev": {"b": 0, "r": 2, "w": 0, "u": "hoch"}, "t": 9},
        {"id": "ex-model", "g": 2, "prev": {"b": 0}, "t": 8}]


def test_cards_of_another_tab_are_repaired(tmp_path, built):
    got = smoke(tmp_path, built[0], extra_js=OTHER_TAB + HEAD + f"""
  tell(other({bad_cards(b=TEXT, w=TEXT, k=TEXT, dn=None)})); document.getElementById('flip').click(); report();
  d.dataset.card = JSON.stringify(window.examkitExport().cards['ex-model']);""")
    assert got["tags"] == "0", got
    assert json.loads(got["card"]) == {"b": 0, "r": 1, "w": 0, "t": 5}


def test_cards_of_the_database_are_repaired(tmp_path, built):
    docs = f"<script>__docs['fortschritt/stand'].cards = {bad_cards(b=TEXT, w=TEXT)};</script>"
    got = smoke(tmp_path, page(built[0], DB + docs), extra_js=HEAD + """
  report(); d.dataset.card = JSON.stringify(window.examkitExport().cards['ex-model']);""")
    assert got["tags"] == "0", got
    assert json.loads(got["card"]) == {"b": 0, "r": 1, "w": 0, "t": 5, "k": 1, "dn": 21}
    assert json.loads(got["errors"]) == []


def test_only_card_states_are_taken_from_another_tab(tmp_path, built):
    got = smoke(tmp_path, built[0], extra_js=OTHER_TAB + """
  tell(other(JSON.parse('{"__proto__": {"b": 1, "t": 5}, "ex-model": [1], "ex-basic-def": {"b": 1, "t": 5}}')));
  const cards = window.examkitExport().cards;
  d.dataset.plain = String(Object.getPrototypeOf(cards) === Object.prototype); d.dataset.ids = Object.keys(cards).join(',');""")
    assert got["plain"] == "true" and got["ids"] == "ex-basic-def"


def stored(cards):
    return f"<script>localStorage.setItem('{KEY}', JSON.stringify({{cards: {cards}, ui: {{deck: 'alle', p1: true}}}}));</script>"


def test_stored_cards_are_repaired_at_load(tmp_path, built):
    got = smoke(tmp_path, page(built[0], stored(bad_cards(b=TEXT, w=TEXT, k=TEXT))), extra_js=HEAD + """
  report(); d.dataset.card = JSON.stringify(window.examkitExport().cards['ex-model']);
  d.dataset.filter = document.getElementById('p1only').getAttribute('aria-pressed');""")
    assert got["tags"] == "0" and "4" not in got["head"], got
    assert json.loads(got["card"]) == {"b": 0, "r": 1, "w": 0, "t": 5, "dn": 21}
    assert got["filter"] == "true"
    assert json.loads(got["errors"]) == []


# "box": an object that JavaScript cannot turn into text or a number
# "extra": a field that is not part of a card state
@pytest.mark.parametrize("broken", [{"k": TEXT}, {"b": {"toString": 1, "valueOf": 1}}, {"k": None, "__proto__": {"k": TEXT}}],
                         ids=["counter", "box", "extra"])
def test_broken_stored_card_does_not_disturb_the_next_grade(tmp_path, built, broken):
    """One stored card has a broken number: the page starts, and a grade of another card gets a proper position."""
    text = json.dumps({"cards": {"ex-model": {"b": 1, "r": 1, "w": 0, "t": 5, "k": 1, "dn": 1000, **broken}}})
    plant = f"<script>localStorage.setItem('{KEY}', {json.dumps(text)});</script>"
    got = smoke(tmp_path, page(built[0], plant), extra_js=f"""
  const id = (document.getElementById('ans') || {{dataset: {{}}}}).dataset.cid; d.dataset.id = String(id);
  if(id){{ document.getElementById('flip').click(); document.querySelector('#stage [data-g="2"]').click();
    d.dataset.card = JSON.stringify(JSON.parse(localStorage.getItem('{KEY}')).cards[id]); }}""")
    assert json.loads(got["errors"]) == []
    assert got["id"] in ("ex-basic-def", "ex-svc-thing"), got
    card = json.loads(got["card"])
    assert isinstance(card["k"], int) and card["dn"] == card["k"] + 100, card


def test_stored_card_without_a_valid_time_yields_to_a_dated_one(tmp_path, built):
    got = smoke(tmp_path, page(built[0], stored(bad_cards(b=3, t=TEXT))), extra_js=OTHER_TAB + """
  const card = () => JSON.stringify(window.examkitExport().cards['ex-model']);
  d.dataset.before = card(); tell(other({'ex-model': {b: 1, r: 1, w: 0, t: 5, k: 1, dn: 21}})); d.dataset.after = card();""")
    assert json.loads(got["before"]) == {"b": 3, "r": 1, "w": 1, "k": 1, "dn": 21}
    assert json.loads(got["after"]) == {"b": 1, "r": 1, "w": 0, "t": 5, "k": 1, "dn": 21}


def test_stored_text_is_shown_as_text(tmp_path, built):
    """The card head escapes by itself: with the repair switched off, a stored text still shows as plain text."""
    start = "function cleanState(S){"
    assert built[0].count(start) == 1
    html = built[0].replace(start, start + " return S;")
    got = smoke(tmp_path, page(html, stored(bad_cards(b=TEXT, w=TEXT))), extra_js=HEAD + "report();")
    assert got["tags"] == "0" and got["head"].count(TEXT) == 2, got


def test_valid_file_arrives_unchanged(tmp_path, built):
    """Also old shapes: a card without counts, one with the former field "due", one with the learner's own priority ("u"),
    an unknown card, history entries without an earlier state."""
    got = smoke(tmp_path, built[0], extra_js=PROGRESS + """
  const f = P({'ex-basic-def': {b: 3, t: 9}, 'ex-model': {b: 1, r: 2, w: 1, t: 8, k: 4, dn: 24, u: 'hoch'},
               'ex-svc-thing': {b: 2, r: 2, w: 0, t: 7, due: 12345}, 'gone-card': {b: 0, r: 0, w: 0, t: 6, dn: 30, u: ''}});
  f.hist = [{id: 'ex-model', g: 0, prev: {b: 2, r: 2, w: 0, t: 4, k: 2, dn: 102, u: 'hoch'}, t: 8, m: 9},
            {id: 'ex-svc-thing', g: 2, prev: {b: 1, r: 1, w: 0, t: 3, due: 99}, t: 7}, {id: 'gone-card', g: 1, prev: {b: 0, r: 0, w: 0, t: 0}, t: 6},
            {id: 'ex-model', g: 2, t: 5}, {id: 'ex-model', g: 2, prev: null, t: 4}];
  f.plan = {'day-1': true};
  const want = JSON.stringify([f.cards, f.hist, f.plan]), r = window.examkitImport(JSON.parse(JSON.stringify(f)));
  const e = window.examkitExport();
  d.dataset.n = String(r.cards); d.dataset.want = want; d.dataset.got = JSON.stringify([e.cards, e.hist, e.plan]);""")
    assert got["n"] == "4" and got["got"] == got["want"]
    assert json.loads(got["errors"]) == []
