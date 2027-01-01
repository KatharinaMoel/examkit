"""The browser builder in a real headless Chrome, with the real Pyodide.

Skipped without Chrome, and without the Pyodide archive that `python3 builder/make.py` downloads once.
A small server serves the built site. A probe script at the end of the page uses the form like a person
and posts what it saw back to the server. This test does not use chrome.dump_dom(): its virtual time does
not fit a worker that loads and runs WebAssembly.
"""
import functools
import http.server
import json
import pathlib
import queue
import subprocess
import sys
import threading

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from builder import make, trainer  # noqa: E402
from engine import chrome  # noqa: E402
from tests.test_builder_table import TABLES, without_build_data  # noqa: E402

pytestmark = [
    pytest.mark.skipif(chrome.find_chrome() is None, reason="no headless Chrome found (set EXAMKIT_CHROME)"),
    pytest.mark.skipif(not make.is_archive_good(), reason="no Pyodide here (run python3 builder/make.py once)"),
]
WAIT = 120   # seconds
PROBE = """
<script type="module">
const $ = id => document.getElementById(id), seen = {errors: []};
addEventListener('error', e => seen.errors.push(String(e.message)));
addEventListener('unhandledrejection', e => seen.errors.push(String(e.reason)));
const until = async (what, done) => { const end = Date.now() + 60000;
  while(!done()){ if(Date.now() > end) throw new Error('waited too long for ' + what); await new Promise(r => setTimeout(r, 20)); } };
const type = (id, value) => { $(id).value = value; $(id).dispatchEvent(new Event('input')); };
const TABLE = %s;
try{
  await until('the texts', () => $('make').textContent);
  seen.early = {field: !$('table').disabled, progress: !$('loading').hidden};
  document.querySelector('[data-language=de]').click();
  $('sample').click();
  type('table', TABLE);                                   // pasted before the engine is ready
  await until('the cards', () => !$('make').disabled);
  seen.ready = $('loading').hidden;
  seen.cards = $('cards').textContent; seen.proof = $('proof').textContent; seen.first = $('first').textContent;
  seen.problems = [...document.querySelectorAll('#problems li')].map(li => li.textContent);
  $('make').click();                                      // own table, but still the name of the sample
  seen.samplename = [$('name').value, $('name-problem').textContent, document.activeElement.id, $('making').textContent];
  type('name', ''); $('make').click();
  seen.noname = $('name-problem').textContent;
  type('name', 'Käfer & <Garten>'); $('make').click();
  await until('the trainer', () => !$('result').hidden);
  seen.file = $('download').download;
  seen.html = await (await fetch($('download').href)).text();
  $('open').click();
  const frame = document.querySelector('#viewer iframe');
  await until('the first card', () => frame.contentDocument && frame.contentDocument.querySelector('#stage .q'));
  const inside = frame.contentDocument, press = s => inside.querySelector(s).click();
  seen.badge = inside.querySelector('.origin b').textContent;
  press('#flip');
  seen.back = inside.querySelector('.solution').textContent;
  for(const tab of ['coverage', 'notes', 'plan', 'cards']){ const b = inside.getElementById('tab-' + tab); if(b && !b.hidden) b.click(); }
  inside.querySelector('.grade button, button.grade, [data-g]').click();
  seen.saved = Object.keys(localStorage).filter(k => /^examkit-table-[0-9a-f]{12}-v1$/.test(k));
  seen.graded = Object.keys(JSON.parse(localStorage.getItem(seen.saved[0])).cards);
  $('close').click();
  await until('the way back', () => !$('page').hidden);
  seen.table = $('table').value === TABLE;
  type('table', TABLE + 'neu');
  seen.dropped = $('result').hidden;
  type('table', '');                                      // only an own name is left
  window.confirm = () => false; $('sample').click();
  seen.cancelled = [$('name').value, $('table').value];
  window.confirm = () => true; $('sample').click();
  seen.replaced = $('name').value;
  await until('the sample cards', () => !$('make').disabled);
  $('make').click();
  await until('the sample trainer', () => !$('result').hidden);
}catch(e){ seen.errors.push(String(e.stack || e)); }
await fetch('/seen', {method: 'POST', body: JSON.stringify(seen)});
</script>
</body>"""


def use_page(tmp_path, table):
    """Run the probe on a freshly built site; returns what it saw."""
    site = tmp_path / "site"
    make.make_site(site)
    page = site / "index.html"
    page.write_text(page.read_text(encoding="utf-8").replace("</body>", PROBE % json.dumps(table)), encoding="utf-8")
    seen = queue.Queue()

    class Handler(http.server.SimpleHTTPRequestHandler):
        def do_POST(self):
            seen.put(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(204)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Handler, directory=str(site)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with chrome.temporary_profile() as profile:
        browser = subprocess.Popen(
            [*chrome.find_chrome([profile]), *chrome.COMMON, "--remote-debugging-port=0", f"--user-data-dir={profile}",
             f"http://127.0.0.1:{server.server_port}/index.html"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        try:
            return seen.get(timeout=WAIT)
        finally:
            chrome._kill_group(browser)
            server.shutdown()
            server.server_close()


def test_from_pasted_table_to_trainer(tmp_path):
    table = TABLES["german_header_umlauts_windows_line_ends"][0].replace("\r\n", "\n") + "Wie alt ist er?\t\n"
    seen = use_page(tmp_path, table)
    assert seen["errors"] == []
    assert seen["early"] == {"field": True, "progress": True} and seen["ready"]
    assert seen["cards"] == "Karten: 3" and "nicht geprüft: 1" in seen["proof"] and "Kein Beleg: 1" in seen["proof"]
    assert "Was frisst der Käfer?" in seen["first"] and "Grüne Blätter" in seen["first"]
    assert len(seen["problems"]) == 1 and seen["problems"][0].startswith("Zeile 5: Die Antwort ist leer")
    texts = trainer.TEXTS["de"]
    assert seen["samplename"] == [texts["sample_name"], texts["name_of_sample"], "name", ""]
    assert seen["cancelled"] == ["Käfer & <Garten>", ""] and seen["replaced"] == texts["sample_name"]
    assert seen["noname"] == trainer.TEXTS["de"]["name_missing"]
    assert seen["file"] == "Käfer-Garten.html"
    assert seen["badge"] in [trainer.TEXTS["de"][f"proof_{p}"] for p in trainer.PROOFS]
    assert "nicht geprüft" in seen["back"] or "Kein Beleg" in seen["back"]
    assert len(seen["saved"]) == 1 and len(seen["graded"]) == 1 and seen["graded"][0].startswith("q-")
    assert seen["table"] and seen["dropped"]

    exam = tmp_path / "exam"
    trainer.write_exam(exam, trainer.exam_files("Käfer & <Garten>", trainer.read_table(table, "de"), "de"))
    r = subprocess.run([sys.executable, str(ROOT / "engine" / "build.py"), str(exam)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert without_build_data(seen["html"]) == without_build_data((exam / "build" / "index.html").read_text(encoding="utf-8"))
