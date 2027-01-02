"""Audio files for listen mode (exam.json "audio"), made by engine/build.py on the computer that runs the build.

The page already knows how to read a card aloud: abbreviations, acronyms, formulas, say_as, languages. So this
module does not repeat these rules. It opens the page in headless Chrome, takes over the pieces of text that
read aloud would say, and lets a local voice speak them. Each question and each solution becomes one file. It starts with
two bell notes, so that you hear which of the two it is: going up for a question, going down for a solution.

The file name is a hash of everything that changes the sound: text, language, voice, side of the card, gap and FORMAT.
So a file that exists is still right, and a build that was interrupted goes on where it stopped.

Needs headless Chrome, and for new files also ffmpeg, the package in requirements-audio.txt and the voice models.
If something is missing, build() raises NoAudio and the page is built without audio files.
"""
import hashlib
import json
import math
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import wave
from array import array

from engine import chrome

SNIPPET = pathlib.Path(__file__).resolve().parent / "template" / "audio.html"
FOLDER = "audio"          # below build/, next to index.html
PAUSES = (3, 5, 8, 10, 15, 20, 30)    # thinking pauses in seconds, the same as HOER_PAUSES in template/index.html
RATE = 24000
FORMAT = 2                # raise it when the sound of the files changes for the same text, for example another bell or other gaps
SENTENCE_GAP, WORD_GAP, CARD_GAP = 0.35, 0.06, 1.5    # silence after a sentence, inside one, after a solution (seconds)
# The bell before the speech. One note is (start in seconds, pitch in Hz, length in seconds, fade: a larger number rings longer)
NOTES_UP = ((0, 523.25, 0.9, 0.25), (0.16, 783.99, 0.9, 0.3))
NOTES_DOWN = ((0, 783.99, 0.9, 0.25), (0.16, 523.25, 1.0, 0.35))
BELL = ((1, 1, 0), (2, 0.35, 4), (3, 0.12, 8))    # overtones: (multiple of the pitch, volume, how much faster it fades)
BELL_PEAK, BELL_GAP = 0.2, 0.1    # loudest sample on a scale to 1, silence before the speech (seconds)
# Names that encode() writes; "new-" is the start of a file that is not complete
OWN_FILE = re.compile(r"(new-)?([0-9a-f]{20}|pause-\d+)\.m4a")
LOUD = 0.01               # a sample above this is speech and not silence, on a scale to 1
VOICE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")

# Gives the listen-mode functions of the page script a new value: the player in template/audio.html. The buttons and the
# grading code call these functions by name, so they use the player and need no change.
PAGE_HOOK = """
({hoerStart, hoerStop, hoerCard, lockOn, next, speak} = examkitAudio({hoerStart, hoerStop, hoerCard, lockOn, next, speak,
  stopReading, hoerUI, render, pool, cardLang, ui, hoer, byId: BYID, isNew: c => st(c.id).b===0, speechOff: () => ttsOff}));"""

# Only for the copy of the page that _spoken() opens: writes what read aloud would say into the page.
# It waits for the end of the page because the code for formulas comes after the page script.
TEXT_ID = "spoken-text"
TEXT_HOOK = r"""
document.addEventListener('DOMContentLoaded', () => {
  const s = document.createElement('script'); s.type = 'application/json'; s.id = '%s';
  const all = CARDS.map(c => [c.id, [pieces(c.q, cardLang(c)), antwortTeile(c).flatMap(([t, l]) => pieces(t, l))]]);
  s.textContent = JSON.stringify(all).replace(/[^ -~]|</g, ch => '\\u' + ch.charCodeAt(0).toString(16).padStart(4, '0'));
  document.body.appendChild(s);
});""" % TEXT_ID
# Blocks what the page would load while the text is read, for example fonts and MathJax. The rule does not cover everything:
# a form, a meta refresh or a script that changes the address could still open another page.
OFFLINE = '<meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src \'unsafe-inline\'">'


class NoAudio(Exception):
    """The audio files cannot be made here; the message says why, in a few words."""


