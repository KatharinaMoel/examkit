#!/usr/bin/env python3
"""Check random statements from public study notes against the official docs.

Popular study notes can go out of date, and learners cannot see where. This tool prepares the work of two
independent checkers and counts what they found. It chooses repositories by a fixed rule, draws statements
with a fixed seed, writes one sheet per checker, proves every quote, and writes a report without names.
It only reads from GitHub, sends nothing and asks no AI: the checkers are people or agent sessions that fill in files.

Each command does one step and leaves files in a run folder outside of every git working tree.
README.md next to this file has the rules, the file formats and the order of the steps.

Usage: python3 tools/note_check/note_check.py <command> <folder> [options]
"""
import argparse
import gzip
import hashlib
import io
import json
import math
import pathlib
import re
import subprocess
import sys
import tarfile
import time
import urllib.parse

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from engine.validate import QUOTE_MIN_WORDS, quote_in_text  # noqa: E402  (used only in quote_error)

# The rule for repositories. README.md explains it; change both together, and never after a run has started.
TOPICS = {
    "kubernetes": {"search": ("kubernetes notes", "kubernetes study", "kubernetes cheatsheet", "cka", "ckad"),
                   "name": r"kubernetes|k8s|cka|ckad|cks|kcna", "host": "kubernetes.io"},
    "github": {"search": ("github notes", "github study", "github cheatsheet", "github foundations",
                          "github certification"),
               "name": r"github(?!\.io)|gh-?[0-9]{3}", "host": "docs.github.com"},
    "azure": {"search": ("azure notes", "azure study", "azure cheatsheet", "az-900", "az-104"),
              "name": r"azure|(?:az|ai|dp|sc)-?[0-9]{3}", "host": "learn.microsoft.com"},
}
KINDS = ("note", "notes", "study", "cheatsheet", "cheatsheets", "cheat-sheet", "cheat-sheets", "certification")
EXAM_CODE = r"cka|ckad|cks|kcna|(?:az|ai|dp|sc|gh)-?[0-9]{3}"
LICENCES = ("MIT", "Apache-2.0", "CC-BY-4.0", "CC-BY-SA-4.0", "CC0-1.0", "Unlicense")
PUSHED_SINCE, MIN_STARS, MAX_SIZE_KB, PER_TOPIC = "2024-01-01", 10, 200_000, 3
EXAM_RE = re.compile(r"dump|question|quiz|mock|practice[-_ ]?(?:test|exam)|exercise|examtopics|answers", re.I)
VENDORS = ("microsoft", "azure", "github", "kubernetes")   # official course material is not a study note of a learner
OTHER_RE = re.compile(r"(?<![a-z])(?:books?|published|releases?|plugins?)(?![a-z])", re.I)

# What counts as a statement.
MIN_WORDS, MAX_WORDS, MAX_FILE = 6, 60, 1_000_000
SKIP_FILES = {"license", "licence", "contributing", "code_of_conduct", "changelog", "security", "support"}
SKIP_FOLDERS = {".github", "node_modules", "vendor", "third_party"}
CLAIM_RE = re.compile(r"\b(?:is|are|was|were|can|cannot|must|may|will|has|have|does|do|uses|provides|allows|"
                      r"requires|supports|runs|creates)\b", re.I)
# Own opinions, and statements about an exam or a course: the product docs cannot settle them.
NO_FACT_RE = re.compile(r"\b(?:I|my|we|our|let's|exams?|certifications?|certified|courses?|study guides?)\b", re.I)
# A point, then maybe closing marks and white space; the next sentence starts with a capital letter or a digit.
SENTENCE_RE = re.compile(r"[.!?][\"')\]*_`]*\s+(?=[\"'(\[*_`]*[A-Z0-9])")
SHORT_RE = re.compile(r"\b(?:e\.g|i\.e|etc|vs|approx|no)\.\s*$", re.I)

VERDICTS = ("right", "outdated", "wrong", "unclear")
GIVEN = ("topic", "text", "heading", "context")
ANSWER = ("verdict", "new_text", "quote", "doc", "url", "reason")


class Stop(Exception):
    """A problem that the user has to solve; main() prints it."""


# --- files -----------------------------------------------------------------------------------------------------------

