"""Read-aloud buttons in a real headless browser: browser-voice ranking and the viewer's pick, the solution button,
and the Claude voice (tts capability) with a fake runtime: used when offered, stop on a second press, never replaced
by the browser voice once the viewer switched it off, browser voice as fallback when the service fails.
The page's functions are private, so every check goes through the DOM. Skipped when no Chrome is found."""
import json

import pytest

from .test_smoke import CHARSET, built, chrome, smoke  # noqa: F401  (built is a fixture)

pytestmark = pytest.mark.skipif(chrome.find_chrome() is None, reason="no headless Chrome found (set EXAMKIT_CHROME)")

# Fake browser voices (planted before the page script) and a recorder for browser speech: [text, voice name, lang]
VOICES = """<script>
window.__browserSaid = [];
if(window.speechSynthesis){
  const mk = (name, lang, uri) => ({name, lang, voiceURI: uri, localService: true, default: false});
  const list = [
    mk('Bad News', 'en-US', 'com.apple.speech.synthesis.voice.BadNews'),
    mk('Samantha', 'en-US', 'com.apple.voice.compact.en-US.Samantha'),
    mk('Eddy (English (US))', 'en-US', 'com.apple.eloquence.en-US.Eddy'),
    mk('Zoe (Enhanced)', 'en-US', 'com.apple.voice.enhanced.en-US.Zoe'),
    mk('Ava (Premium)', 'en-US', 'com.apple.voice.premium.en-US.Ava'),
    mk('Anna', 'de-DE', 'com.apple.voice.compact.de-DE.Anna'),
  ];
  speechSynthesis.getVoices = () => list;
  // a real utterance refuses a fake voice, so the utterance is faked too
  window.SpeechSynthesisUtterance = function(text){ this.text = text; };
  speechSynthesis.speak = u => { __browserSaid.push([u.text, u.voice ? u.voice.name : '', u.lang]);
                                 setTimeout(() => u.onend && u.onend(), 5); };
}
</script>"""
UI = "const UIS = JSON.parse(document.getElementById('ui').textContent);"


def fake_tts(speak_js):
    """window.claude whose only capability is tts; speak_js is the body of speak(lines, opts)."""
    return ("<script>window.__said = []; window.__stops = 0;"
            "window.claude = {use: async n => n === 'tts' ? {"
            f"speak: (lines, opts) => {{ __said.push([lines, opts]); {speak_js} }},"
            "stop: async () => { __stops++; }} : null};</script>")


def page(html, *planted):
    return html.replace(CHARSET, CHARSET + "".join(planted), 1)


def needs_speech(got):
    if got.get("nospeech"):
        pytest.skip("headless Chrome has no speechSynthesis")


GUARD = "if(!window.speechSynthesis){ d.dataset.nospeech = 'yes'; }\n"


def test_chooser_ranks_premium_first_and_hides_novelty_voices(tmp_path, built):
    html, _ = built
    probe = GUARD + UI + """
  // example/exam.json has only "en": one row
  d.dataset.rows = String(document.querySelectorAll('#voicelist select').length);
  d.dataset.hidden = String(document.getElementById('voices').hidden);
  const opts = [...document.querySelectorAll('#voicelist select[data-vlang=en] option')].map(o => o.textContent);
  d.dataset.opts = JSON.stringify(opts);
"""
    got = smoke(tmp_path, page(html, VOICES), extra_js=probe)
    needs_speech(got)
    opts = json.loads(got["opts"])
    assert got["rows"] == "1" and got["hidden"] == "false", got
    assert "Ava (Premium)" in opts[0], opts   # "Automatic (Ava (Premium))"
    assert [o.split(" (en-US)")[0] for o in opts[1:]] == ["Ava (Premium)", "Zoe (Enhanced)", "Samantha"], opts   # novelty voices hidden
    assert json.loads(got["errors"]) == []


def test_question_read_with_best_voice_then_with_the_pick(tmp_path, built):
    """Without a pick the premium voice reads; after picking Samantha she reads. The pick goes to <key>-stimme only."""
    html, _ = built
    probe = GUARD + """
  const keys = () => JSON.stringify(Object.keys(localStorage).filter(k => !k.endsWith('-stimme')).sort().map(k => [k, localStorage.getItem(k)]));
  document.getElementById('speak').click();
  const first = __browserSaid.map(x => x[1]);
  const before = keys();
  const sel = document.querySelector('#voicelist select[data-vlang=en]');
  sel.value = 'com.apple.voice.compact.en-US.Samantha'; sel.dispatchEvent(new Event('change', {bubbles: true}));
  __browserSaid.length = 0;
  document.getElementById('speak').click();   // second press on the same button stops ...
  document.getElementById('speak').click();   // ... a third reads again
  d.dataset.first = JSON.stringify(first);
  d.dataset.second = JSON.stringify(__browserSaid.map(x => x[1]));
  d.dataset.same = String(before === keys());
  d.dataset.stored = localStorage.getItem('examkit-example-v1-stimme') || '';
"""
    got = smoke(tmp_path, page(html, VOICES), extra_js=probe)
    needs_speech(got)
    assert json.loads(got["first"]) and set(json.loads(got["first"])) == {"Ava (Premium)"}, got
    assert json.loads(got["second"]) and set(json.loads(got["second"])) == {"Samantha"}, got
    assert got["same"] == "true", got
    assert json.loads(got["stored"]) == {"en": "com.apple.voice.compact.en-US.Samantha"}, got


