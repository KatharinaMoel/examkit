"""Listen mode with audio files: config check, which files a build makes, and the player in a real headless browser.

No voice model, no ffmpeg and no internet: a fake voice records what it is asked to say, and the browser tests
replace the playback of the <audio> element, so that the test decides when a file ends. audio.OFFLINE in the test pages
blocks MathJax and everything else that a page would load.
"""
import functools
import http.server
import json
import math
import re
import shutil
import sys
import threading
import urllib.request

import pytest

from engine import audio, build, serve

from .test_smoke import CHARSET, EX, chrome, smoke
from .test_tts import GUARD, VOICES, needs_speech

needs_chrome = pytest.mark.skipif(chrome.find_chrome() is None, reason="no headless Chrome found (set EXAMKIT_CHROME)")
CONFIG = {"voices": {"de": "fake-de", "en": "fake-en"}}
CARDS = [
    {"id": "au-de", "q": "Was heißt z. B. TCP/UDP & 5 % bei der IAM-Rolle mit AWS KMS heute?", "a": "Use SQL, e.g. 5 %.", "a_lang": "en"},
    {"id": "au-math", "q": "Was ist $\\sigma^\\vee\\cap\\mathbb Z^2$?", "a": "Ein Monoid → mit XYZ. Und mehr."},
    {"id": "au-en", "q": "Which service stores objects?", "a": "S3 <b>buckets</b>, \"really\"."},
]


def make_exam(folder, cards, **config):
    ex = folder / "ex"
    shutil.copytree(EX, ex, ignore=shutil.ignore_patterns("build", "card-ids.json"))
    exam = json.loads((ex / "exam.json").read_text(encoding="utf-8"))
    exam.update({"languages": ["de", "en"], "math": "mathjax", "say_as": {"de": {"XYZ": "X Y Z"}}, **config})
    (ex / "exam.json").write_text(json.dumps(exam), encoding="utf-8")
    write_cards(ex, cards)
    return ex


def write_cards(ex, cards):
    base = json.loads((EX / "cards" / "basics.json").read_text(encoding="utf-8"))[0]
    (ex / "cards" / "basics.json").write_text(json.dumps([{**base, **c} for c in cards]), encoding="utf-8")


class FakeVoices:
    def __init__(self):
        self.said, self.files, self.parts = [], [], {}

    def load(self, name):
        def speak(text):
            self.said.append([name, text])
            return [0.5] * 100, 1000
        return speak

    def encode(self, parts, target):
        self.files.append(target.name)
        self.parts[target.name] = parts
        target.write_bytes(b"fake")


def run_build(ex, monkeypatch, capsys):
    """Run build.py on ex with fake voices; returns (voices, page, what the build printed)."""
    fake = FakeVoices()
    monkeypatch.setattr(audio, "load_voice", fake.load)
    monkeypatch.setattr(audio, "encode", fake.encode)
    monkeypatch.setattr(audio.shutil, "which", lambda name: "/fake/ffmpeg" if name == "ffmpeg" else shutil_which(name))
    monkeypatch.setattr(sys, "argv", ["build.py", str(ex)])
    build.main()
    return fake, (ex / "build" / "index.html").read_text(encoding="utf-8"), capsys.readouterr().err


shutil_which = shutil.which


@pytest.mark.parametrize("bad", [None, {}, [], {"voices": {}}, {"voices": {"de": "../secret"}}, {"voices": {"de": "a/b"}},
                                 {"voices": {"german": "x"}}, {"voices": {"de": 1}}, {"voices": {"de": "x"}, "speed": 2}])
def test_bad_config_is_a_build_error(bad):
    assert len(audio.check_config(bad)) == 1


def test_good_config():
    assert audio.check_config(CONFIG) == []


def test_without_the_key_nothing_of_the_player_is_in_the_page(tmp_path, monkeypatch, capsys):
    ex = make_exam(tmp_path, CARDS)
    fake, page, log = run_build(ex, monkeypatch, capsys)
    assert "examkitAudio" not in page and '"audio_' not in page and "audio" not in log
    assert fake.files == [] and not (ex / "build" / "audio").exists()


