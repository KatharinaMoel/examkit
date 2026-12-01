"""Read-aloud buttons in a real headless browser: browser-voice ranking and the viewer's pick, the solution button,
and the Claude voice (tts capability) with a fake runtime: used when offered, stop on a second press, never replaced
by the browser voice once the viewer switched it off, browser voice as fallback when the service fails.
The page's functions are private, so every check goes through the DOM. Skipped when no Chrome is found."""
import json
import pathlib
import re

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
    mk('Wobbly', 'en-US', 'com.apple.speech.synthesis.voice.Wobbly'),
    mk('Glocken', 'en-US', 'com.apple.speech.synthesis.voice.Bells'),   // localised effect voice (iOS German UI)
    mk('Nicky', 'en-US', 'com.apple.voice.super-compact.en-US.Nicky'),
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
    assert [o.split(" (en-US)")[0] for o in opts[1:]] == ["Ava (Premium)", "Zoe (Enhanced)", "Samantha", "Nicky"], opts   # effect voices hidden, also by voiceURI; super-compact last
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
  const b = document.querySelector('#stage .solution .sol-head [data-speak^="a:"]');
  d.dataset.label = b ? b.getAttribute('aria-label') : '';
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
               " window.__mid = document.getElementById('speak').getAttribute('aria-label'); }, 150);"
               "setTimeout(() => document.getElementById('speak').click(), 250);</script>")
    probe = UI + """
  d.dataset.said = JSON.stringify(__said);
  d.dataset.mid = window.__mid || '';
  d.dataset.stopword = UIS.speak_stop;
  d.dataset.end = document.getElementById('speak').getAttribute('aria-label');
  d.dataset.speakword = UIS.speak;
  d.dataset.stops = String(__stops);
  d.dataset.browser = JSON.stringify(__browserSaid);
  d.dataset.q = document.querySelector('#stage .q').textContent;
"""
    got = smoke(tmp_path, page(html, VOICES, fake_tts("return new Promise(() => {});")), extra_js=probe, planted=planted)
    said = json.loads(got["said"])
    assert len(said) == 1 and said[0][1] == {"language": "en"}, got
    assert " ".join(x["text"] for x in said[0][0]) == " ".join(got["q"].split()), got
    assert {x.get("language") for x in said[0][0]} == {"en"}, got   # language on every line, not only on the call
    assert got["mid"] == got["stopword"] and got["end"] == got["speakword"], got
    assert got["stops"] == "1" and json.loads(got["browser"]) == [], got
    assert json.loads(got["errors"]) == []


def test_switched_off_claude_voice_is_never_replaced_by_the_browser_voice(tmp_path, built):
    html, _ = built
    probe = UI + """
  d.dataset.state = document.getElementById('aistate').textContent;
  d.dataset.want = UIS.tts_off;
  d.dataset.browser = JSON.stringify(__browserSaid);
  d.dataset.label = document.getElementById('speak').getAttribute('aria-label');
  d.dataset.speakword = UIS.speak;
  d.dataset.disabled = String(document.getElementById('speak').disabled);
"""
    tts = fake_tts("return Promise.reject({code: 'not_granted', message: 'off'});")
    got = smoke(tmp_path, page(html, VOICES, tts), extra_js=probe, planted=CLICK_SPEAK)
    assert got["state"] == got["want"] and got["want"], got
    assert json.loads(got["browser"]) == [], got
    assert got["label"] == got["speakword"], got
    assert got["disabled"] == "true", got   # nothing left to read with: the speaker is greyed out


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


