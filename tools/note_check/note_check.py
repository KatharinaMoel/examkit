#!/usr/bin/env python3
"""Check random statements from public study notes against the official docs.

Popular study notes can go out of date, and learners cannot see where. This tool prepares the work of two
independent checkers and counts what they found.

It chooses repositories by a fixed rule, draws statements with a fixed seed, writes one sheet per checker and
checks that each quote stands in the saved document. The results are report.md without names, and private files
that name repositories: owner-review.md and lists/. It only reads from GitHub, sends nothing and asks no AI: the
checkers are people or agent sessions that fill in files.

The second checker also gets control statements. Their right verdict is known before, so they show how well this
checker works. Nobody tells the checkers about them. In the code and the files they are called "known".

Each command does one step. All files go to the run folder or to the folder of the second checker, both outside of
every git working tree.
README.md next to this file has the rules, the file formats and the order of the steps.

Usage: python3 tools/note_check/note_check.py <command> <folder> [options]
"""
import argparse
import bisect
import collections
import gzip
import hashlib
import io
import itertools
import json
import math
import pathlib
import re
import subprocess
import sys
import tarfile
import time
import unicodedata
import urllib.parse
import zlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from engine.validate import QUOTE_MIN_WORDS, quote_in_text  # noqa: E402  (used only in quote_error)

# The rule for repositories. README.md explains it; change both together, and never after a run has started.
# "docs" is the path of a page that counts as a proof, see is_current_doc(). It can start with a language such as /en/.
# "?+" keeps the language once it has matched and never tries again without it. With a plain "?", "/en/enterprise/..." would
# pass: "en" would count as the first folder, and only the first folder is checked.
TOPICS = {
    "kubernetes": {"search": ("kubernetes notes", "kubernetes study", "kubernetes cheatsheet", "cka", "ckad"),
                   "name": r"kubernetes|k8s|cka|ckad|cks|kcna", "host": "kubernetes.io",
                   "docs": r"(?:/[a-z]{2}(?:-[a-z]{2})?)?/(?:docs/(?!reference/generated/kubernetes-api/)|releases/).+"},
    "github": {"search": ("github notes", "github study", "github cheatsheet", "github foundations",
                          "github certification"),
               "name": r"github(?!\.io)|gh-?[0-9]{3}", "host": "docs.github.com",
               "docs": r"(?:/[a-z]{2}(?=/))?+(?:/enterprise-cloud@latest(?=/))?+/(?!enterprise/)[^@]+"},
    "azure": {"search": ("azure notes", "azure study", "azure cheatsheet", "az-900", "az-104"),
              "name": r"azure|(?:az|ai|dp|sc)-?[0-9]{3}", "host": "learn.microsoft.com",
              "docs": r"(?:/[a-z]{2}(?:-[a-z]+)?-[a-z]{2}(?=/))?+/(?!(?:previous-versions|answers|archive|shows|events|"
                      r"community|training|credentials|samples|users|collections|plans)(?:/|$)).+"},
}
KINDS = ("note", "notes", "study", "cheatsheet", "cheatsheets", "cheat-sheet", "cheat-sheets", "certification")
EXAM_CODE = r"cka|ckad|cks|kcna|(?:az|ai|dp|sc|gh)-?[0-9]{3}"
LICENCES = ("MIT", "Apache-2.0", "CC-BY-4.0", "CC-BY-SA-4.0", "CC0-1.0", "Unlicense")
PUSHED_SINCE, MIN_STARS, MAX_SIZE_KB, PER_TOPIC = "2024-01-01", 10, 200_000, 3
EXAM_WORDS = ("dump", "question", "quiz", "mock", "practice test", "practice exam", "exercise", "examtopics", "answers")
EXAM_RE = re.compile("|".join(EXAM_WORDS).replace(" ", "[-_ ]?"), re.I)
VENDORS = ("microsoft", "azure", "github", "kubernetes")   # official course material is not a study note of a learner
OTHER_WORDS = ("book", "published", "release", "plugin")
OTHER_RE = re.compile(rf"(?<![a-z])(?:{'|'.join(OTHER_WORDS)})s?(?![a-z])", re.I)