def test_without_a_browser_the_build_says_so_in_one_line_and_keeps_the_old_listen_mode(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(chrome, "find_chrome", lambda paths=(): None)
    _, page, log = run_build(make_exam(tmp_path, CARDS, audio=CONFIG), monkeypatch, capsys)
    assert len([line for line in log.splitlines() if "no audio files in this page" in line]) == 1
    assert "examkitAudio" not in page and '"audio_' not in page


def test_a_missing_model_raises_noaudio(tmp_path, monkeypatch):
    monkeypatch.setenv("EXAMKIT_VOICES", str(tmp_path))
    monkeypatch.setitem(sys.modules, "sherpa_onnx", object())
    with pytest.raises(audio.NoAudio, match="no complete voice model"):
        audio.load_voice("nothing-here")


@needs_chrome
def test_only_changed_cards_get_new_files(tmp_path, monkeypatch, capsys):
    ex = make_exam(tmp_path, CARDS, audio=CONFIG)
    first, page, _ = run_build(ex, monkeypatch, capsys)
    assert len(first.files) == len(audio.PAUSES) + 2 * len(CARDS)
    assert "examkitAudio" in page
    again, same, log = run_build(ex, monkeypatch, capsys)
    assert again.files == [] and again.said == [] and "0 new" in log
    strip = lambda html: re.sub(r'"built_at": "[^"]*"', "", html)
    assert strip(page) == strip(same)

    old = {f.name for f in (ex / "build" / "audio").iterdir()}
    write_cards(ex, [CARDS[0], CARDS[1], {**CARDS[2], "a": "Simple Storage Service."}])
    changed, _, _ = run_build(ex, monkeypatch, capsys)
    assert [text for _, text in changed.said] == ["Simple Storage Service."]
    assert len({f.name for f in (ex / "build" / "audio").iterdir()} - old) == 1
    assert len(list((ex / "build" / "audio").iterdir())) == len(old)   # the file of the old answer is gone

    exam = json.loads((ex / "exam.json").read_text(encoding="utf-8"))
    exam["audio"] = {"voices": {"de": "fake-de", "en": "other-en"}}
    (ex / "exam.json").write_text(json.dumps(exam), encoding="utf-8")
    other, _, _ = run_build(ex, monkeypatch, capsys)
    # every file with an English piece, and only these: both sides of au-de and au-en
    assert len(other.files) == 4 and ["other-en", "AWS KMS"] in other.said


def strength(samples, pitch, start, end):
    """How much of this pitch (Hz) is in the samples from start to end (seconds)."""
    part = [(i / audio.RATE, samples[i]) for i in range(int(start * audio.RATE), int(end * audio.RATE))]
    return math.hypot(*(sum(x * f(2 * math.pi * pitch * t) for t, x in part) for f in (math.sin, math.cos))) / len(part)


@needs_chrome
def test_a_question_starts_with_two_notes_up_and_an_answer_with_two_notes_down(tmp_path, monkeypatch, capsys):
    made, bell = [], audio._bell
    monkeypatch.setattr(audio, "_bell", lambda notes: made.append(notes) or bell(notes))
    fake, page, _ = run_build(make_exam(tmp_path, CARDS, audio=CONFIG), monkeypatch, capsys)
    cards = json.loads(re.search(r"const FILES = (\{.*?\});", page).group(1))["cards"]
    low, high = 523.25, 783.99   # C5 and G5
    sides = [[fake.parts[file.split("/")[1]] for file in card] for card in cards.values()]
    for side, (first, second) in enumerate([(low, high), (high, low)]):
        files = [card[side] for card in sides]
        tone, rate = files[0][0]
        assert rate == audio.RATE and max(map(abs, tone)) == pytest.approx(0.2)
        assert strength(tone, first, 0, 0.15) > 5 * strength(tone, second, 0, 0.15)
        assert strength(tone, second, 0.4, 0.6) > 1.5 * strength(tone, first, 0.4, 0.6)
        assert tone[-2400:] == [0.0] * 2400   # 0.1 seconds of silence before the speech
        for parts in files:
            assert parts[0] == (tone, rate)
            assert len(parts) > 1 and all(samples[:100] == [0.5] * 100 for samples, _ in parts[1:])
    assert len(made) == 2   # once per build, not once per card


@needs_chrome
@pytest.mark.parametrize("gap", [audio.CARD_GAP, 0])
def test_the_same_text_on_both_sides_gives_two_files_with_their_own_bell(tmp_path, monkeypatch, capsys, gap):
    monkeypatch.setattr(audio, "CARD_GAP", gap)
    card = {"id": "au-same", "q": "Simple Storage Service", "a": "Simple Storage Service"}
    fake, page, _ = run_build(make_exam(tmp_path, [card], audio=CONFIG), monkeypatch, capsys)
    question, answer = json.loads(re.search(r"const FILES = (\{.*?\});", page).group(1))["cards"]["au-same"]
    assert question != answer
    for file, notes in ((question, audio.NOTES_UP), (answer, audio.NOTES_DOWN)):
        assert fake.parts[file.split("/")[1]][0] == (audio._bell(notes), audio.RATE)


@needs_chrome
def test_files_from_before_the_tones_are_made_again(tmp_path, monkeypatch, capsys):
    ex = make_exam(tmp_path, CARDS, audio=CONFIG)
    with monkeypatch.context() as old:
        old.setattr(audio, "FORMAT", 1)
        before, _, _ = run_build(ex, old, capsys)
    again, _, _ = run_build(ex, monkeypatch, capsys)
    speech = {name for name in before.files if not name.startswith("pause-")}
    assert len(again.files) == len(speech) == 2 * len(CARDS) and not speech & set(again.files)
    assert not speech & {f.name for f in (ex / "build" / "audio").iterdir()}


def test_the_gap_keeps_the_speech_and_cuts_only_the_silence():
    samples, rate = audio._with_gap([0.0] * 1000 + [0.5] * 300 + [0.0] * 1000, 1000, 0.2)
    assert rate == 1000 and samples.count(0.5) == 300
    assert samples[-200:] == [0.0] * 200 and len(samples) < 300 + 200 + 100


@needs_chrome
def test_the_page_makes_no_request_while_its_text_is_read(tmp_path):
    asked = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.path)
            self.send_error(404)

        def log_message(self, *args):
            pass

    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        text = f'<script type="application/json" id="{audio.TEXT_ID}">[]</script>'
        page = f'<!doctype html><html><head>{CHARSET}</head><body><img src="http://127.0.0.1:{server.server_port}/x">{text}</body></html>'
        assert audio._spoken(page) == [] and asked == []
        chrome.dump_dom(write(tmp_path / "open.html", page))
        assert asked == ["/x"]   # without the rule the request does arrive, so the line above proves something
        server.shutdown()