def test_speaker_icons_sit_top_right_and_the_text_buttons_are_gone(tmp_path, built):
    """Question: speaker as the last item of the card head; solution: in the head row of the solution box.
    History and "last graded" share the solution markup but get no speaker; the chooser sits in the More sheet."""
    html, _ = built
    probe = UI + """
  const q = document.getElementById('speak'), head = document.querySelector('#stage .card-head');
  d.dataset.qhead = String(!!q && q.parentElement === head && head.lastElementChild === q);
  d.dataset.qlabel = q ? q.getAttribute('aria-label') : '';
  d.dataset.want = UIS.speak;
  d.dataset.textbtns = String(document.querySelectorAll('#stage .btn[data-speak]').length);
  d.dataset.skip = String(!!document.getElementById('skip'));
  d.dataset.foot = String(!!document.getElementById('voices').closest('#moresheet'));
  document.getElementById('flip').click();
  d.dataset.ahead = String(document.querySelectorAll('#stage .solution .sol-head [data-speak^="a:"]').length);
  d.dataset.badges = String(document.querySelectorAll('#stage .spk .lng').length);
  document.querySelector('#stage [data-g="2"]').click();
  document.getElementById('histbtn').click();
  d.dataset.prev = String(document.querySelectorAll('#stage .prev').length);
  d.dataset.shared = String(document.querySelectorAll('#stage .prev [data-speak], #hist [data-speak]').length);
  d.dataset.hist = String(document.querySelectorAll('#hist .solution').length);
"""
    got = smoke(tmp_path, page(html, VOICES), extra_js=probe)
    assert got["qhead"] == "true" and got["qlabel"] == got["want"], got
    assert got["textbtns"] == "0" and got["skip"] == "true" and got["foot"] == "true", got
    assert got["ahead"] == "1" and got["badges"] == "0", got
    assert got["prev"] == "1" and int(got["hist"]) >= 1 and got["shared"] == "0", got
    assert json.loads(got["errors"]) == []


# A bilingual exam with the German page UI: the example page with its config, UI strings and cards swapped
UI_DE = json.loads((pathlib.Path(__file__).resolve().parents[1] / "engine" / "template" / "ui.de.json").read_text(encoding="utf-8"))


def patch_json(html, sid, fn):
    m = re.search(r'(<script id="%s" type="application/json">)(.*?)(</script>)' % sid, html, re.S)
    data = fn(json.loads(m.group(2)))
    return html[:m.start(2)] + json.dumps(data, ensure_ascii=False).replace("</", "<\\/") + html[m.end(2):]


def bilingual(html, cards, *cards_over, say_as=None):
    base = dict(cards[0])
    new = [dict(base, id=f"bi-{i}", **o) for i, o in enumerate(cards_over)]

    def cfg(c):
        c = dict(c, languages=["de", "en"], ui_language="de")
        if say_as is not None:
            c["say_as"] = say_as
        return c
    html = patch_json(html, "config", cfg)
    html = patch_json(html, "ui", lambda u: dict(u, **UI_DE))
    return patch_json(html, "cards", lambda _: new)


READ_BOTH = GUARD + UI + """
  document.getElementById('speak').click();
  d.dataset.q = JSON.stringify(__browserSaid.map(x => x[2]));
  d.dataset.qbadge = document.querySelector('#speak .lng') ? document.querySelector('#speak .lng').textContent : '';
  __browserSaid.length = 0;
  document.getElementById('flip').click();
  const a = document.querySelector('#stage [data-speak^="a:"]');
  d.dataset.abadge = a.querySelector('.lng') ? a.querySelector('.lng').textContent : '';
  d.dataset.alabel = a.getAttribute('aria-label');
  a.click();
  d.dataset.a = JSON.stringify(__browserSaid.map(x => x[2]));
"""


@pytest.mark.parametrize("a_lang,want_a,badge", [(None, "de-DE", ""), ("en", "en-US", "EN")])
def test_one_language_per_card_and_a_lang_for_the_solution(tmp_path, built, a_lang, want_a, badge):
    """A German question over a list of English terms: without a_lang the whole card is read in German (no switch
    between question and solution); with a_lang the solution switches and its speaker says so."""
    html, cards = built
    card = {"q": "Welche Strategie ist gemeint, wenn die Anwendung unverändert umzieht?", "a": "Rehost, lift and shift."}
    if a_lang:
        card["a_lang"] = a_lang
    got = smoke(tmp_path, page(bilingual(html, cards, card), VOICES), extra_js=READ_BOTH)
    needs_speech(got)
    assert set(json.loads(got["q"])) == {"de-DE"} and got["qbadge"] == "", got
    assert json.loads(got["a"]) and set(json.loads(got["a"])) == {want_a}, got
    assert got["abadge"] == badge, got
    assert ("Englisch" in got["alabel"]) == bool(a_lang), got
    assert json.loads(got["errors"]) == []


