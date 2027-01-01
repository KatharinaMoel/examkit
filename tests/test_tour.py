"""Guided tour (exam.json "tour"): validation, no trace without the key, the public demo, real-Chrome walk."""
import json
import pathlib
import shutil
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from engine import build as b  # noqa: E402
from engine import chrome  # noqa: E402
from tests.test_smoke import smoke  # noqa: E402

TPL = ROOT / "engine" / "template"
STEP = {"selector": "#flip", "title": "Show", "text": "Shows the answer."}
needs_chrome = pytest.mark.skipif(chrome.find_chrome() is None, reason="no headless Chrome found (set EXAMKIT_CHROME)")


def copy(tmp_path, name):
    ex = tmp_path / name
    shutil.copytree(ROOT / name, ex, ignore=shutil.ignore_patterns("build"))
    return ex


def build(ex, *args):
    return subprocess.run([sys.executable, str(ROOT / "engine" / "build.py"), str(ex), *args], capture_output=True, text=True)


def with_tour(tmp_path, tour):
    ex = copy(tmp_path, "example")
    f = ex / "exam.json"
    exam = json.loads(f.read_text(encoding="utf-8"))
    exam["tour"] = tour
    f.write_text(json.dumps(exam), encoding="utf-8")
    return ex


# --- validation ------------------------------------------------------------------------------

def test_valid_tour_passes():
    assert b.check_tour([STEP, {**STEP, "tab": "plan", "before": "#flip", "needs_claude": True}]) == []


@pytest.mark.parametrize("tour, msg", [
    ([], "non-empty list"),
    ({"selector": "#x"}, "non-empty list"),
    (["#flip"], "must be an object"),
    ([{**STEP, "selector": " "}], "'selector' must be a non-empty string"),
    ([{"selector": "#x", "text": "t"}], "'title' must be a non-empty string"),
    ([{**STEP, "tab": "settings"}], "'tab' must be one of"),
    ([{**STEP, "needs_claude": "yes"}], "'needs_claude' must be true or false"),
    ([{**STEP, "before": ""}], "'before' must be a non-empty CSS selector"),
    ([{**STEP, "titel": "typo"}], "unknown key(s) titel"),
])
def test_bad_tour_is_rejected(tour, msg):
    errors = b.check_tour(tour)
    assert any(msg in e for e in errors), errors


def test_bad_tour_stops_the_build(tmp_path):
    r = build(with_tour(tmp_path, [{"selector": "#x"}]), "--check")
    assert r.returncode == 1 and "exam.tour step 1" in r.stderr


# --- no trace without the key ----------------------------------------------------------------

def test_without_tour_the_page_has_no_trace(tmp_path):
    ex = copy(tmp_path, "example")
    assert build(ex).returncode == 0
    html = (ex / "build" / "index.html").read_text(encoding="utf-8")
    assert "examkitTour" not in html and "examkitFront" not in html and "/*TOUR" not in html and "tour_" not in html and "tour-ring" not in html
    assert b.tour_block({}) == "" and b.tour_block({"tour": []}) == ""
    assert (TPL / "index.html").read_text(encoding="utf-8").count("/*TOUR*/") == 1


def test_with_tour_the_page_has_snippet_and_strings(tmp_path):
    ex = with_tour(tmp_path, [STEP])
    r = build(ex)
    assert r.returncode == 0 and "guided tour with 1 steps" in r.stderr
    html = (ex / "build" / "index.html").read_text(encoding="utf-8")
    assert "window.examkitTour" in html and "/*TOUR" not in html
    assert html.endswith("})();\n</script>\n")    # the tour sits before the main script; the page ending is unchanged


def test_tour_strings_exist_in_every_language():
    for f in TPL.glob("ui.*.json"):
        ui = json.loads(f.read_text(encoding="utf-8"))
        tour_keys = {k for k in ui if k.startswith("tour_")}
        assert {"tour_start", "tour_next", "tour_back", "tour_done", "tour_close", "tour_step", "tour_claude_only"} == tour_keys, f.name
        assert b.page_ui(ui, {"origins": {"a": "A"}}) == {k: v for k, v in ui.items() if k not in tour_keys and not k.startswith("quote_")}


# --- the public demo -------------------------------------------------------------------------

def test_demo_builds_with_full_coverage(tmp_path):
    ex = copy(tmp_path, "demo")
    r = build(ex)
    assert r.returncode == 0, r.stderr
    m = json.loads((ex / "build" / "build.json").read_text(encoding="utf-8"))
    for kind in ("tasks", "services", "concepts"):
        s = m["coverage"][kind]
        assert s["green"] == s["total"] > 0, (kind, s)
    assert m["cards"] >= 20 and set(m["ids"]) == set(json.loads((ROOT / "demo" / "card-ids.json").read_text(encoding="utf-8")))


def test_demo_plan_download_points_into_the_print_pack():
    plan = json.loads((ROOT / "demo" / "plan.json").read_text(encoding="utf-8"))
    dls = [l for d in plan["tage"] for i in d["items"] for l in i.get("links", []) if l.get("dl")]
    assert [l["u"] for l in dls] == ["print/00-complete.pdf"]


# --- browser ---------------------------------------------------------------------------------