def write(f, text):
    f.write_text(text, encoding="utf-8")
    return f


@needs_chrome
@pytest.mark.parametrize("samples", [[], [0.0] * 500])
def test_a_silent_voice_gives_no_files(tmp_path, monkeypatch, capsys, samples):
    monkeypatch.setattr(FakeVoices, "load", lambda self, name: lambda text: (samples, 1000))
    fake, page, log = run_build(make_exam(tmp_path, CARDS, audio=CONFIG), monkeypatch, capsys)
    assert "no audio files in this page" in log and "fake-de" in log and "examkitAudio" not in page
    assert all(name.startswith("pause-") for name in fake.files)


@needs_chrome
def test_half_files_of_a_stopped_build_are_deleted(tmp_path, monkeypatch, capsys):
    ex = make_exam(tmp_path, CARDS, audio=CONFIG)
    folder = ex / "build" / "audio"
    folder.mkdir(parents=True)
    for name in (f"new-{'a' * 20}.m4a", "new-pause-5.m4a", "my-own.m4a"):
        (folder / name).write_bytes(b"half")
    run_build(ex, monkeypatch, capsys)
    left = {f.name for f in folder.iterdir()}
    assert not [name for name in left if name.startswith("new-")]
    assert "my-own.m4a" in left and "pause-5.m4a" in left


@needs_chrome
def test_a_folder_that_cannot_be_written_is_no_crash(tmp_path, monkeypatch, capsys):
    ex = make_exam(tmp_path, CARDS, audio=CONFIG)
    (ex / "build").mkdir()
    write(ex / "build" / "audio", "a file where the folder should be")
    _, page, log = run_build(ex, monkeypatch, capsys)
    assert "no audio files in this page" in log and "audio" in log and "examkitAudio" not in page


@needs_chrome
def test_language_without_a_voice_is_named(tmp_path, monkeypatch, capsys):
    _, page, log = run_build(make_exam(tmp_path, CARDS, audio={"voices": {"de": "fake-de"}}), monkeypatch, capsys)
    assert 'no voice for "en"' in log and "examkitAudio" not in page


@pytest.fixture
def built_page(tmp_path, monkeypatch, capsys):
    return run_build(make_exam(tmp_path, CARDS, audio=CONFIG), monkeypatch, capsys)


@needs_chrome
def test_the_files_say_what_read_aloud_says(tmp_path, built_page):
    """Press both speaker buttons of every card and compare with what the build gave to the voices."""
    fake, page, _ = built_page
    probe = GUARD + """
  const out = {};
  for(let i = 0; i < 3; i++){
    const id = document.getElementById('ans').dataset.cid;
    out[id] = [];
    for(const sel of ['#speak', '#stage [data-speak^="a:"]']){
      if(sel !== '#speak') document.getElementById('flip').click();
      __browserSaid.length = 0;
      document.querySelector(sel).click();
      out[id].push(__browserSaid.map(x => [x[0], x[2].slice(0, 2)]));
    }
    document.querySelector('#stage [data-g="2"]').click();
  }
  d.dataset.said = JSON.stringify(out);
"""
    got = smoke(tmp_path, page.replace(CHARSET, audio.OFFLINE + VOICES, 1), extra_js=probe)
    needs_speech(got)
    read_aloud = json.loads(got["said"])
    assert set(read_aloud) == {c["id"] for c in CARDS}
    for sides in read_aloud.values():
        for side in sides:
            assert side
            for text, lang in side:
                assert [f"fake-{lang}", text] in fake.said
    assert len(fake.said) == sum(len(side) for sides in read_aloud.values() for side in sides)
    texts = [text for _, text in fake.said]
    # samples, so that the test also fails if both sides lose the rules
    assert "AWS KMS" in texts and "Use sequel, e.g. 5 %." in texts
    assert "Ein Monoid, mit X Y Z." in texts and "Was ist sigma dual geschnitten mit Z hoch 2?" in texts