def test_reading_rewrites_german_text_and_leaves_the_screen_alone(tmp_path, built):
    """German: abbreviations spelled out, slash between words as "oder", & and % in words, the exam's say_as
    table on whole words (IAM-Rolle yes, IAMX no); links and the English solution are read as written."""
    html, cards = built
    card = {"q": "Was gilt z. B. für TCP/UDP & 5 % bzw. die IAM-Rolle, IAMX und https://docs.aws.amazon.com/a/b?",
            "a": "Use TCP/UDP & IAM, e.g. 5 %.", "a_lang": "en"}
    probe = READ_BOTH.replace("d.dataset.q = JSON.stringify(__browserSaid.map(x => x[2]));",
                              "d.dataset.q = JSON.stringify(__browserSaid.map(x => x[0]));"
                              " d.dataset.screen = document.querySelector('#stage .q').textContent;"
                              ).replace("d.dataset.a = JSON.stringify(__browserSaid.map(x => x[2]));",
                                        "d.dataset.a = JSON.stringify(__browserSaid.map(x => x[0]));")
    got = smoke(tmp_path, page(bilingual(html, cards, card, say_as={"de": {"IAM": "I A M"}}), VOICES), extra_js=probe)
    needs_speech(got)
    assert " ".join(json.loads(got["q"])) == ("Was gilt zum Beispiel für TCP oder UDP und 5 Prozent beziehungsweise"
                                             " die I A M-Rolle, IAMX und https://docs.aws.amazon.com/a/b?"), got
    assert got["screen"] == card["q"], got
    assert " ".join(json.loads(got["a"])) == "Use TCP/UDP & IAM, e.g. 5 %.", got


def test_whole_sentences_are_read_one_by_one_and_long_ones_cut(tmp_path, built):
    html, cards = built
    long = "Ein langer Satz mit vielen Teilen, " * 12 + "und einem Ende."
    card = {"q": "Eins ist kurz. Zwei auch. " + long, "a": "Ja."}
    probe = GUARD + """
  document.getElementById('speak').click();
  d.dataset.said = JSON.stringify(__browserSaid.map(x => x[0]));
"""
    got = smoke(tmp_path, page(bilingual(html, cards, card), VOICES), extra_js=probe)
    needs_speech(got)
    said = json.loads(got["said"])
    assert said[:2] == ["Eins ist kurz.", "Zwei auch."], said
    assert len(said) > 3 and all(len(s) <= 281 for s in said), said
    assert " ".join(said[2:]) == " ".join(long.split()), said


def test_switched_off_voice_also_silences_listening_mode_and_the_sample(tmp_path, built):
    html, _ = built
    planted = CLICK_SPEAK + ("<script>setTimeout(() => { document.getElementById('hoerbtn').click();"
                             " const p = document.querySelector('[data-vtry]'); if(p) p.click();"
                             " window.__probe = !!p; }, 300);</script>")
    probe = UI + """
  d.dataset.browser = JSON.stringify(__browserSaid);
  d.dataset.hoer = document.getElementById('hoerstate').textContent;
  d.dataset.want = UIS.tts_off;
  d.dataset.pressed = document.getElementById('hoerbtn').getAttribute('aria-pressed');
  d.dataset.tried = String(!!window.__probe);
"""
    tts = fake_tts("return Promise.reject({code: 'not_granted', message: 'off'});")
    got = smoke(tmp_path, page(html, VOICES, tts), extra_js=probe, planted=planted)
    assert json.loads(got["browser"]) == [], got
    assert got["hoer"] == got["want"] and got["pressed"] == "false", got
    assert got["tried"] == "true", got   # the sample button was there and pressed