def outside_git(path):
    """The real path, or Stop when it lies in a git working tree. Names of checked projects must never be committed."""
    real = pathlib.Path(path).expanduser().resolve()
    for folder in (real, *real.parents):
        if folder == ROOT or (folder / ".git").exists():
            raise Stop(f"'{path}' lies in a git working tree. Choose a folder outside of every repository.")
    return real


def _inside(folder, name):
    """Real path of a file in the folder. A link that leads out of it is refused."""
    root = outside_git(folder)
    target = (root / name).resolve()
    if not target.is_relative_to(root):
        raise Stop(f"'{name}' leaves the folder '{folder}'")
    return target


def write(folder, name, content, replace=False):
    target = _inside(folder, name)
    if target.exists() and not replace:
        raise Stop(f"'{target}' exists. It may hold finished work, so it is not replaced: use a new folder.")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))


def read_json(folder, name):
    try:
        return json.loads(_inside(folder, name).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise Stop(f"cannot read '{name}' in '{folder}': {e}") from e


def dump(data):
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def rank(seed, *parts):
    """A random-looking sort key. Unlike random.shuffle it is the same in every Python version."""
    return hashlib.sha256(json.dumps([seed, *parts]).encode()).hexdigest()


# --- repositories ----------------------------------------------------------------------------------------------------

def gh_get(path, binary=False):
    """The only contact with GitHub, and only reading (GET)."""
    try:
        r = subprocess.run(["gh", "api", "--method", "GET", path], capture_output=True)
    except FileNotFoundError as e:
        raise Stop("the GitHub command line tool 'gh' is missing") from e
    if r.returncode:
        raise Stop(f"GitHub did not answer '{path}': {r.stderr.decode(errors='replace').strip()}")
    return r.stdout if binary else json.loads(r.stdout)


def search_all():
    """{topic: [repository, ...]} with only the fields that the rule needs."""
    found = {}
    for topic, t in TOPICS.items():
        found[topic] = []
        for words in t["search"]:
            q = (f"{words} in:name,description,topics is:public archived:false stars:>={MIN_STARS} "
                 f"pushed:>={PUSHED_SINCE}")
            answer = gh_get("search/repositories?" + urllib.parse.urlencode(
                {"q": q, "sort": "stars", "order": "desc", "per_page": 100}))
            if answer["incomplete_results"]:
                raise Stop("GitHub returned only a part of the search results. Try again later.")
            found[topic] += [{
                "full_name": r["full_name"], "description": r["description"] or "", "topics": r.get("topics", []),
                "stars": r["stargazers_count"], "size": r["size"], "licence": (r["license"] or {}).get("spdx_id"),
                "has_issues": r["has_issues"], "pushed_at": r["pushed_at"], "archived": r["archived"],
                "fork": r["fork"], "private": r["private"]} for r in answer["items"]]
            time.sleep(2.1)   # GitHub allows 30 searches per minute
    return found


def _word(pattern, text):
    return re.search(rf"(?<![a-z])(?:{pattern})(?![a-z])", text, re.I)


def left_out_because(r, topic):
    """Reason why the rule leaves a repository out, or None."""
    name = r["full_name"].split("/")[-1]
    text = " ".join([name, r["description"], *r["topics"]])
    checks = (
        (r["private"], "private"), (r["fork"], "fork"), (r["archived"], "archived"),
        (r["stars"] < MIN_STARS, "too few stars"), (r["pushed_at"][:10] < PUSHED_SINCE, "last change too old"),
        (r["size"] > MAX_SIZE_KB, "size"), (not r["has_issues"], "issues are switched off"),
        (r["licence"] not in LICENCES, "licence not in the list"),
        (r["full_name"].lower().startswith(VENDORS), "owner looks like the vendor"),
        (EXAM_RE.search(text), "may hold exam questions"), (OTHER_RE.search(text), "book, release or plugin"),
        (not all(c.isascii() for c in text if c.isalpha()), "not in English"),
        (not (_word(TOPICS[topic]["name"], name) and _word("|".join(KINDS) + "|" + EXAM_CODE, name)),
         "name does not say topic and notes"))
    return next((why for hit, why in checks if hit), None)


def choose(found, by_hand):
    """(chosen, left out). by_hand = {full name: reason} for repositories that a person looked at and refused."""
    chosen, left_out, owners = [], [], set()
    for topic in TOPICS:
        unique = {r["full_name"]: r for r in found.get(topic, [])}.values()
        count = 0
        for r in sorted(unique, key=lambda r: (-r["stars"], r["full_name"].lower())):
            name, owner = r["full_name"], r["full_name"].split("/")[0].lower()
            why = left_out_because(r, topic)
            if not why and name in by_hand:
                why = f"by hand: {by_hand[name]}"
            if not why and owner in owners:
                why = "owner is already in the list"
            if why:
                left_out.append({"topic": topic, "full_name": name, "reason": why})
            elif count < PER_TOPIC:
                count += 1
                owners.add(owner)
                chosen.append({"topic": topic, **r})
    return chosen, left_out


def read_exclude(run):
    f = _inside(run, "exclude.txt")
    lines = [x.split(maxsplit=1) for x in f.read_text(encoding="utf-8").splitlines() if x.strip()] if f.exists() else []
    if any(len(x) < 2 for x in lines):
        raise Stop("exclude.txt: each line needs owner/name, a space and a reason")
    return dict(lines)


def cmd_repos(a):
    if _inside(a.run, "statements.json").exists():
        raise Stop("the statements are already drawn. Use a new folder for another choice.")
    if _inside(a.run, "search.json").exists():
        print("1. search   saved answer in search.json is used again")
    else:
        print("1. search   ask GitHub for each topic (only reading)")
        write(a.run, "search.json", dump(search_all()))
    by_hand = read_exclude(a.run)
    chosen, left_out = choose(read_json(a.run, "search.json"), by_hand)
    if unknown := set(by_hand) - {x["full_name"] for x in left_out}:
        raise Stop(f"exclude.txt: not among the candidates of the rule: {', '.join(sorted(unknown))}")
    print("2. commit   fix the newest commit of each chosen repository")
    old = read_json(a.run, "repos.json")["chosen"] if _inside(a.run, "repos.json").exists() else []
    commits = {r["full_name"]: r["commit"] for r in old}
    for r in chosen:
        archive_name(r["full_name"])   # refuses a strange name before it becomes part of an address
        r["commit"] = commits.get(r["full_name"]) or gh_get(f"repos/{r['full_name']}/commits/HEAD")["sha"]
    write(a.run, "repos.json", dump({"chosen": chosen, "left_out": left_out}), replace=True)
    for topic in TOPICS:
        print(f"   {topic}: {sum(r['topic'] == topic for r in chosen)} chosen, "
              f"{sum(r['topic'] == topic for r in left_out)} left out")
    print("   Now look at each chosen repository in repos.json: does it hold real exam questions? See README.md.")


# --- archives --------------------------------------------------------------------------------------------------------

def archive_name(full_name):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+", full_name) or full_name.split("/")[1] in (".", ".."):
        raise Stop(f"strange repository name '{full_name}'")
    return f"archives/{full_name.replace('/', '__')}.tar.gz"


def _safe_note(path):
    """May this path of an archive be read as a note? It comes from strangers and ends up in our lists."""
    parts = path.split("/")
    name = parts[-1].lower()
    return (path.isprintable() and "\\" not in path and not any(p in ("", ".", "..") for p in parts)
            and name.endswith((".md", ".markdown")) and name.rsplit(".", 1)[0] not in SKIP_FILES
            and not SKIP_FOLDERS & {p.lower() for p in parts[:-1]} and not EXAM_RE.search(path))


def note_files(data, commit):
    """Yield (path, text) of the Markdown files in an archive. Nothing is unpacked to the disk, so no path can escape."""
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
            if tar.pax_headers.get("comment") != commit:
                raise Stop(f"an archive does not hold the commit {commit}")
            for member in tar:
                path = member.name.partition("/")[2]   # without the top folder that GitHub adds
                if member.isreg() and member.size <= MAX_FILE and _safe_note(path):
                    yield path, tar.extractfile(member).read().decode("utf-8", errors="replace")
    except (tarfile.TarError, gzip.BadGzipFile, EOFError, OSError) as e:
        raise Stop(f"an archive cannot be read: {e}") from e


def cmd_fetch(a):
    print("1. fetch    save the archive of each fixed commit; nothing is unpacked or run")
    for r in read_json(a.run, "repos.json")["chosen"]:
        name = archive_name(r["full_name"])
        if not re.fullmatch(r"[0-9a-f]{40}", r["commit"]):
            raise Stop("repos.json: a commit is not a full commit id")
        if not _inside(a.run, name).exists():
            data = gh_get(f"repos/{r['full_name']}/tarball/{r['commit']}", binary=True)
            count = sum(1 for _ in note_files(data, r["commit"]))
            write(a.run, name, data)
            print(f"   {r['topic']}: {count} Markdown files")


# --- statements ------------------------------------------------------------------------------------------------------

def _plain(text):
    """A sentence roughly as a reader sees it, only to count words and look for a verb."""
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)|<[^>]+>", "", text)
    return re.sub(r"[*_`]", "", re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)).strip()