# Playback without sound: a file ends only when the test calls __el.finish(). Records the file names.
# __stuck plays the iPhone after a long pause: play() on the old file gives no sound, a new file plays. 'silent': no
# event says so. 'refused': the promise is rejected after the event "play".
PLAYER = """<script>
window.__plays = []; window.__handlers = {}; window.__error = null;
(() => { const clock = Date.now; let ms = 0; Date.now = () => clock() + ms; window.__later = s => { ms += s * 1000; }; })();
(() => {
  const P = HTMLMediaElement.prototype, get = (n, f) => Object.defineProperty(P, n, {get: f, configurable: true});
  const fire = (el, n) => el.dispatchEvent(new Event(n));
  let src = '', paused = true, ended = false, pos = 0, from = 0;
  Object.defineProperty(P, 'src', {get: () => src, set(v){ src = v; pos = 0; window.__stuck = ''; paused = true; ended = false; window.__error = null;
    if(!window.__noprobe && this.preload === 'metadata') setTimeout(() => window.__nofiles ? this.onerror() : this.onloadedmetadata(), 1); }});
  get('paused', () => paused); get('ended', () => ended); get('error', () => window.__error); get('readyState', () => 4);
  get('currentTime', () => paused || window.__stuck ? pos : pos + (Date.now() - from) / 1000);
  P.load = () => {};
  P.finish = function(){ paused = true; ended = true; fire(this, 'pause'); fire(this, 'ended'); };
  P.play = function(){
    window.__el = this;
    if(window.__refuse) return Promise.reject(new DOMException('no tap', 'NotAllowedError'));
    paused = false; ended = false; from = Date.now(); __plays.push(src);
    if(window.__nofiles){ setTimeout(() => { window.__error = {code: 4}; fire(this, 'error'); }, 1); return Promise.resolve(); }
    fire(this, 'play');
    if(window.__stuck === 'silent') return new Promise(() => {});
    if(window.__stuck === 'refused'){ paused = true; return Promise.reject(new DOMException('hidden', 'NotAllowedError')); }
    fire(this, 'playing');
    return window.__replaced ? Promise.reject(new DOMException('new file', 'AbortError')) : Promise.resolve();
  };
  P.pause = function(){ if(paused) return; pos = this.currentTime; paused = true; fire(this, 'pause'); };
  P.wake = function(at = pos){ window.__stuck = ''; pos = at; from = Date.now() - 300; fire(this, 'timeupdate'); };
  if(navigator.mediaSession) navigator.mediaSession.setActionHandler = (n, f) => { __handlers[n] = f; };
})();
const files = () => JSON.parse(document.documentElement.innerHTML.match(/const FILES = (\\{.*?\\});/)[1]);
const names = () => { const F = files(), m = {};   // file -> "au-de q"
  for(const [id, [q, a]] of Object.entries(F.cards)){ m[q] = id + ' q'; m[a] = id + ' a'; }
  for(const [n, f] of Object.entries(F.pause)) m[f] = 'pause ' + n;
  return __plays.map(f => m[f]); };
const el = id => document.getElementById(id);
const now = () => el('ans').dataset.cid;   // id of the card on the page
const grade = () => { if(el('flip')) el('flip').click(); document.querySelector('#stage [data-g="2"]').click(); };
const toTheEnd = () => { for(let i = 0; i < 30 && el('hoerbtn').getAttribute('aria-pressed') === 'true'; i++) __el.finish(); };
const halt = () => [el('hoerhalt').textContent, el('hoerstate').textContent];
const open = () => document.dispatchEvent(new Event('visibilitychange'));   // the learner unlocks the phone
const fast = () => { const wait = setTimeout; window.setTimeout = (f, ms, ...a) => wait(f, ms > 1000 ? ms / 10 : ms, ...a); };
const progress = () => JSON.stringify([window.examkitExport().cards, window.examkitExport().hist]);
</script>"""


def listen(tmp_path, page, steps, probe):
    """steps run 100 ms after the page has loaded, probe at 500 ms; see PLAYER for the helpers."""
    planted = "<script>setTimeout(() => { %s }, 100);</script>" % steps
    got = smoke(tmp_path, page.replace(CHARSET, audio.OFFLINE + VOICES + PLAYER, 1), extra_js=probe, planted=planted)
    assert json.loads(got["errors"]) == []
    return got


@needs_chrome
def test_all_cards_play_without_a_tap_and_change_no_progress(tmp_path, built_page):
    _, page, _ = built_page
    got = listen(tmp_path, page, "window.__before = progress(); el('hoerpause').value = '5';"
                 "el('hoerpause').dispatchEvent(new Event('change')); el('hoerbtn').click();"
                 "toTheEnd();", """
  d.dataset.names = JSON.stringify(names());
  d.dataset.same = String(window.__before === progress());
  d.dataset.pressed = el('hoerbtn').getAttribute('aria-pressed');
  d.dataset.state = el('hoerstate').textContent; d.dataset.end = T('audio_end');
  d.dataset.browser = String(__browserSaid.length);
""")
    names = json.loads(got["names"])
    assert len(names) == 3 * len(CARDS)
    for i in range(0, len(names), 3):
        card = names[i].split()[0]
        assert names[i:i + 3] == [f"{card} q", "pause 5", f"{card} a"]
    assert {n.split()[0] for n in names[::3]} == {c["id"] for c in CARDS}   # every card once
    assert got["same"] == "true" and got["browser"] == "0"
    assert got["pressed"] == "false" and got["state"] == got["end"]