def check_config(audio):
    """Schema check for exam.json "audio"; returns a list of error strings."""
    example = '{"voices": {"de": "vits-piper-de_DE-thorsten-high", "en": "kokoro-int8-en-v0_19"}}'
    voices = audio.get("voices") if isinstance(audio, dict) and set(audio) == {"voices"} else None
    if not isinstance(voices, dict) or not voices or not all(
            re.fullmatch(r"[a-z]{2}", lang) and isinstance(name, str) and VOICE_NAME.fullmatch(name) for lang, name in voices.items()):
        return [f"exam.audio: must map two-letter language codes to voice folder names (no paths), e.g. {example}"]
    return []


def build(text_page, voices, folder, say):
    """Make the missing files and delete unused ones. Returns the file list for the page (see template/audio.html).

    text_page is the finished page with TEXT_HOOK in it, voices maps a language code to a voice name.
    """
    cards, jobs = {}, {}
    for card_id, sides in _spoken(text_page):
        names = []
        for pieces, gap, notes in zip(sides, (0, CARD_GAP), (NOTES_UP, NOTES_DOWN)):
            pieces = [(text, lang[:2].lower()) for text, lang in pieces if re.search(r"[^\W_]", text)]
            missing = sorted({lang for _, lang in pieces} - set(voices))
            if missing:
                raise NoAudio(f'exam.audio.voices has no voice for "{missing[0]}", needed by card {card_id}')
            parts = [[text, lang, voices[lang]] for text, lang in pieces]
            name = hashlib.sha256(json.dumps([FORMAT, notes, gap, parts]).encode()).hexdigest()[:20] + ".m4a" if parts else None
            if name:
                jobs[name] = (parts, gap, notes)
            names.append(name and f"{FOLDER}/{name}")
        cards[card_id] = names
    pauses = {n: f"pause-{n}.m4a" for n in PAUSES}

    new = [name for name in jobs if not (folder / name).exists()]
    new_pauses = [n for n in PAUSES if not (folder / pauses[n]).exists()]
    if (new or new_pauses) and not shutil.which("ffmpeg"):
        raise NoAudio("ffmpeg not found")
    speakers = {voice: load_voice(voice) for voice in sorted({part[2] for name in new for part in jobs[name][0]})}
    folder.mkdir(parents=True, exist_ok=True)
    for n in new_pauses:
        encode([([0.0] * 8000 * n, 8000)], folder / pauses[n])
    bells = {notes: _bell(notes) for notes in (NOTES_UP, NOTES_DOWN)} if new else {}
    for i, name in enumerate(new, 1):
        parts, gap, notes = jobs[name]
        sounds = [(bells[notes], RATE)]
        for k, (text, _, voice) in enumerate(parts):
            samples, rate = speakers[voice](text)
            # Without this check a silent file would be kept, and every later build would use it again
            if not any(abs(x) > LOUD for x in samples):
                raise NoAudio(f'the voice {voice} made no sound for "{text[:60]}"')
            sounds.append(_with_gap(samples, rate, _gap(text, k == len(parts) - 1, gap)))
        encode(sounds, folder / name)
        if i % 10 == 0:
            say(f"   audio: {i} of {len(new)} new files")
    for f in folder.iterdir():
        if OWN_FILE.fullmatch(f.name) and f.name not in jobs and f.name not in pauses.values():
            f.unlink()
    size = sum(f.stat().st_size for f in folder.iterdir())
    say(f"   audio: {len(jobs)} files for {len(cards)} cards, {len(new)} new, {size / 1e6:.1f} MB in {folder}")
    return {"cards": cards, "pause": {n: f"{FOLDER}/{file}" for n, file in pauses.items()}}


def _spoken(page):
    """[[card id, [pieces of the question, pieces of the solution]], ...]; a piece is [text, language tag]."""
    with tempfile.TemporaryDirectory(prefix="examkit-audio-") as tmp:
        f = pathlib.Path(tmp) / "text.html"
        f.write_text(page.replace('<meta charset="utf-8">', OFFLINE, 1), encoding="utf-8")
        try:
            dom = chrome.dump_dom(f)
        except (RuntimeError, OSError, subprocess.TimeoutExpired) as e:
            raise NoAudio(f"the page did not open in headless Chrome: {str(e).splitlines()[0][:200]}") from e
    found = re.search(rf'<script type="application/json" id="{TEXT_ID}">(.*?)</script>', dom, re.S)
    if not found:
        raise NoAudio("headless Chrome did not return the spoken text")
    return json.loads(found.group(1))


def voices_dir():
    return pathlib.Path(os.environ.get("EXAMKIT_VOICES") or "~/.cache/examkit/voices").expanduser()