def _blocks(markdown):
    """Yield (heading, is list item, [(line number, text), ...]) for paragraphs and list items."""
    markdown = re.sub(r"<!--.*?-->", lambda m: "\n" * m.group().count("\n"), markdown, flags=re.S)
    lines = re.split(r"\r\n|\r|\n", markdown)
    start = 0
    if lines[0].strip() == "---" and "---" in (x.strip() for x in lines[1:]):   # front matter
        start = [x.strip() for x in lines].index("---", 1) + 1
    heading, fence, item, block = "", "", False, []
    for number, line in enumerate(lines[start:], start + 1):
        text = line.strip()
        mark = re.match(r"(`{3,}|~{3,})", text)
        if fence:
            if mark and mark.group().startswith(fence) and not text.strip(fence[0]):
                fence = ""
            continue
        if block and re.fullmatch(r"=+|-+", text):   # the line under a heading
            heading, block = " ".join(t for _, t in block), []
            continue
        head = re.match(r"#{1,6}\s+(.*?)[\s#]*$", text)
        bullet = re.match(r"(?:[*+-]|\d+[.)])\s+(?:\[[ xX]\]\s+)?", text)
        code = not block and not bullet and re.match(r" {4}|\t", line)
        if block and (head or mark or bullet or not text or text[0] in "|><"):
            yield heading, item, block
            block = []
        if mark:
            fence = mark.group()
        elif head:
            heading = head.group(1)
        elif text and not code and text[0] not in "|><":
            if not block:
                item = bool(bullet)
            block.append((number, text[bullet.end():] if bullet else text))
    if block:
        yield heading, item, block