@needs_chrome
def test_every_thinking_pause_of_the_page_has_a_file(tmp_path, built_page):
    _, page, _ = built_page
    got = listen(tmp_path, page, "", """
  d.dataset.choices = JSON.stringify([...el('hoerpause').options].map(o => +o.value));
  d.dataset.files = JSON.stringify(Object.keys(files().pause).map(Number));
  d.dataset.math = document.documentElement.dataset.mathjax;
""")
    assert json.loads(got["choices"]) == json.loads(got["files"]) == list(audio.PAUSES)
    assert list(audio.PAUSES) == [3, 5, 8, 10, 15, 20, 30]
    assert got["math"] == "failed"   # MathJax is blocked, so these tests need no internet


@needs_chrome
@pytest.mark.parametrize("stored,used", [(5, 5), (10, 10), (20, 20), (3, 3), (30, 30), (7, 10), ("x", 10)])
def test_a_stored_thinking_pause_is_used_and_an_unknown_one_gives_the_default(tmp_path, built_page, stored, used):
    _, page, _ = built_page
    key = json.loads((EX / "exam.json").read_text(encoding="utf-8"))["storage_key"] + "-hoer"
    value = json.dumps({"voice": False, "pause": stored})
    store = f"<script>localStorage.setItem({json.dumps(key)}, {json.dumps(value)});</script>"
    got = listen(tmp_path, page.replace(CHARSET, CHARSET + store, 1), "el('hoerbtn').click(); __el.finish();", """
  d.dataset.names = JSON.stringify(names()); d.dataset.shown = el('hoerpause').value;
""")
    assert json.loads(got["names"])[-1] == f"pause {used}" and got["shown"] == str(used)


@needs_chrome
def test_interruption_then_play_goes_on_at_the_same_card(tmp_path, built_page):
    """A phone call pauses the element from outside; the play button of the lock screen starts the same file again."""
    _, page, _ = built_page
    got = listen(tmp_path, page, """
  el('hoerbtn').click(); __el.finish(); __el.finish();   // question, thinking pause; now the answer
  __el.pause();
  window.__state = [el('hoerhalt').getAttribute('aria-pressed'), el('hoerstate').textContent === T('hoer_paused')];
  __handlers.play();
  window.__resumed = el('hoerhalt').getAttribute('aria-pressed');
  __error = {code: 2}; __el.dispatchEvent(new Event('error'));          // connection lost
  window.__failed = el('hoerstate').textContent === T('audio_failed');
  el('hoerhalt').click();
""", "d.dataset.names = JSON.stringify(names()); d.dataset.state = JSON.stringify([...__state, __resumed, __failed]);"
                 "d.dataset.halt = el('hoerhalt').getAttribute('aria-pressed');")
    names = json.loads(got["names"])
    card = names[0].split()[0]
    assert names == [f"{card} q", "pause 10", f"{card} a", f"{card} a", f"{card} a"]
    assert json.loads(got["state"]) == ["true", True, "false", True] and got["halt"] == "false"


@needs_chrome
@pytest.mark.parametrize("stuck", ["refused", "silent"])
@pytest.mark.parametrize("step", [0, 1, 2])   # question, thinking pause, answer
def test_no_sound_after_play_on_the_lock_screen_shows_resume_and_one_tap_goes_on(tmp_path, built_page, stuck, step):
    _, page, _ = built_page
    got = listen(tmp_path, page, """
  fast(); window.__before = progress();
  el('hoerbtn').click(); window.__card = now(); for(let i = 0; i < %d; i++) __el.finish();
  __el.pause(); __stuck = '%s'; __handlers.play(); open();
  setTimeout(() => {
    window.__shown = halt(); __plays.length = 0;
    el('hoerhalt').click();
    window.__tap = [names(), halt()[0], __stuck];
    toTheEnd();
    window.__rest = names().filter(n => n.endsWith(' a'));
  }, 250);
""" % (step, stuck), """
  d.dataset.shown = JSON.stringify(__shown); d.dataset.paused = JSON.stringify([T('resume'), T('hoer_paused')]);
  d.dataset.tap = JSON.stringify(__tap); d.dataset.card = __card; d.dataset.rest = JSON.stringify(__rest);
  d.dataset.same = String(__before === progress());
""")
    assert json.loads(got["shown"]) == json.loads(got["paused"])
    file = [f"{got['card']} q", "pause 10", f"{got['card']} a"][step]
    assert json.loads(got["tap"]) == [[file], "Pause", ""]
    assert sorted(json.loads(got["rest"])) == sorted(f"{c['id']} a" for c in CARDS) and got["same"] == "true"


@needs_chrome
@pytest.mark.parametrize("wait,files", [(5, 1), (30, 2)])
def test_resume_on_the_page_loads_the_file_again_only_after_a_long_pause(tmp_path, built_page, wait, files):
    """After a long pause, play() on the old file may give no sound, and nothing tells the page before the tap."""
    _, page, _ = built_page
    got = listen(tmp_path, page, """
  let sets = 0; const P = HTMLMediaElement.prototype, src = Object.getOwnPropertyDescriptor(P, 'src');
  Object.defineProperty(P, 'src', {...src, set(v){ sets++; src.set.call(this, v); }});
  el('hoerbtn').click(); __later(3); __el.pause(); __later(%d);
  el('hoerhalt').click(); window.__sets = sets;
""" % wait, "d.dataset.sets = String(__sets); d.dataset.names = JSON.stringify(names());")
    names = json.loads(got["names"])
    assert int(got["sets"]) == files and len(names) == 2 and names[0] == names[1]