BASIC = VOICES.replace("mk('Zoe (Enhanced)'", "// mk('Zoe (Enhanced)'").replace("mk('Ava (Premium)'", "// mk('Ava (Premium)'")


@pytest.mark.parametrize("voices,hint", [(VOICES, False), (BASIC, True)])
def test_hint_to_download_a_better_voice_only_when_the_best_is_basic(tmp_path, built, voices, hint):
    html, _ = built
    probe = GUARD + "d.dataset.hint = String(!!document.querySelector('#voicelist .vhint'));"
    got = smoke(tmp_path, page(html, voices), extra_js=probe)
    needs_speech(got)
    assert got["hint"] == str(hint).lower(), got


PIECES = GUARD + """
  document.getElementById('speak').click();
  d.dataset.q = JSON.stringify(__browserSaid.map(x => [x[0], x[2]]));
  __browserSaid.length = 0;
  document.getElementById('flip').click();
  document.querySelector('#stage [data-speak^="a:"]').click();
  d.dataset.a = JSON.stringify(__browserSaid.map(x => [x[0], x[2]]));
"""
MIXED = "Mit AWS KMS und der IAM-Rolle, VPN, KI und S3 Glacier: Ab jetzt APIs in FSx, SQL."


def test_acronyms_in_german_text_are_read_by_the_english_voice(tmp_path, built):
    """Each acronym run becomes an English piece ("AWS KMS" is one), the hyphen of IAM-Rolle is dropped, the
    exceptions (VPN, KI) and short words (Ab) stay German, SQL is spoken "sequel"; English text is not split."""
    html, cards = built
    card = {"q": MIXED, "a": "Use AWS KMS and IAM roles.", "a_lang": "en"}
    got = smoke(tmp_path, page(bilingual(html, cards, card), VOICES), extra_js=PIECES)
    needs_speech(got)
    assert json.loads(got["q"]) == [
        ["Mit", "de-DE"], ["AWS KMS", "en-US"], ["und der", "de-DE"], ["IAM", "en-US"], ["Rolle, VPN, KI und", "de-DE"],
        ["S3", "en-US"], ["Glacier: Ab jetzt", "de-DE"], ["APIs", "en-US"], ["in", "de-DE"], ["FSx, sequel.", "en-US"]], got
    assert json.loads(got["a"]) == [["Use AWS KMS and IAM roles.", "en-US"]], got
    assert json.loads(got["errors"]) == []


def test_exam_can_keep_acronyms_in_the_german_voice(tmp_path, built):
    html, cards = built
    card = {"q": "Mit AWS und IAM.", "a": "Ja, das geht."}
    html = patch_json(bilingual(html, cards, card), "config", lambda c: dict(c, say_native=["AWS"]))
    got = smoke(tmp_path, page(html, VOICES), extra_js=PIECES)
    needs_speech(got)
    assert json.loads(got["q"]) == [["Mit AWS und", "de-DE"], ["IAM.", "en-US"]], got


def test_claude_voice_gets_one_line_per_language_piece(tmp_path, built):
    html, cards = built
    planted = "<script>setTimeout(() => document.getElementById('speak').click(), 150);</script>"
    probe = "d.dataset.said = JSON.stringify(__said);"
    got = smoke(tmp_path, page(bilingual(html, cards, {"q": "Wozu dient AWS KMS hier?", "a": "Zum Verschlüsseln."}),
                               VOICES, fake_tts("return Promise.resolve();")), extra_js=probe, planted=planted)
    said = json.loads(got["said"])
    assert said and said[0][0] == [{"text": "Wozu dient", "language": "de"}, {"text": "AWS KMS", "language": "en"},
                                   {"text": "hier?", "language": "de"}], got