def statements(markdown):
    """Yield {line, text, heading, context} for every statement. README.md says what counts as one."""
    for heading, item, block in _blocks(markdown):
        whole, starts = "", []
        for number, text in block:
            starts.append((len(whole), number))
            whole += text + " "
        cuts = [0] + [m.end() for m in SENTENCE_RE.finditer(whole) if not SHORT_RE.search(whole[:m.end()])] + [len(whole)]
        for begin, end in zip(cuts, cuts[1:]):
            text = whole[begin:end].strip()
            plain = _plain(text)
            words = sum(any(c.isalnum() for c in w) for w in plain.split())
            complete = re.search(r"[.!][\"')\]]*$", plain) or item and plain[-1:] not in "?:"
            if (complete and MIN_WORDS <= words <= MAX_WORDS and CLAIM_RE.search(plain) and not NO_FACT_RE.search(plain)
                    and "://" not in plain and " | " not in plain and text.isprintable()
                    and all(c.isascii() for c in plain if c.isalpha())):
                yield {"line": max(n for offset, n in starts if offset <= begin), "text": text,
                       "heading": _clean(heading), "context": _clean(whole)[:1500]}


def _clean(text):
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())


def cmd_draw(a):
    print(f"1. read     find the statements in the saved archives (seed {a.seed})")
    per_repo = []
    for r in read_json(a.run, "repos.json")["chosen"]:
        f = _inside(a.run, archive_name(r["full_name"]))
        if not f.exists():
            raise Stop("an archive is missing: run 'fetch' first")
        unique = {}
        for path, text in sorted(note_files(f.read_bytes(), r["commit"])):
            for s in statements(text):
                unique.setdefault(s["text"], {"topic": r["topic"], "repo": r["full_name"], "commit": r["commit"],
                                              "file": path, **s})
        print(f"   {r['topic']}: {len(unique)} statements")
        per_repo.append(sorted(unique.values(), key=lambda s: rank(a.seed, s["repo"], s["commit"], s["file"], s["text"])))
    print(f"2. draw     take {a.count}, one repository after the other, so that no large one dominates")
    per_repo.sort(key=lambda found: rank(a.seed, found[0]["repo"]) if found else "")
    turns = [found[i] for i in range(max(map(len, per_repo), default=0)) for found in per_repo if i < len(found)]
    if len(turns) < a.count:
        raise Stop(f"only {len(turns)} statements found, {a.count} wanted")
    drawn = [{"id": f"s{i:03d}", **s} for i, s in enumerate(turns[:a.count], 1)]
    write(a.run, "statements.json", dump({"seed": a.seed, "statements": drawn}))