@needs_chrome
def test_browser_walks_the_demo_tour(tmp_path):
    ex = copy(tmp_path, "demo")
    assert build(ex).returncode == 0
    html = (ex / "build" / "index.html").read_text(encoding="utf-8")
    steps = json.loads((ex / "exam.json").read_text(encoding="utf-8"))["tour"]
    js = """
    const t = window.examkitTour, log = [];
    const pop = () => document.querySelector('.tour-pop');
    const inView = el => { const r = el.getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight + 1 && r.left >= 0 && r.right <= document.documentElement.clientWidth + 1; };
    d.dataset.before = String(!!pop()) + ',' + String(!!document.getElementById('tour-start'));
    t.start();
    for(let i = 0; i < 40 && t.step() >= 0; i++){
      const tab = ['cards','coverage','notes','plan'].find(v => !document.getElementById('view-'+v).hidden);
      const tr = document.querySelector(CONFIG.tour[t.step()].selector).getBoundingClientRect(), rr = document.querySelector('.tour-ring').getBoundingClientRect();
      const ringOk = Math.abs(rr.top - (tr.top - 4)) < 2 && Math.abs(rr.left - (tr.left - 4)) < 2 && Math.abs(rr.width - (tr.width + 8)) < 2;
      log.push([t.step(), pop().querySelector('h2').textContent, tab, !!pop().querySelector('.tour-claude'), inView(pop()) && ringOk, document.activeElement === pop()]);
      if(t.step() === 3){ t.back(); log.push(['back', t.step()]); t.next(); }
      if(pop().querySelector('.tour-go').textContent === T('tour_done')) break;
      t.next();
    }
    d.dataset.log = JSON.stringify(log);
    document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}));
    d.dataset.after = String(!!pop()) + ',' + String(!!document.querySelector('.tour-ring')) + ',' + t.step();
    """
    got = smoke(tmp_path, html, extra_js=js)
    assert json.loads(got["errors"]) == []
    assert got["before"] == "false,true"                 # never starts by itself; the button is there
    log = json.loads(got["log"])
    shown = [e for e in log if e[0] != "back"]
    assert [e[1] for e in shown] == [s["title"] for s in steps], "every demo step must find its target"
    assert ["back", 2] in log
    for (i, title, tab, claude, in_view, focused), s in zip(shown, steps):
        assert claude == bool(s.get("needs_claude")), title
        assert in_view and focused, title
        if "tab" in s:
            assert tab == s["tab"], title
    assert got["after"] == "false,false,-1"


@needs_chrome
def test_browser_skips_a_missing_target(tmp_path):
    tour = [{"selector": "h1", "title": "One", "text": "a"}, {"selector": "#nowhere", "title": "Gone", "text": "b"},
            {"selector": "#morebtn", "title": "Three", "text": "c"}]
    ex = with_tour(tmp_path, tour)
    assert build(ex).returncode == 0
    html = (ex / "build" / "index.html").read_text(encoding="utf-8")
    js = """
    const t = window.examkitTour; t.start(); t.next();
    d.dataset.at = t.step() + ':' + document.querySelector('.tour-pop h2').textContent;
    t.back();
    d.dataset.back = t.step() + ':' + document.querySelector('.tour-pop h2').textContent;
    """
    got = smoke(tmp_path, html, extra_js=js)
    assert json.loads(got["errors"]) == []
    assert got["at"] == "2:Three" and got["back"] == "0:One"


@needs_chrome
def test_browser_back_and_restart_after_the_answer_was_revealed(tmp_path):
    """A step that reveals the answer must not hide the question-side steps on Back or on a restart."""
    ex = copy(tmp_path, "demo")
    assert build(ex).returncode == 0
    html = (ex / "build" / "index.html").read_text(encoding="utf-8")
    steps = json.loads((ex / "exam.json").read_text(encoding="utf-8"))["tour"]
    grade = next(i for i, s in enumerate(steps) if s.get("before") == "#flip")
    js = """
    const t = window.examkitTour, h = () => document.querySelector('.tour-pop h2').textContent;
    t.start(); for(let i = 0; i < %d; i++) t.next();
    d.dataset.grade = t.step() + ':' + h();
    t.back(); d.dataset.goback = t.step() + ':' + h();
    t.close(); t.start(); t.next(); t.next();
    d.dataset.restart = t.step() + ':' + h();
    """ % grade
    got = smoke(tmp_path, html, extra_js=js)
    assert json.loads(got["errors"]) == []
    assert got["grade"] == f"{grade}:{steps[grade]['title']}"
    assert got["goback"] == f"{grade - 1}:{steps[grade - 1]['title']}"
    assert got["restart"] == f"2:{steps[2]['title']}"


@needs_chrome
def test_browser_back_stays_open_when_nothing_earlier_is_visible(tmp_path):
    tour = [{"selector": "#nowhere", "title": "Gone", "text": "a"}, {"selector": "h1", "title": "Two", "text": "b"}]
    ex = with_tour(tmp_path, tour)
    assert build(ex).returncode == 0
    html = (ex / "build" / "index.html").read_text(encoding="utf-8")
    js = """
    const t = window.examkitTour; t.start(); d.dataset.start = String(t.step());
    t.back(); d.dataset.back = t.step() + ':' + String(!!document.querySelector('.tour-pop'));
    """
    got = smoke(tmp_path, html, extra_js=js)
    assert json.loads(got["errors"]) == []
    assert got["start"] == "1" and got["back"] == "1:true"


def test_without_tour_the_hook_is_empty():
    t = (TPL / "index.html").read_text(encoding="utf-8")
    assert t.count("/*TOUR_HOOK*/") == 1
    assert "examkitFront" not in t