@needs_chrome
@pytest.mark.parametrize("played", [0, 3])   # seconds of the question before the pause
def test_a_play_without_sound_does_not_make_a_long_pause_short(tmp_path, built_page, played):
    """Play and pause on the lock screen without sound, then "Resume" on the page a moment later: one tap is enough."""
    _, page, _ = built_page
    got = listen(tmp_path, page, """
  el('hoerbtn').click(); __later(%d); __el.pause(); __later(30);
  __stuck = 'silent'; __handlers.play(); __later(1); __handlers.pause(); __later(2);
  open(); el('hoerhalt').click();
  window.__got = [__stuck, halt()[0], __el.paused];
""" % played, "d.dataset.got = JSON.stringify(__got); d.dataset.names = JSON.stringify(names());")
    assert json.loads(got["got"]) == ["", "Pause", False]
    assert len(set(json.loads(got["names"]))) == 1   # the same question again


@needs_chrome
@pytest.mark.parametrize("before", ["", "__el.pause(); __replaced = true; __handlers.play();"])   # AbortError is no failure
def test_a_running_round_goes_on_when_the_page_becomes_visible(tmp_path, built_page, before):
    _, page, _ = built_page
    got = listen(tmp_path, page, """
  fast(); el('hoerbtn').click(); %s __plays.length = 0; open();
  setTimeout(() => { window.__got = [halt()[0], __el.paused, __plays.length]; }, 250);
""" % before, "d.dataset.got = JSON.stringify(__got);")
    assert json.loads(got["got"]) == ["Pause", False, 0]


@needs_chrome
def test_a_slow_file_that_plays_after_all_goes_on_without_a_tap(tmp_path, built_page):
    _, page, _ = built_page
    got = listen(tmp_path, page, """
  fast(); el('hoerbtn').click(); __stuck = 'silent'; __plays.length = 0;
  setTimeout(() => {
    window.__got = [halt()[0] === T('resume'), __el.paused];
    __el.wake(); __got.push(halt()[0], halt()[1] === T('hoer_q'), __plays.length);
    __el.finish(); __got.push(names().pop());
  }, 250);
""", "d.dataset.got = JSON.stringify(__got);")
    assert json.loads(got["got"]) == [True, False, "Pause", True, 0, "pause 10"]


@needs_chrome
def test_sound_from_an_earlier_position_also_ends_the_silent_state(tmp_path, built_page):
    _, page, _ = built_page
    got = listen(tmp_path, page, """
  fast(); el('hoerbtn').click(); __later(5); __el.pause(); __stuck = 'silent'; __handlers.play();
  setTimeout(() => {
    window.__got = [halt()[0] === T('resume')];
    __el.wake(0); __got.push(halt()[0]);
  }, 250);
""", "d.dataset.got = JSON.stringify(__got);")
    assert json.loads(got["got"]) == [True, "Pause"]


@needs_chrome
@pytest.mark.parametrize("width", [320, 390])
def test_back_pause_and_next_stay_in_one_row_on_a_phone(tmp_path, built_page, width):
    """An iframe gives the page the width of a phone: headless Chrome does not make a window this narrow."""
    _, page, _ = built_page
    measure = """<script>setTimeout(() => {
  const boxes = () => ['hoerprev', 'hoerhalt', 'hoernext'].map(id => { const b = el(id).getBoundingClientRect();
    return [b.left, b.top, b.width, b.height].map(Math.round); });
  el('hoerbtn').click(); const a = boxes();
  el('hoerhalt').focus(); el('hoerhalt').click();
  parent.postMessage({a, b: boxes(), label: halt()[0], focus: document.activeElement.id,
    wide: document.documentElement.scrollWidth, stop: el('hoerbtn').getBoundingClientRect().top}, '*');
}, 100);</script>"""
    (tmp_path / "page.html").write_text(
        page.replace(CHARSET, CHARSET + audio.OFFLINE + VOICES + PLAYER, 1) + measure, encoding="utf-8")
    got = smoke(tmp_path, CHARSET + "<script>onmessage = e => { window.__got = e.data; };</script>"
                f'<iframe src="page.html" width="{width}" height="800"></iframe>', "d.dataset.got = JSON.stringify(__got);")
    got = json.loads(got["got"])
    a = got["a"]
    assert len({b[1] for b in a}) == 1 and a[0][0] < a[1][0] < a[2][0] and a[0][1] > got["stop"]
    assert all(b[2] >= 44 and b[3] >= 44 for b in a)
    assert got["a"] == got["b"] and got["label"] != "Pause" and got["focus"] == "hoerhalt"
    assert got["wide"] <= width