# --- sheets for the checkers -----------------------------------------------------------------------------------------

def quote_error(quote, text):
    """Why the quote does not stand word for word in the document, or None."""
    if len(quote.split()) < QUOTE_MIN_WORDS:
        return f"quote needs at least {QUOTE_MIN_WORDS} words"
    return None if quote_in_text(quote, text) else "quote does not stand word for word in one paragraph of the document"


def proof_errors(e, folder):
    """Problems with quote, document and link of one entry. The document must be in <folder>/docs/."""
    errors = []
    try:
        url = urllib.parse.urlsplit(e["url"])
        official = url.scheme == "https" and url.netloc == TOPICS[e["topic"]]["host"]
    except ValueError:
        official = False
    if not official:
        errors.append(f"url must start with https://{TOPICS[e['topic']]['host']}/")
    docs = (pathlib.Path(folder) / "docs").resolve()
    doc = (docs / _clean(e["doc"])).resolve()
    if not e["doc"].strip() or not doc.is_relative_to(docs) or not doc.is_file():
        return errors + [f"doc '{e['doc']}' is not a file in docs/"]
    try:
        text = doc.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return errors + [f"doc '{e['doc']}' is not a readable UTF-8 text"]
    return errors + [x for x in [quote_error(e["quote"], text)] if x]


def _shape_error(entries, fields):
    if not isinstance(entries, list) or not entries:
        return "must be a list with at least one entry"
    for i, e in enumerate(entries, 1):
        if not isinstance(e, dict) or set(e) != set(fields) or not all(isinstance(v, str) for v in e.values()):
            return f"entry {i} must have exactly these fields, each with a text: {', '.join(fields)}"
        if e["topic"] not in TOPICS:
            return f"entry {i}: unknown topic '{e['topic']}'"
    return None


def read_sheet(folder):
    """The filled sheet of one checker. Stop when a verdict or a proof is missing."""
    sheet = read_json(folder, "sheet.json")
    if problem := _shape_error(sheet, ("id", *GIVEN, *ANSWER)):
        raise Stop(f"sheet.json {problem}")
    errors = []
    for e in sheet:
        found = []
        if e["verdict"] not in VERDICTS:
            found.append(f"verdict must be one of {', '.join(VERDICTS)}")
        if not e["reason"].strip():
            found.append("reason is missing")
        if needs_fix(e):
            if not e["new_text"].strip() or e["new_text"].strip() == e["text"].strip():
                found.append("new_text is missing or equal to the old text")
            found += proof_errors(e, folder)
        errors += [f"{e['id']}: {x}" for x in found]
    if errors:
        raise Stop(f"the sheet in '{folder}' is not finished:\n  " + "\n  ".join(errors))
    return sheet


def needs_fix(entry):
    return entry["verdict"] in ("outdated", "wrong")


def cmd_sheets(a):
    run, second = outside_git(a.run), outside_git(a.second)
    if run.is_relative_to(second) or second.is_relative_to(run):
        raise Stop("--second must be a folder apart from the run folder: the second checker must not see the first one's work")
    drawn = read_json(run, "statements.json")
    print("1. known    prove the statements that are known to be right (known/known.json)")
    known = read_json(run, "known/known.json")
    if problem := _shape_error(known, (*GIVEN, "quote", "doc", "url")):
        raise Stop(f"known.json {problem}")
    errors = [f"entry {i}: {x}" for i, e in enumerate(known, 1) for x in proof_errors(e, run / "known")]
    errors += [f"entry {i}: {f} is empty" for i, e in enumerate(known, 1) for f in GIVEN if not e[f].strip() and f != "heading"]
    if errors:
        raise Stop("known.json:\n  " + "\n  ".join(errors))
    print("2. sheets   one for each checker; the second one is mixed and has its own numbers")
    blank = dict.fromkeys(ANSWER, "")
    mixed = sorted([(s["id"], s) for s in drawn["statements"]] + [(f"k{i:03d}", e) for i, e in enumerate(known, 1)],
                   key=lambda x: rank(drawn["seed"], "second", x[1]["text"], x[0]))
    key = {f"q{i:03d}": original for i, (original, _) in enumerate(mixed, 1)}
    write(run, "first/sheet.json", dump([{"id": s["id"], **{f: s[f] for f in GIVEN}, **blank} for s in drawn["statements"]]))
    write(second, "sheet.json", dump([{"id": q, **{f: s[f] for f in GIVEN}, **blank}
                                      for q, (_, s) in zip(key, mixed)]))
    write(run, "second-key.json", dump(key))