def load_voice(name):
    """A function text -> (samples from -1 to 1, sample rate) for the model in <voices_dir>/<name>."""
    try:
        import sherpa_onnx as so
    except ImportError as e:
        raise NoAudio(f"sherpa-onnx is not installed for Python {sys.version_info[0]}.{sys.version_info[1]},"
                      " see requirements-audio.txt") from e
    d = voices_dir() / name
    models = sorted(d.glob("*.onnx"))
    # Checked here because sherpa-onnx ends the whole build when a file is missing
    if len(models) != 1 or not (d / "tokens.txt").is_file() or not (d / "espeak-ng-data").is_dir():
        raise NoAudio(f"no complete voice model in {d}")
    files = {"model": str(models[0]), "tokens": str(d / "tokens.txt"), "data_dir": str(d / "espeak-ng-data")}
    threads = min(4, os.cpu_count() or 1)
    if (d / "voices.bin").is_file():
        kokoro = so.OfflineTtsKokoroModelConfig(voices=str(d / "voices.bin"), **files)
        model = so.OfflineTtsModelConfig(kokoro=kokoro, num_threads=threads)
    else:
        model = so.OfflineTtsModelConfig(vits=so.OfflineTtsVitsModelConfig(**files), num_threads=threads)
    tts = so.OfflineTts(so.OfflineTtsConfig(model=model))

    def speak(text):
        made = tts.generate(text)
        return made.samples, made.sample_rate
    return speak


def _bell(notes):
    """The samples of these notes, with the silence before the speech at the end."""
    sound = [0.0] * max(int(RATE * start) + int(RATE * length) for start, _, length, _ in notes)
    for start, pitch, length, fade in notes:
        for i in range(int(RATE * length)):
            t = i / RATE
            # Rise and end softly: a sudden step is a click
            volume = min(1, t / 0.008) * math.exp(-t / fade) * min(1, (length - t) / 0.05)
            sound[int(RATE * start) + i] += volume * sum(
                loud * math.exp(-t * faster) * math.sin(2 * math.pi * pitch * multiple * t) for multiple, loud, faster in BELL)
    top = max(map(abs, sound))
    return [x * BELL_PEAK / top for x in sound] + [0.0] * int(RATE * BELL_GAP)


def _gap(text, last, card_gap):
    if last:
        return card_gap
    return SENTENCE_GAP if re.search(r"[.!?:;]\W*$", text) else WORD_GAP


def _with_gap(samples, rate, gap):
    """Cut the silence that a voice leaves around each piece, then add our own gap.

    "Mit AWS KMS" is two pieces from two voices. Without the cut you hear a hole between them.
    """
    loud = [i for i, x in enumerate(samples) if abs(x) > LOUD]
    edge = int(rate * 0.04)
    core = list(samples[max(0, loud[0] - edge):loud[-1] + edge]) if loud else []
    return core + [0.0] * max(int(rate * gap), 1), rate


def encode(parts, target):
    """Write [(samples, rate), ...] one after the other into one AAC file."""
    with tempfile.TemporaryDirectory(prefix="examkit-audio-") as tmp:
        command = ["ffmpeg", "-nostdin", "-v", "error", "-y"]
        for i, (samples, rate) in enumerate(parts):
            f = pathlib.Path(tmp) / f"{i}.wav"
            with wave.open(str(f), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(rate)
                data = array("h", (int(max(-1.0, min(1.0, x)) * 32767) for x in samples))
                if sys.byteorder == "big":
                    data.byteswap()
                w.writeframes(data.tobytes())
            command += ["-i", str(f)]
        same_rate = ";".join(f"[{i}]aresample={RATE}[a{i}]" for i in range(len(parts)))
        joined = "".join(f"[a{i}]" for i in range(len(parts)))
        # Under another name until it is complete: an interrupted build must not leave half a file
        half = target.with_name("new-" + target.name)
        command += ["-filter_complex", f"{same_rate};{joined}concat=n={len(parts)}:v=0:a=1", "-c:a", "aac", "-b:a", "64k",
                    "-map_metadata", "-1", "-movflags", "+faststart", str(half)]
        r = subprocess.run(command, capture_output=True, text=True, errors="replace")
        if r.returncode:
            raise NoAudio(f"ffmpeg failed: {r.stderr.strip()[:200]}")
        os.replace(half, target)