def test_solution_button_on_the_back_reads_only_the_answer(tmp_path, built):
    html, _ = built
    probe = GUARD + UI + """
  document.getElementById('flip').click();
  const b = document.querySelector('#stage [data-speak^="a:"]');
  d.dataset.label = b ? b.textContent : '';
  d.dataset.want = UIS.speak_answer;
  if(b) b.click();
  d.dataset.said = JSON.stringify(__browserSaid.map(x => x[0]));
  d.dataset.answer = document.querySelector('#stage .solution .a').textContent;
"""
    got = smoke(tmp_path, page(html, VOICES), extra_js=probe)
    needs_speech(got)
    assert got["label"] == got["want"] and got["want"], got
    assert " ".join(json.loads(got["said"])) == " ".join(got["answer"].split()), got
    assert json.loads(got["errors"]) == []


CLICK_SPEAK = "<script>setTimeout(() => document.getElementById('speak').click(), 150);</script>"


def test_claude_voice_used_and_second_press_stops(tmp_path, built):
    html, _ = built
    planted = ("<script>setTimeout(() => { document.getElementById('speak').click();"
               " window.__mid = document.getElementById('speak').textContent; }, 150);"
               "setTimeout(() => document.getElementById('speak').click(), 250);</script>")
    probe = UI + """
  d.dataset.said = JSON.stringify(__said);
  d.dataset.mid = window.__mid || '';
  d.dataset.stopword = UIS.speak_stop;
  d.dataset.end = document.getElementById('speak').textContent;
  d.dataset.speakword = UIS.speak;
  d.dataset.stops = String(__stops);
  d.dataset.browser = JSON.stringify(__browserSaid);
  d.dataset.q = document.querySelector('#stage .q').textContent;
"""
    got = smoke(tmp_path, page(html, VOICES, fake_tts("return new Promise(() => {});")), extra_js=probe, planted=planted)
    said = json.loads(got["said"])
    assert len(said) == 1 and said[0][1] == {"language": "en"}, got
    assert " ".join(x["text"] for x in said[0][0]) == " ".join(got["q"].split()), got
    assert got["mid"] == got["stopword"] and got["end"] == got["speakword"], got
    assert got["stops"] == "1" and json.loads(got["browser"]) == [], got
    assert json.loads(got["errors"]) == []


def test_switched_off_claude_voice_is_never_replaced_by_the_browser_voice(tmp_path, built):
    html, _ = built
    probe = UI + """
  d.dataset.state = document.getElementById('aistate').textContent;
  d.dataset.want = UIS.tts_off;
  d.dataset.browser = JSON.stringify(__browserSaid);
  d.dataset.label = document.getElementById('speak').textContent;
  d.dataset.speakword = UIS.speak;
"""
    tts = fake_tts("return Promise.reject({code: 'not_granted', message: 'off'});")
    got = smoke(tmp_path, page(html, VOICES, tts), extra_js=probe, planted=CLICK_SPEAK)
    assert got["state"] == got["want"] and got["want"], got
    assert json.loads(got["browser"]) == [], got
    assert got["label"] == got["speakword"], got


def test_failing_claude_voice_falls_back_to_the_browser_voice(tmp_path, built):
    html, _ = built
    probe = GUARD + UI + """
  d.dataset.state = document.getElementById('aistate').textContent;
  d.dataset.want = UIS.tts_fallback;
  d.dataset.browser = JSON.stringify(__browserSaid.map(x => x[0]));
  d.dataset.q = document.querySelector('#stage .q').textContent;
"""
    tts = fake_tts("return Promise.reject({code: 'upstream_error', message: 'down'});")
    got = smoke(tmp_path, page(html, VOICES, tts), extra_js=probe, planted=CLICK_SPEAK)
    needs_speech(got)
    assert got["state"] == got["want"], got
    assert " ".join(json.loads(got["browser"])) == " ".join(got["q"].split()), got