def cmd_check(a):
    print("1. check    every verdict, and every quote against the saved official document")
    print(f"   ok: {len(read_sheet(a.run))} verdicts")


# --- report ----------------------------------------------------------------------------------------------------------

def wilson(hits, n):
    """95 % Wilson score interval of a share, or None without data."""
    if not n:
        return None
    z = 1.959964
    p = hits / n
    middle, half = p + z * z / (2 * n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return max(0.0, (middle - half) / (1 + z * z / n)), min(1.0, (middle + half) / (1 + z * z / n))


def judged(run, second):
    """([(statement, first, second)], [(known-right entry, second)]). Stop when a sheet is not the one we wrote."""
    drawn = {s["id"]: s for s in read_json(run, "statements.json")["statements"]}
    known = {f"k{i:03d}": e for i, e in enumerate(read_json(run, "known/known.json"), 1)}
    key = read_json(run, "second-key.json")
    wanted = {"first": drawn, "second": {q: {**drawn, **known}[i] for q, i in key.items()}}
    answers = {}
    for who, folder in (("first", pathlib.Path(run) / "first"), ("second", second)):
        sheet = read_sheet(folder)
        if sorted(e["id"] for e in sheet) != sorted(wanted[who]) or any(
                e[f] != wanted[who][e["id"]][f] for e in sheet for f in GIVEN):
            raise Stop(f"the {who} sheet does not hold the same statements as at the start")
        answers[who] = {key[e["id"]] if who == "second" else e["id"]: e for e in sheet}
    return ([(s, answers["first"][i], answers["second"][i]) for i, s in drawn.items()],
            [(e, answers["second"][i]) for i, e in known.items()])


def numbers(items, known):
    def group(e):
        return "fix" if needs_fix(e) else e["verdict"]
    return {"statements": len(items),
            "clear": sum("unclear" not in (f["verdict"], s["verdict"]) for _, f, s in items),
            "first": sum(needs_fix(f) for _, f, _ in items),
            "confirmed": sum(needs_fix(f) and needs_fix(s) for _, f, s in items),
            "second_only": sum(needs_fix(s) and not needs_fix(f) for _, f, s in items),
            "same": sum(group(f) == group(s) for _, f, s in items),
            "known": len(known), "known_right": sum(s["verdict"] == "right" for _, s in known),
            "known_fix": sum(needs_fix(s) for _, s in known),
            "known_unclear": sum(s["verdict"] == "unclear" for _, s in known)}


def share(hits, n):
    if not n:
        return f"{hits} of {n}"
    low, high = wilson(hits, n)
    return f"{hits} of {n} ({hits / n * 100:.1f} %, 95 % interval {low * 100:.1f} to {high * 100:.1f} %)"


def report_text(n, repos, by_hand, seed):
    goal = ("There are no corrections, so the goal of 95 % cannot be judged." if not n["first"] else
            f"The goal of at least 95 % confirmed corrections is {'' if n['confirmed'] >= 0.95 * n['first'] else 'not '}"
            "reached (the share itself, not its interval).")
    return f"""# Check of public study notes

Statements from {repos} public repositories were compared with the official docs. The repositories were chosen by a
fixed rule ({by_hand} left out by hand), the statements were drawn at random (seed {seed}). Two checkers judged every
statement; the second one did not see the first verdicts.

- Statements: {n['statements']}. Both checkers gave a clear verdict for {n['clear']}.
- Confirmed corrections (both checkers say outdated or wrong): {share(n['confirmed'], n['statements'])} of all statements.
- Only the statements with two clear verdicts: {share(n['confirmed'], n['clear'])}.
- Corrections of the first checker that the second one confirmed: {share(n['confirmed'], n['first'])}.
  {goal}
- Only the second checker wanted a correction: {n['second_only']}. These do not count as confirmed.
- Same verdict from both checkers (outdated and wrong count as the same): {share(n['same'], n['statements'])}.
- Statements known to be right, mixed in for the second checker: {n['known']}. Judged right: {n['known_right']},
  unclear: {n['known_unclear']}, false alarm: {share(n['known_fix'], n['known'])}.

## Limits

- The Wilson interval treats the statements as independent. Statements from the same repository are alike, so the
  real uncertainty is larger.
- Each repository gives about the same number of statements. The share is not weighted by the size of the notes, and it
  counts only for repositories that fit the rule.
- "Confirmed" means that both checkers see a problem. If their new texts say the same is judged by the reader of the
  owner review. A quote proves that the words stand in the saved document, not that they support the correction.
"""


def code(text):
    """A Markdown code block: names with @ and references with # inside do nothing."""
    return "    " + _clean(text) + "\n"


def project_list(rows):
    out = ["# Suggested corrections\n"]
    for s, first, _ in rows:
        out.append(f"## {_clean(s['file']).replace('`', '')}, line {s['line']}\n\nOld text:\n\n{code(s['text'])}\nNew text:\n\n"
                   f"{code(first['new_text'])}\nQuote from the official docs:\n\n{code(first['quote'])}\nLink:\n\n{code(first['url'])}")
    return "\n".join(out)


def owner_review(rows, known):
    out = ["# For the owner: both checkers side by side\n", "Private: names repositories. Do the two new texts say the same, "
           "and does each quote support it?\n"]
    for s, first, second in rows:
        out.append(f"## {s['id']}: {s['repo']}, {_clean(s['file'])}, line {s['line']} (commit {s['commit'][:7]})\n\nOld text:\n\n{code(s['text'])}")
        for who, e in (("First", first), ("Second", second)):
            out.append(f"{who} checker ({e['verdict']}):\n\n" + "\n".join(code(e[f]) for f in ("new_text", "quote", "url", "reason")))
    out.append("# Known to be right, but the second checker disagrees\n")
    out += [f"{s['verdict']}:\n\n{code(e['text'])}\n{code(s['reason'])}" for e, s in known if s["verdict"] != "right"] or ["None.\n"]
    return "\n".join(out)


def cmd_report(a):
    run = outside_git(a.run)
    print("1. check    both sheets again: complete, unchanged statements, proven quotes")
    items, known = judged(run, outside_git(a.second))
    repos = read_json(run, "repos.json")
    n = numbers(items, known)
    print("2. write    report.md (no names), owner-review.md and lists/ (private, one file per project)")
    rows = [x for x in items if needs_fix(x[1]) and needs_fix(x[2])]
    write(run, "report.md", report_text(n, len({s["repo"] for s, _, _ in items}),
                                        sum(x["reason"].startswith("by hand") for x in repos["left_out"]),
                                        read_json(run, "statements.json")["seed"]), replace=True)
    write(run, "owner-review.md", owner_review(rows, known), replace=True)
    _inside(run, "lists").mkdir(exist_ok=True)
    for old in _inside(run, "lists").glob("*.md"):   # a correction that is no longer confirmed must not stay here
        old.unlink()
    for repo in sorted({s["repo"] for s, _, _ in rows}):
        write(run, f"lists/{repo.replace('/', '__')}.md", project_list([x for x in rows if x[0]["repo"] == repo]))
    print(f"   {n['statements']} statements, {n['confirmed']} confirmed corrections. Nothing was sent.")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="command", required=True)
    for name, func, text in (("repos", cmd_repos, "choose the repositories by the fixed rule"),
                             ("fetch", cmd_fetch, "save the notes at the fixed commits"),
                             ("draw", cmd_draw, "draw the statements with a seed"),
                             ("sheets", cmd_sheets, "write one sheet for each checker"),
                             ("check", cmd_check, "check the filled sheet of one checker"),
                             ("report", cmd_report, "count, and write the report and the lists")):
        c = sub.add_parser(name, help=text)
        c.add_argument("run", help="folder with sheet.json" if name == "check" else "run folder, outside of every git repository")
        c.set_defaults(func=func)
        if name == "draw":
            c.add_argument("--seed", type=int, required=True)
            c.add_argument("--count", type=int, default=50)
        if name in ("sheets", "report"):
            c.add_argument("--second", required=True, help="folder of the second checker, apart from the run folder")
    a = p.parse_args(argv)
    try:
        outside_git(a.run)
        a.func(a)
    except Stop as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