@needs_chrome
def test_next_back_and_a_grade_while_listening(tmp_path, built_page):
    """A card whose question only started is not heard: it comes again after the grade of the card before it."""
    _, page, _ = built_page
    got = listen(tmp_path, page, """
  el('hoerbtn').click();
  __handlers.nexttrack(); __handlers.previoustrack();
  __el.finish(); __el.finish();
  grade();
  toTheEnd();
""", """
  d.dataset.names = JSON.stringify(names().filter(n => !n.startsWith('pause')));
  d.dataset.graded = JSON.stringify(Object.keys(window.examkitExport().cards));
  d.dataset.end = String(el('hoerstate').textContent === T('audio_end'));
""")
    names = json.loads(got["names"])
    first, second, third = names[0].split()[0], names[1].split()[0], names[-1].split()[0]
    assert names == [f"{first} q", f"{second} q", f"{first} q", f"{first} a",
                     f"{second} q", f"{second} a", f"{third} q", f"{third} a"]
    assert len({first, second, third}) == 3
    assert json.loads(got["graded"]) == [first] and got["end"] == "true"


@needs_chrome
def test_a_new_filter_during_a_question_loses_no_card(tmp_path, built_page):
    _, page, _ = built_page
    got = listen(tmp_path, page, """
  el('hoerbtn').click(); __el.finish(); __el.finish(); __el.finish();   // first card heard, second question plays
  document.querySelector('[data-deck="alle"]').click();
  toTheEnd();
""", """
  d.dataset.answers = JSON.stringify(names().filter(n => n.endsWith(' a')));
  d.dataset.end = String(el('hoerstate').textContent === T('audio_end'));
""")
    assert sorted(json.loads(got["answers"])) == sorted(f"{c['id']} a" for c in CARDS) and got["end"] == "true"


@needs_chrome
@pytest.mark.parametrize("move", ["grade();", "el('skip').click();"])
@pytest.mark.parametrize("start", ["__el.play();", "el('hoerhalt').click();"])   # the system, the learner
def test_after_a_grade_while_paused_the_card_on_the_page_plays(tmp_path, built_page, move, start):
    """The old file is still in the player. If it went on, its end would show the answer of the wrong card."""
    _, page, _ = built_page
    got = listen(tmp_path, page, """
  el('hoerbtn').click(); __el.pause();
  const old = now(); %s
  __plays.length = 0;
  window.__card = now(); %s
  window.__last = names().pop();
  __el.finish(); window.__then = names().pop();
  window.__open = [!el('flip'), now() === __card];
  toTheEnd();
  window.__again = names().includes(old + ' a');
""" % (move, start), "d.dataset.got = JSON.stringify([__last === __card + ' q', __then, ...__open, __again]);")
    # the last value: the card that was graded or postponed does not come again in this round
    assert json.loads(got["got"]) == [True, "pause 10", False, True, False]


@needs_chrome
def test_next_after_a_grade_while_paused_skips_the_card_on_the_page(tmp_path, built_page):
    _, page, _ = built_page
    got = listen(tmp_path, page, """
  el('hoerbtn').click(); el('hoernext').click(); el('hoerprev').click();
  __el.pause(); grade();
  const shown = now(); el('hoernext').click();
  window.__got = [shown !== now(), names().pop() === now() + ' q'];
""", "d.dataset.got = JSON.stringify(__got);")
    assert json.loads(got["got"]) == [True, True]


@needs_chrome
def test_the_speaker_button_and_the_files_never_sound_together(tmp_path, built_page):
    _, page, _ = built_page
    got = listen(tmp_path, page, """
  const reading = () => el('speak').getAttribute('aria-pressed');
  el('hoerbtn').click(); el('speak').click();
  window.__got = [__el.paused, el('hoerhalt').getAttribute('aria-pressed'), reading()];
  el('hoerhalt').click();
  __got.push(__el.paused, reading());
""", GUARD + "d.dataset.got = JSON.stringify(__got);")
    needs_speech(got)
    assert json.loads(got["got"]) == [True, "true", "true", False, "false"]


@needs_chrome
def test_when_the_browser_refuses_to_play_the_page_says_pause(tmp_path, built_page):
    _, page, _ = built_page
    got = listen(tmp_path, page, "window.__refuse = true; el('hoerbtn').click();", """
  d.dataset.got = JSON.stringify([el('hoerhalt').getAttribute('aria-pressed'), el('hoerstate').textContent === T('hoer_paused')]);
""")
    assert json.loads(got["got"]) == ["true", True]


@needs_chrome
def test_the_screen_may_go_off_only_with_the_files(tmp_path, built_page):
    _, page, _ = built_page
    got = listen(tmp_path, page, """
  window.__locks = 0;
  Object.defineProperty(navigator, 'wakeLock', {configurable: true, value: {request: async () => {
    __locks++; return {addEventListener(){}, release: async () => {}}; }}});
  const help = () => [...document.querySelectorAll('details.help p')].filter(p => !p.hidden).map(p => p.textContent);
  const check = () => { document.dispatchEvent(new Event('visibilitychange')); el('morebtn').click();
    const h = help(); document.querySelector('#moresheet [data-close]').click();
    return [__locks > 0, h.includes(T('audio_help')), h.includes(T('foot_listen'))]; };
  el('hoerbtn').click(); window.__files = check();
  window.SpeechRecognition || (window.webkitSpeechRecognition = function(){});
  el('hoervoice').click(); window.__voice = check();
""", "d.dataset.files = JSON.stringify(__files); d.dataset.voice = JSON.stringify(__voice);")
    assert json.loads(got["files"]) == [False, True, False]
    assert json.loads(got["voice"]) == [True, False, True]