# Limits for large archives, in bytes and entries. MAX_NOTES counts only the notes.
MAX_UNPACKED, MAX_MEMBERS, MAX_NOTES = 1_000_000_000, 100_000, 10_000_000

# What counts as a statement.
MIN_WORDS, MAX_WORDS, MAX_FILE = 6, 60, 1_000_000
MAX_CHARS, MAX_HEADING, MAX_CONTEXT = 600, 200, 1500
SKIP_FILES = {"license", "licence", "contributing", "code_of_conduct", "changelog", "security", "support"}
SKIP_FOLDERS = {".github", "node_modules", "vendor", "third_party"}
CLAIM_RE = re.compile(r"\b(?:is|are|was|were|can|cannot|must|may|will|has|have|does|do|uses|provides|allows|"
                      r"requires|supports|runs|creates)\b", re.I)
# Own opinions, and statements about an exam or a course: the product docs cannot settle them.
# The word I has its own rule: "i.e." and "I/O" are something else.
NO_FACT_RE = re.compile(r"\b(?:(?-i:(?<![/.])I(?!/|\.\w))|my|we|our|let's|exams?|certifications?|certified|courses?|"
                        r"study guides?)\b", re.I)
# A point, then maybe closing marks and white space; the next sentence starts with a capital letter or a digit.
SENTENCE_RE = re.compile(r"[.!?][\"')\]*_`]*\s+(?=[\"'(\[*_`]*[A-Z0-9])")
SHORT_RE = re.compile(r"\b(?:e\.g|i\.e|etc|vs|approx|no)\.\s*$", re.I)
# The target of a link. One pair of brackets inside is allowed.
TARGET = r"\]\([^\s()]*(?:\([^\s()]*\)[^\s()]*)*\)"
# Markup that is left after _visible(): link titles, pictures, HTML tags with more than a name or directly in a row.
HIDDEN_RE = re.compile(r"\]\(|!\[|><|<[/!?a-z](?![\w-]{0,29}\s?/?>)", re.I)
# A link to a definition "[text][name]", and the definition "[name]: address". Python code such as "a[0][1]" looks the same.
REFERENCE_RE = re.compile(r"\]\[|\]:")
# HTML that goes on after an empty line, each kind with its end. A plain tag ends at the ">" that is not in an attribute.
OPEN_RE = re.compile(r"<(?:!--|!\[CDATA\[|[!?]|(?:pre|script|style|textarea)(?![\w-])|[/a-z])", re.I)
OPEN_ENDS = {"<!--": "-->", "<![cdata[": r"\]\]>", "<!": ">", "<?": r"\?>", "<pre": "</pre", "<script": "</script",
             "<style": "</style", "<textarea": "</textarea"}
TAG_RE = re.compile(r"""<(?:=\s*(?:"[^"]*"|'[^']*'|(?!["'\s]))|[^=>])*+>""")
BLANK = "\u115f\u1160\u2800\u3164\uffa0"   # Python calls these printable, but they look like a space

VERDICTS = ("right", "outdated", "wrong", "unclear")
EXPECTED = ("right", "outdated")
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
    root = outside_git(folder)   # again for each file: the folder can become a repository between two steps
    target = (root / name).resolve()
    if not target.is_relative_to(root):
        raise Stop(f"'{name}' leaves the folder '{folder}'")
    return target


def write(folder, name, content, replace=False):
    target = _inside(folder, name)
    if target.exists() and not replace:
        raise Stop(f"'{target}' exists. It may hold finished work, so it is not replaced: use a new folder.")
    part = target.with_name(target.name + ".part")   # a stopped write never looks like a finished file
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        part.unlink(missing_ok=True)   # it can be a link to a file somewhere else
        part.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
        part.replace(target)
    except OSError as e:
        raise Stop(f"cannot write '{target}': {e}") from e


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
    if binary:
        return r.stdout
    try:
        return json.loads(r.stdout)
    except ValueError as e:
        raise Stop(f"the answer of GitHub to '{path}' is not JSON: {e}") from e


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