@needs_chrome
def test_after_listening_a_card_heard_before_the_last_three_may_come_again(tmp_path, monkeypatch, capsys):
    """The round leaves out all heard cards. Without listen mode, a card that was heard earlier may come again."""
    # cards of the same priority come in random order; here "terms" always comes before "signals"
    cards = [{"id": f"au-{i}", "q": f"Question {i}?", "a": "Yes.", "deck": deck, "p": p, "covers": []}
             for i, (deck, p) in enumerate([("terms", 1)] * 4 + [("signals", 3)] * 2)]
    _, page, _ = run_build(make_exam(tmp_path, cards, audio=CONFIG), monkeypatch, capsys)
    got = listen(tmp_path, page, """
  const chip = () => document.querySelector('[data-deck="signals"]').click(), order = [];
  const skip = () => { order.push(now()); __handlers.nexttrack(); };
  chip(); el('hoerbtn').click(); skip();
  chip(); skip(); skip(); skip();   // all decks again
  order.push(now()); window.__order = order;
  el('hoerbtn').click(); grade();
""", "d.dataset.order = JSON.stringify(__order); d.dataset.next = now();")
    order = json.loads(got["order"])
    assert order[0] in ("au-4", "au-5") and sorted(order[1:]) == ["au-0", "au-1", "au-2", "au-3"]
    assert got["next"] == order[1]


@needs_chrome
def test_a_half_written_note_stops_the_next_card(tmp_path, built_page):
    _, page, _ = built_page
    got = listen(tmp_path, page, """
  el('hoerbtn').click(); __el.finish(); __el.finish();
  el('rep').value = 'wrong answer'; __el.finish();
""", "d.dataset.names = JSON.stringify(names()); d.dataset.note = el('rep').value;")
    assert len(json.loads(got["names"])) == 3 and got["note"] == "wrong answer"


@needs_chrome
@pytest.mark.parametrize("early,tap", [
    ("window.__nofiles = true;", ""),                            # the page knows before the tap
    ("window.__nofiles = true; window.__noprobe = true;", ""),   # the page learns it from the first file
    ("", "el('hoervoice').click();")])
def test_old_listen_mode_without_the_files_and_with_answers_by_voice(tmp_path, built_page, early, tap):
    _, page, _ = built_page
    page = page.replace("</title>", "</title><script>window.SpeechRecognition = function(){}; %s</script>" % early, 1)
    got = listen(tmp_path, page, tap + " el('hoerbtn').click();",
                 "d.dataset.browser = String(__browserSaid.length); d.dataset.prev = String(el('hoerprev').hidden);"
                 "d.dataset.on = el('hoerbtn').getAttribute('aria-pressed');")
    needs_speech(got)
    assert int(got["browser"]) > 0 and got["prev"] == "true" and got["on"] == "true"


def test_serve_answers_byte_ranges(tmp_path):
    (tmp_path / "a.m4a").write_bytes(b"0123456789")
    handler = functools.partial(serve.Handler, directory=str(tmp_path))
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}/a.m4a"

        def get(wanted=None):
            with urllib.request.urlopen(urllib.request.Request(url, headers={"Range": wanted} if wanted else {})) as r:
                return r.status, r.headers.get("Content-Range"), r.read()
        assert get() == (200, None, b"0123456789")
        assert get("bytes=0-1") == (206, "bytes 0-1/10", b"01")
        assert get("bytes=7-") == (206, "bytes 7-9/10", b"789")
        assert get("bytes=-2") == (206, "bytes 8-9/10", b"89")
        with pytest.raises(urllib.error.HTTPError, match="416"):
            get("bytes=10-")
        server.shutdown()


@pytest.mark.parametrize("address,says", [("192.0.2.7", "public Wi-Fi"), (serve.NO_NETWORK, "no phone can reach")])
def test_serve_listens_on_one_address_and_says_who_can_open_it(tmp_path, monkeypatch, capsys, address, says):
    (tmp_path / "build").mkdir()
    write(tmp_path / "build" / "index.html", "page")
    used = []

    class Server(http.server.ThreadingHTTPServer):
        def __init__(self, wanted, handler):
            used.append(wanted[0])
            super().__init__(("127.0.0.1", 0), handler)   # the test computer does not have the other address

        def serve_forever(self):
            pass

    monkeypatch.setattr(serve.http.server, "ThreadingHTTPServer", Server)
    monkeypatch.setattr(serve, "own_address", lambda: address)
    monkeypatch.setattr(sys, "argv", ["serve.py", str(tmp_path), "--port", "0"])
    serve.main()
    out = capsys.readouterr().out
    assert used == [address] and f"http://{address}:" in out
    assert [text for text in ("public Wi-Fi", "no phone can reach") if text in out] == [says]


def test_serve_knows_the_audio_type():
    assert serve.Handler.extensions_map[".m4a"] == "audio/mp4"