class _Unpacked:
    """The unpacked bytes of an archive, piece by piece. It stops when there are too many."""

    def __init__(self, data):
        self.file, self.left = gzip.GzipFile(fileobj=io.BytesIO(data)), MAX_UNPACKED

    def read(self, size):
        piece = self.file.read(size)
        self.left -= len(piece)
        if self.left < 0:
            raise _too_large("MB of data", MAX_UNPACKED // 10**6)
        return piece


class _Member(tarfile.TarInfo):
    """tarfile takes a broken header for the end of the archive. Then files would be missing without an error."""

    @classmethod
    def fromtarfile(cls, tar):
        try:
            return super().fromtarfile(tar)
        except tarfile.EOFHeaderError:   # the regular end
            raise
        except tarfile.HeaderError as e:
            raise Stop(f"an archive is damaged: {e}") from e


def _too_large(what, limit):
    return Stop(f"an archive is too large: more than {limit:,} {what}. Write its repository into exclude.txt, "
                "see step 5 of the rule in README.md.")


def note_files(data, commit):
    """Yield (path, text) of the Markdown files in an archive. Nothing is unpacked to the disk, so no path can escape."""
    notes = 0
    unpacked = _Unpacked(data)
    try:
        with tarfile.open(fileobj=unpacked, mode="r|", tarinfo=_Member) as tar:
            if tar.pax_headers.get("comment") != commit:
                raise Stop(f"an archive does not hold the commit {commit}")
            for count, member in enumerate(tar, 1):
                if count > MAX_MEMBERS:
                    raise _too_large("entries", MAX_MEMBERS)
                path = member.name.partition("/")[2]   # without the top folder that GitHub adds
                if member.isreg() and member.size <= MAX_FILE and _safe_note(path):
                    notes += member.size
                    if notes > MAX_NOTES:
                        raise _too_large("MB of notes", MAX_NOTES // 10**6)
                    yield path, tar.extractfile(member).read().decode("utf-8", errors="replace")
        while unpacked.read(1 << 16):   # only at its very end gzip compares the checksum
            pass
    except (tarfile.TarError, zlib.error, EOFError, OSError, ValueError, LookupError, ArithmeticError,
            RecursionError) as e:
        raise Stop(f"an archive cannot be read: {e}") from e


def cmd_fetch(a):
    print("1. fetch    save the archive of each fixed commit; nothing is unpacked or run")
    for i, r in enumerate(read_json(a.run, "repos.json")["chosen"], 1):
        name = archive_name(r["full_name"])
        if not re.fullmatch(r"[0-9a-f]{40}", r["commit"]):
            raise Stop("repos.json: a commit is not a full commit id")
        if not _inside(a.run, name).exists():
            data = gh_get(f"repos/{r['full_name']}/tarball/{r['commit']}", binary=True)
            print(f"   entry {i} of repos.json, {r['topic']}: ", end="", flush=True)
            count = sum(1 for _ in note_files(data, r["commit"]))
            write(a.run, name, data)
            print(f"{count} Markdown files")


# --- statements ------------------------------------------------------------------------------------------------------

def _visible(text):
    """Links as a reader sees them, and no pictures."""
    return re.sub(rf"\[([^\[\]]*){TARGET}", r"\1", re.sub(rf"!\[[^\[\]]*{TARGET}", "", text))


def _invisible(c):
    """Control characters, marks such as variation selectors, and letters that look like a space."""
    return not c.isprintable() or unicodedata.category(c)[0] == "M" or c in BLANK


def _clean(text):
    return " ".join("".join(" " if _invisible(c) else c for c in text).split())


def _shown(text, limit):
    """The visible text, cut after ``limit`` characters. Empty when a part of it may be hidden from a reader."""
    visible = _visible(text)
    if REFERENCE_RE.search(text) or HIDDEN_RE.search(visible):
        return ""
    return _clean(_clean(visible)[:limit])


def _html_end(text, position, one_line):
    """Where the HTML that starts here ends. With ``one_line`` it ends with its line, else at the next empty line.

    A comment or a tag that is still open there is first followed to its own end. Without an end it hides the rest."""
    stop = re.compile(rf"{'\\n' if one_line else '\\n[ \\t]*\\n'}|{OPEN_RE.pattern}", re.I)
    while found := stop.search(text, position):
        if found.group()[0] == "\n":
            return found.start()
        end = OPEN_ENDS.get(found.group().lower())
        closed = (re.compile(end, re.I).search(text, found.start() + 2) if end    # + 2: "<!-->" is a whole comment
                  else TAG_RE.match(text, found.start()))
        if not closed:
            break
        position = closed.end()
    return len(text)


def _blocks(markdown):
    """Yield (visible heading, is list item, [(line number, text), ...]) for paragraphs and list items."""
    markdown = re.sub(r"\r\n?", "\n", markdown)
    lines = markdown.split("\n")
    start = 0
    if lines[0].strip() == "---" and "---" in (x.strip() for x in lines[1:]):   # front matter
        start = [x.strip() for x in lines].index("---", 1) + 1
    # fence: the signs that opened the current code block. quoted: the line before belongs to a quote. item: the block is a
    # list item. html_end: where the HTML that is skipped ends in the file.
    heading, fence, quoted, item, block, html_end, next_line = "", "", False, False, [], 0, 0
    for number, line in enumerate(lines, 1):
        position, next_line = next_line, next_line + len(line) + 1   # where this line and the next one start in the file
        if number <= start or position < html_end:
            continue
        text = line.strip()
        bullet = re.match(r"(?:(?:[*+-]|\d+[.)])\s+(?:\[[ xX]\]\s+)?)*", text).group()
        mark = re.match(r"`{3,}(?=[^`]*$)|~{3,}", text[len(bullet):])   # code between backticks in one line opens no block
        if fence:
            if mark and mark.group().startswith(fence) and not text.strip(fence[0]):
                fence = ""
            continue
        underline, separator = re.fullmatch(r"=+|-+", text), re.fullmatch(r"([*_-])(?:\s*\1){2,}", text)
        if block and underline:   # the line under a heading
            heading, block = _shown(" ".join(t for _, t in block), MAX_HEADING), []
            continue
        if underline or separator:
            if block:
                yield heading, item, block
                block = []
            quoted = quoted and not separator   # "===" does not end a quote
            continue
        inside = text[re.match(r"(?:(?:>|(?:[*+-]|\d+[.)])\s)\s*)*", text).end():]   # without the signs of lists and quotes
        html = inside.startswith("<")
        if html:
            kind = OPEN_RE.match(inside)   # None for a text such as "<5 items"
            one_line = inside != text or bool(kind) and kind.group().lower() in OPEN_ENDS
            end = _html_end(markdown, position + len(line.rstrip()) - len(inside), one_line)
            html = inside == text or end >= next_line   # HTML inside one line of a list is text with tags
            html_end = end if html else 0
        head = re.match(r"#{1,6}\s+", text)
        # a line directly below a quote belongs to it, also without the sign
        quoted = bool(text) and not (head or mark or bullet) and (quoted or text[0] == ">")
        code = not block and not bullet and re.match(r" {4}|\t", line)
        if block and (head or mark or bullet or html or quoted or not text or text[0] == "|"):
            yield heading, item, block
            block = []
        if html or quoted:
            continue
        if mark:
            fence = mark.group()
        elif head:
            heading = _shown(text[head.end():].rstrip("# \t"), MAX_HEADING)
        elif text and not code and text[0] != "|":
            if not block:
                item = bool(bullet)
            block.append((number, text[len(bullet):]))
    if block:
        yield heading, item, block


def is_statement(text, item):
    """Does a sentence count? The conditions have the order of the list in README.md."""
    plain = re.sub(r"[*_`]", "", text).strip()
    words = sum(any(c.isalnum() for c in w) for w in plain.split())
    return bool(
        MIN_WORDS <= words <= MAX_WORDS and len(text) <= MAX_CHARS
        and all(c.isascii() for c in plain if c.isalpha()) and "://" not in plain
        and not any(map(_invisible, text)) and not HIDDEN_RE.search(text) and " | " not in plain
        and CLAIM_RE.search(plain)
        and (re.search(r"[.!][\"')\]]*$", plain) or item and plain[-1:] not in "?:")
        and not NO_FACT_RE.search(plain))


def statements(markdown):
    """Yield {line, text, source, heading, context} for every statement. README.md says what counts as one.

    ``source`` is the sentence with its markup, for the author of the notes. Checkers only get the visible text."""
    for heading, item, block in _blocks(markdown):
        whole, offsets = "", []
        for _, text in block:
            offsets.append(len(whole))
            whole += text + " "
        context = _shown(whole, MAX_CONTEXT)
        if not context:
            continue
        # SHORT_RE gets only the end of the sentence: the whole text each time takes too long in a large block.
        cuts = [0] + [m.end() for m in SENTENCE_RE.finditer(whole)
                      if not SHORT_RE.search(whole[max(0, m.start() - 8):m.end()])] + [len(whole)]
        for begin, end in zip(cuts, cuts[1:]):
            source = whole[begin:end].strip()
            text = " ".join(_visible(source).split())
            if is_statement(text, item):
                yield {"line": block[bisect.bisect_right(offsets, begin) - 1][0], "text": text, "source": source,
                       "heading": heading, "context": context}


def cmd_draw(a):
    if a.count < 1:
        raise Stop("--count must be at least 1")
    print(f"1. read     find the statements in the saved archives (seed {a.seed})")
    per_repo = []
    for r in read_json(a.run, "repos.json")["chosen"]:
        f = _inside(a.run, archive_name(r["full_name"]))
        if not f.exists():
            raise Stop("an archive is missing: run 'fetch' first")
        unique = {}
        for path, text in note_files(f.read_bytes(), r["commit"]):
            for s in statements(text):
                if s["text"] not in unique or path < unique[s["text"]]["file"]:   # the first file by name counts
                    unique[s["text"]] = {"topic": r["topic"], "repo": r["full_name"], "commit": r["commit"],
                                         "file": path, **s}
        print(f"   {r['topic']}: {len(unique)} statements")
        per_repo.append(sorted(unique.values(), key=lambda s: rank(a.seed, s["repo"], s["commit"], s["file"], s["text"])))
    print(f"2. draw     take {a.count}, one repository after the other, so that no large one dominates")
    per_repo.sort(key=lambda found: rank(a.seed, found[0]["repo"]) if found else "")
    turns = [s for row in itertools.zip_longest(*per_repo) for s in row if s]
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


def is_current_doc(topic, url):
    """Does the address look like a page of the current product docs? Old versions, blogs and user questions prove nothing.

    This checks only the host and the path. A person must check "?view=" and the text of the page."""
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return False
    # A browser changes "/../", "//" and "%70" before it opens the page, so the pattern would see another path.
    return bool(parts.scheme == "https" and parts.netloc == TOPICS[topic]["host"]
                and re.fullmatch(r"[a-z0-9/._@-]+", parts.path, re.I | re.A) and not re.search(r"/[/.]", parts.path)
                and re.fullmatch(TOPICS[topic]["docs"], parts.path, re.I))


def proof_errors(e, folder):
    """Problems with quote, document and link of one entry. The document must be in <folder>/docs/."""
    errors = []
    if not is_current_doc(e["topic"], e["url"]):
        errors.append(f"url must be a page of the current product docs on https://{TOPICS[e['topic']]['host']}/")
    docs = pathlib.Path(folder).resolve() / "docs"   # not resolved itself: a link to another folder must not pass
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


def can_be_drawn(e):
    """Would the tool find exactly this statement in a note? Else a checker could see that it is a control."""
    head = f"# {e['heading']}\n\n" if e["heading"] else ""
    return any(all(s[f] == e[f] for f in ("text", "heading", "context"))
               for bullet in ("", "- ") for s in statements(head + bullet + e["context"]))


def _same_text(text):
    """A sentence without case, markup, signs and spaces, to find the same one in another form."""
    return re.sub(r"[\W_]+", "", text).lower()


def read_known(run, drawn):
    """The control statements, called "known", each with its expected verdict.

    Stop when a field or one of the two expected verdicts is missing, or when a statement has no proof, could not come from
    the draw, stands twice or is also a drawn one."""
    known = read_json(run, "known/known.json")
    if problem := _shape_error(known, (*GIVEN, "quote", "doc", "url", "expected")):
        raise Stop(f"known.json {problem}")
    errors = [f"no entry has the expected verdict '{x}'" for x in EXPECTED if x not in {e["expected"] for e in known}]
    seen = {_same_text(s["text"]): "is a drawn statement" for s in drawn}
    for i, e in enumerate(known, 1):
        found = proof_errors(e, run / "known")
        if (same := _same_text(e["text"])) in seen:
            found.append(f"the same text {seen[same]}")
        seen.setdefault(same, f"is in entry {i}")
        if e["expected"] not in EXPECTED:
            found.append(f"expected must be one of {', '.join(EXPECTED)}")
        if not can_be_drawn(e):
            found.append("could not be drawn from a note. 'text' must be a sentence of 'context', without links, and "
                         "follow the rule in README.md, 'What counts as a statement'")
        errors += [f"entry {i}: {x}" for x in found]
    if errors:
        raise Stop("known.json:\n  " + "\n  ".join(errors))
    return known


def instructions():
    """The same text for both checkers, from README.md. It must not say that there are control statements."""
    readme = pathlib.Path(__file__).with_name("README.md").read_text(encoding="utf-8")
    return "# How to fill in a sheet" + readme.split("\n## How to fill in a sheet")[1].split("\n## ")[0]


def cmd_sheets(a):
    if a.run.is_relative_to(a.second) or a.second.is_relative_to(a.run):
        raise Stop("--second must be a folder apart from the run folder: the second checker must not see the first "
                   "one's work")
    drawn = read_json(a.run, "statements.json")
    print("1. known    prove the statements with a known verdict (known/known.json)")
    known = read_known(a.run, drawn["statements"])
    print("2. sheets   one for each checker; the second one is mixed and has its own numbers")
    blank = dict.fromkeys(ANSWER, "")
    mixed = sorted([(s["id"], s) for s in drawn["statements"]] + [(f"k{i:03d}", e) for i, e in enumerate(known, 1)],
                   key=lambda x: rank(drawn["seed"], "second", x[1]["text"], x[0]))
    # New number -> old one, for example q001 -> k003. The old numbers would show which statements are controls.
    key = {f"q{i:03d}": original for i, (original, _) in enumerate(mixed, 1)}
    written = []
    try:
        for folder, name, content in (
                (a.run, "sheet/sheet.json",
                 dump([{"id": s["id"], **{f: s[f] for f in GIVEN}, **blank} for s in drawn["statements"]])),
                (a.run, "sheet/instructions.md", instructions()),
                (a.second, "sheet.json", dump([{"id": q, **{f: s[f] for f in GIVEN}, **blank}
                                               for q, (_, s) in zip(key, mixed)])),
                (a.second, "instructions.md", instructions()),
                (a.run, "second-key.json", dump({"ids": key, "known": known}))):
            write(folder, name, content)
            written.append(_inside(folder, name))
    except BaseException:
        for f in written:   # only files of this call, so that the command can run again
            f.unlink()
        raise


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
    """([(statement, first, second)], [(known entry, second)]). Stop when a sheet is not the one we wrote."""
    drawn = {s["id"]: s for s in read_json(run, "statements.json")["statements"]}
    saved = read_json(run, "second-key.json")
    if read_json(run, "known/known.json") != saved["known"]:
        raise Stop("known.json changed after 'sheets'. The second sheet was made with the old entries, which are saved in "
                   "second-key.json: put them back.")
    known, key = {f"k{i:03d}": e for i, e in enumerate(saved["known"], 1)}, saved["ids"]
    wanted = {"first": drawn, "second": {q: {**drawn, **known}[i] for q, i in key.items()}}
    answers = {}
    for who, folder in (("first", pathlib.Path(run) / "sheet"), ("second", second)):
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
    right, outdated = ([group(s) for e, s in known if e["expected"] == x] for x in EXPECTED)
    per_repo = collections.Counter(s["repo"] for s, _, _ in items).values()
    return {"statements": len(items), "repos": len(per_repo), "fewest": min(per_repo), "most": max(per_repo),
            "clear": sum("unclear" not in (f["verdict"], s["verdict"]) for _, f, s in items),
            "first": sum(needs_fix(f) for _, f, _ in items),
            "confirmed": sum(needs_fix(f) and needs_fix(s) for _, f, s in items),
            "second_only": sum(needs_fix(s) and not needs_fix(f) for _, f, s in items),
            "same": sum(group(f) == group(s) for _, f, s in items),
            "right": len(right), "right_kept": right.count("right"), "right_unclear": right.count("unclear"),
            "false_alarms": right.count("fix"),
            "outdated": len(outdated), "outdated_found": outdated.count("fix"),
            "outdated_unclear": outdated.count("unclear")}


def share(hits, n):
    if not n:
        return f"{hits} of {n}"
    low, high = wilson(hits, n)
    return f"{hits} of {n} ({hits / n * 100:.1f} %, 95 % interval {low * 100:.1f} to {high * 100:.1f} %)"


def report_text(n, chosen, by_hand, seed):
    return f"""# Check of public study notes

Statements from {n['repos']} of {chosen} chosen public repositories were compared with the official docs. The repositories were chosen by a
fixed rule ({by_hand} left out by hand), the statements were drawn at random (seed {seed}). Two checkers judged every
statement. The second one had the instruction to work without the first verdicts; the tool did not check this.

- Statements: {n['statements']}. Both checkers gave a clear verdict for {n['clear']}.
- Statements from one repository: {n['fewest']} to {n['most']}. Chosen repositories that gave none: {chosen - n['repos']}.
- Confirmed corrections (both checkers say outdated or wrong): {share(n['confirmed'], n['statements'])} of all statements.
- Only the statements with two clear verdicts: {share(n['confirmed'], n['clear'])}.
- Corrections of the first checker that the second one confirmed: {share(n['confirmed'], n['first'])}.
- Only the second checker wanted a correction: {n['second_only']}. These do not count as confirmed.
- Same verdict from both checkers (outdated and wrong count as the same): {share(n['same'], n['statements'])}.
- Statements known to be right, mixed in for the second checker: {n['right']}. Judged right: {n['right_kept']},
  unclear: {n['right_unclear']}, false alarms: {share(n['false_alarms'], n['right'])}.
- Statements known to be outdated, mixed in for the second checker: {n['outdated']}. Unclear: {n['outdated_unclear']},
  found: {share(n['outdated_found'], n['outdated'])}.

## Limits

- The Wilson interval treats the statements as independent. Statements from the same repository are alike, so the
  real uncertainty is larger.
- The statements were taken from the repositories in turn. The share is not weighted by the size of the notes, and it
  counts only for repositories that fit the rule.
- "Confirmed" means that both checkers see a problem. If their new texts say the same is judged by the reader of the
  owner review. A quote proves that the words stand in the saved document, not that they support the correction.
"""


def code(text):
    """A Markdown code block: names with @ and references with # inside do nothing."""
    return "    " + _clean(text) + "\n"


def project_list(rows):
    out = ["# Suggested corrections\n",
           "Private draft. It was written before the owner said yes or no, and no command changes it later. For each \"no\" in\n"
           "owner-review.md, delete the correction with the same number here by hand. Then delete these lines too.\n"]
    for s, first, _ in rows:
        out.append(f"## Correction {s['id']}\n")
        for title, value in (("File", f"{s['file']}, line {s['line']}, commit {s['commit'][:7]}"), ("Old text", s["source"]),
                             ("New text", first["new_text"]), ("Quote from the official docs", first["quote"]),
                             ("Link", first["url"])):
            out.append(f"{title}:\n\n{code(value)}")
    return "\n".join(out)


def owner_review(rows, known):
    out = ["# For the owner: both checkers side by side\n",
           "Private: names repositories. Do the two new texts say the same, and does each quote support it?\n"
           "The answers are only for you: no command reads them or sends anything.\n"
           "The files in lists/ already hold every correction below. After a \"no\", delete the one with the same number there\n"
           "by hand.\n"]
    for s, first, second in rows:
        place = f"{s['repo']}, {s['file']}, line {s['line']}, commit {s['commit'][:7]}"
        out.append(f"## {s['id']}\n\n{code(place)}\nOld text:\n\n{code(s['source'])}")
        for who, e in (("First", first), ("Second", second)):
            out.append(f"{who} checker ({e['verdict']}):\n\n"
                       + "\n".join(code(e[f]) for f in ("new_text", "quote", "url", "reason")))
        out.append("Use this correction (yes / no):\n")
    out.append("# Control statements\n\nAll except those that are known to be right and were judged right. Each one: the statement, "
               "the quote that\nproves the known verdict, the reason of the second checker. Is the reason the right one?\n")
    out += [f"Known to be {e['expected']}, judged {s['verdict']}:\n\n{code(e['text'])}\n{code(e['quote'])}\n{code(s['reason'])}"
            for e, s in known if (e["expected"], s["verdict"]) != ("right", "right")] or ["None.\n"]
    return "\n".join(out)


def cmd_report(a):
    for name in ("report.md", "owner-review.md", "lists"):
        if _inside(a.run, name).exists():
            raise Stop(f"'{name}' exists and may hold your notes. Move report.md, owner-review.md and lists/ to "
                       "another folder outside of every repository, then run 'report' again.")
    print("1. check    both sheets again: complete, unchanged statements, proven quotes")
    items, known = judged(a.run, a.second)
    repos = read_json(a.run, "repos.json")
    n = numbers(items, known)
    print("2. write    report.md (no names), owner-review.md and lists/ (private, one file per project)")
    rows = [x for x in items if needs_fix(x[1]) and needs_fix(x[2])]
    write(a.run, "report.md", report_text(n, len(repos["chosen"]),
                                          sum(x["reason"].startswith("by hand") for x in repos["left_out"]),
                                          read_json(a.run, "statements.json")["seed"]))
    write(a.run, "owner-review.md", owner_review(rows, known))
    for repo in sorted({s["repo"] for s, _, _ in rows}):
        write(a.run, f"lists/{repo.replace('/', '__')}.md", project_list([x for x in rows if x[0]["repo"] == repo]))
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
        a.run = outside_git(a.run)
        if "second" in a:
            a.second = outside_git(a.second)
        a.func(a)
    except Stop as e:
        # names and values from files of others can hold control characters that change what the terminal shows
        print("ERROR: " + "".join(c if c.isprintable() or c == "\n" else " " for c in str(e)), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
