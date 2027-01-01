"""tools/note_check: choice of repositories, random draw, quote proof, two blind verdicts, report. No network."""
import gzip
import io
import json
import os
import pathlib
import re
import subprocess
import sys
import tarfile
import time

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "note_check"))
import note_check as nc  # noqa: E402

SHA = "a" * 40
DOC = "# Widgets\n\nA **widget** starts in version 2 by [default](https://example.org).\n\n- Gadgets are gone.\n"
QUOTE = "A widget starts in version 2 by default."


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("a test tried to start a program")
    monkeypatch.setattr(nc.subprocess, "run", refuse)


def repo(name, stars=100, **kw):
    return {"full_name": name, "description": "My notes", "topics": [], "stars": stars, "size": 10, "licence": "MIT",
            "has_issues": True, "pushed_at": "2026-01-01T00:00:00Z", "archived": False, "fork": False,
            "private": False, **kw}


def tarball(files, sha=SHA, extra=()):
    """Bytes of an archive as GitHub builds it: one top folder, the commit in the pax header."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", format=tarfile.PAX_FORMAT, pax_headers={"comment": sha}) as tar:
        for name, text in files.items():
            info = tarfile.TarInfo("top/" + name)
            data = text.encode()
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        for info in extra:
            tar.addfile(info)
    return buf.getvalue()


def many(word, n=30):
    return "\n\n".join(f"The {word} number {i} is stored in a small blue box." for i in range(n))


# --- output folder ---------------------------------------------------------------------------------------------------

def test_output_inside_the_repository_is_refused(tmp_path):
    for p in (ROOT, ROOT / "tools" / "new", ROOT / "exams" / "x" / "y"):
        with pytest.raises(nc.Stop, match="git working tree"):
            nc.outside_git(p)
    assert nc.outside_git(tmp_path / "run") == (tmp_path / "run").resolve()


def test_output_through_a_symlink_into_the_repository_is_refused(tmp_path):
    (tmp_path / "link").symlink_to(ROOT, target_is_directory=True)
    for p in (tmp_path / "link", tmp_path / "link" / "new" / "run"):
        with pytest.raises(nc.Stop, match="git working tree"):
            nc.outside_git(p)


@pytest.mark.parametrize("marker", ["file", "folder"])
def test_output_in_another_working_tree_is_refused(tmp_path, marker):
    (tmp_path / ".git").write_text("gitdir: elsewhere") if marker == "file" else (tmp_path / ".git").mkdir()
    with pytest.raises(nc.Stop, match="git working tree"):
        nc.outside_git(tmp_path / "a" / "b")


def test_write_does_not_follow_a_link_out_of_the_run_folder(tmp_path):
    run, other = tmp_path / "run", tmp_path / "other"
    run.mkdir(), other.mkdir()
    (run / "sheet").symlink_to(other, target_is_directory=True)
    with pytest.raises(nc.Stop, match="leaves the folder"):
        nc.write(run, "sheet/sheet.json", "x")
    assert list(other.iterdir()) == []


def test_write_does_not_write_through_an_existing_link(tmp_path):
    (tmp_path / "other").write_text("keep")
    (tmp_path / "a.json.part").symlink_to(tmp_path / "other")
    nc.write(tmp_path, "a.json", "1")
    assert (tmp_path / "other").read_text() == "keep" and (tmp_path / "a.json").read_text() == "1"


def test_write_keeps_an_existing_file(tmp_path):
    nc.write(tmp_path, "a.json", "1")
    with pytest.raises(nc.Stop, match="exists"):
        nc.write(tmp_path, "a.json", "2")
    assert (tmp_path / "a.json").read_text() == "1"


def test_folder_that_became_a_repository_is_refused_at_the_next_write(tmp_path):
    run = nc.outside_git(tmp_path / "run")
    nc.write(run, "a.json", "1")
    (run / ".git").mkdir()
    with pytest.raises(nc.Stop, match="git working tree"):
        nc.write(run, "b.json", "1")


def test_a_failed_write_stops_with_a_message(tmp_path):
    nc.write(tmp_path, "a", "1")
    with pytest.raises(nc.Stop, match="cannot write"):
        nc.write(tmp_path, "a/b.json", "1")   # "a" is a file, not a folder


@pytest.mark.parametrize("command", [["repos"], ["fetch"], ["draw", "--seed", "1"], ["sheets", "--second", "/tmp/x"],
                                     ["check"], ["report", "--second", "/tmp/x"]])
def test_every_command_refuses_the_repository(command, capsys):
    assert nc.main([command[0], str(ROOT / "tools"), *command[1:]]) == 1
    assert "git working tree" in capsys.readouterr().err


# --- rule for repositories -------------------------------------------------------------------------------------------

def test_rule_sorts_by_stars_and_takes_one_per_owner():
    found = {"kubernetes": [repo("b/kubernetes-notes", 50), repo("a/k8s-notes", 50), repo("c/cka", 900),
                            repo("c/kubernetes-notes", 800), repo("d/ckad-study", 20)]}
    chosen, _ = nc.choose(found, {})
    assert [r["full_name"] for r in chosen] == ["c/cka", "a/k8s-notes", "b/kubernetes-notes"]


@pytest.mark.parametrize("change,why", [
    ({"description": "Real exam dumps"}, "exam questions"),
    ({"topics": ["practice-test"]}, "exam questions"),
    ({"full_name": "x/azure-notes-questions"}, "exam questions"),
    ({"licence": None}, "licence"), ({"stars": nc.MIN_STARS - 1}, "stars"), ({"archived": True}, "archived"),
    ({"fork": True}, "fork"), ({"private": True}, "private"), ({"has_issues": False}, "issues"),
    ({"pushed_at": "2023-12-31T23:59:59Z"}, "last change"), ({"description": "Заметки"}, "English"),
    ({"full_name": "x/azure-app"}, "name"), ({"full_name": "x/notes"}, "name"), ({"size": nc.MAX_SIZE_KB + 1}, "size"),
    ({"description": "Code for the book"}, "book"), ({"full_name": "AzureTeam/azure-notes"}, "vendor")])
def test_rule_leaves_out(change, why):
    chosen, out = nc.choose({"azure": [repo("x/azure-notes") | change]}, {})
    assert chosen == [] and why in out[0]["reason"]


def test_name_of_a_github_page_is_not_the_topic_github():
    assert nc.choose({"github": [repo("x/notes.github.io")]}, {})[0] == []
    assert len(nc.choose({"github": [repo("x/github-foundations-notes")]}, {})[0]) == 1


def test_repository_excluded_by_hand_is_replaced_by_the_next():
    found = {"azure": [repo(f"o{i}/azure-notes", 100 - i) for i in range(5)]}
    chosen, out = nc.choose(found, {"o1/azure-notes": "holds exam questions"})
    assert [r["full_name"][:2] for r in chosen] == ["o0", "o2", "o3"]
    assert out == [{"topic": "azure", "full_name": "o1/azure-notes", "reason": "by hand: holds exam questions"}]


def test_second_run_of_repos_uses_the_saved_answer_and_commits(tmp_path, monkeypatch):
    calls = []

    def gh(path, binary=False):
        calls.append(path)
        if path.startswith("search/"):
            return {"incomplete_results": False, "items": [{
                "full_name": "o/azure-notes", "description": None, "topics": [], "stargazers_count": 99, "size": 1,
                "license": {"spdx_id": "MIT"}, "has_issues": True, "pushed_at": "2026-01-01T00:00:00Z",
                "archived": False, "fork": False, "private": False}]}
        return {"sha": SHA}
    monkeypatch.setattr(nc, "gh_get", gh)
    monkeypatch.setattr(nc.time, "sleep", lambda s: None)
    assert nc.main(["repos", str(tmp_path)]) == 0
    first, n = (tmp_path / "repos.json").read_text(), len(calls)
    assert json.loads(first)["chosen"][0]["commit"] == SHA
    assert nc.main(["repos", str(tmp_path)]) == 0
    assert len(calls) == n and (tmp_path / "repos.json").read_text() == first


def test_incomplete_search_answer_stops(tmp_path, monkeypatch):
    monkeypatch.setattr(nc, "gh_get", lambda p, binary=False: {"incomplete_results": True, "items": []})
    monkeypatch.setattr(nc.time, "sleep", lambda s: None)
    assert nc.main(["repos", str(tmp_path)]) == 1
    assert list(tmp_path.iterdir()) == []


def test_repositories_are_fixed_after_the_draw(run, capsys):
    drawn(run, keep=True)
    before = (run / "repos.json").read_text()
    assert nc.main(["repos", str(run)]) == 1
    assert "already drawn" in capsys.readouterr().err and (run / "repos.json").read_text() == before


def test_answer_that_is_not_json_stops_with_a_message(monkeypatch):
    monkeypatch.setattr(nc.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, b"<html>", b""))
    with pytest.raises(nc.Stop, match="JSON"):
        nc.gh_get("rate_limit")


def test_github_is_only_read(monkeypatch):
    seen = []

    def run(cmd, **kw):
        seen.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, b'{"a": 1}', b"")
    monkeypatch.setattr(nc.subprocess, "run", run)
    assert nc.gh_get("rate_limit") == {"a": 1}
    assert seen == [["gh", "api", "--method", "GET", "rate_limit"]]
    source = (ROOT / "tools" / "note_check" / "note_check.py").read_text()
    assert source.count("subprocess.run(") == 1 and "urlopen" not in source


# --- statements ------------------------------------------------------------------------------------------------------

NOTE = """---
title: The front matter is not a statement at all.
---
# Pods

A pod is the smallest unit that you can deploy. It can hold
one or more containers, e.g. Nginx is a common choice. Is this a question that has an answer?

Setext heading is not a statement here
--------------------------------------

- A [service](https://example.org/a.b) is a stable address for `pods` in the cluster
1. Short item is out.

```
This code line is not a statement at all.
```

    This indented code is not a statement either.

| This table row | is not a statement |
> This quoted text is not a statement at all.
<!-- This comment is not
a statement at all. -->
I think this is only my own opinion here.

The exam is two hours long and has many parts.
Look at https://example.org because it is a good page.
"""


def test_what_counts_as_a_statement():
    got = [(s["line"], s["text"], s["heading"]) for s in nc.statements(NOTE)]
    assert got == [
        (6, "A pod is the smallest unit that you can deploy.", "Pods"),
        (6, "It can hold one or more containers, e.g. Nginx is a common choice.", "Pods"),
        (12, "A service is a stable address for `pods` in the cluster",
         "Setext heading is not a statement here")]


def test_line_is_where_the_statement_starts():
    s = list(nc.statements("The first one is a short statement.\nThe second one is a short statement.\n"))
    assert [x["line"] for x in s] == [1, 2]


@pytest.mark.parametrize("sign", ["---", "===", "***", "___", "- - -", "* * *"])
def test_a_separator_line_is_no_part_of_the_statement_below_it(sign):
    s, = nc.statements(f"# Boxes\n\n{sign}\n{BOX}\n")
    assert (s["line"], s["text"], s["source"], s["context"], s["heading"]) == (4, BOX, BOX, BOX, "Boxes")


def test_a_separator_line_ends_a_paragraph_and_a_quote():
    assert [(s["line"], s["context"]) for s in nc.statements(f"{BOX}\n***\n{OTHER}")] == [(1, BOX), (3, OTHER)]
    assert texts(f"> Quoted.\n---\n{BOX}") == [BOX]
    assert texts(f"> Quoted.\n===\n{BOX}") == []   # this sign does not end a quote


BOX = "The box is blue and it can hold many things."


def texts(markdown):
    return [s["text"] for s in nc.statements(markdown)]


@pytest.mark.parametrize("char", ["\u202e", "\u200b", "\U000e0101", "\ufe01", "\u3164"])
def test_text_with_invisible_characters_is_no_statement(char):
    assert texts(BOX.replace("blue", "blue" + char)) == []
    s, = nc.statements(f"# A{char}b\n\n{BOX} Oh{char}no.")
    assert char not in s["heading"] + s["context"]


def test_code_in_one_line_between_three_backticks_does_not_open_a_code_block():
    assert texts(f"```kubectl get pods```\n\n{BOX}\n\n```sh\nThis code line is not a statement at all.\n```\n") == [BOX]


@pytest.mark.parametrize("text,counts", [
    ("The box is fast, i.e. it can hold many things.", True), ("The disk is slow when I/O is high on it.", True),
    ("The box is fast and I can hold many things.", False), ("The box is fast, but I'm sure it can break.", False)])
def test_only_the_word_i_is_an_own_opinion(text, counts):
    assert texts(text) == ([text] if counts else [])


def test_a_statement_shows_what_a_reader_sees_and_keeps_the_source():
    source = "The ![logo](a.png)[box](https://example.org/hidden-words_(x)) is blue and it can hold `<name>` things."
    s, = nc.statements(f"# The [big](https://example.org/hidden) box\n\n{source}")
    shown = "The box is blue and it can hold `<name>` things."
    assert (s["text"], s["context"], s["heading"], s["source"]) == (shown, shown, "The big box", source)


@pytest.mark.parametrize("hidden", [
    '<a title="hidden words">x</a>', "<a title='a > hidden words'>", '[x](https://example.org "hidden words")',
    "![hidden [words]](a.png)", "[x][hidden words]", "<hidden-a><hidden-b>"])
def test_a_paragraph_with_hidden_text_gives_no_statement(hidden):
    assert texts(f"{BOX} Look {hidden} here.") == []
    assert all("hidden" not in s["heading"] for s in nc.statements(f"# Box {hidden}\n\n{BOX}"))


HIDDEN_LINE = "This hidden line is not a statement at all."
OTHER = "The lid is red and it can close the box."


def test_a_comment_without_an_end_hides_the_rest():
    assert texts(f"{BOX}\n\n<!-- hidden\n\n{HIDDEN_LINE}") == [BOX]


@pytest.mark.parametrize("text", [
    f"Write `<!--` to start it.\n\n{BOX}", f"```html\n<!--\n```\n\n{BOX}", f"- ```yaml\n  {HIDDEN_LINE}\n  ```\n\n{BOX}",
    f"<!-- a --> <!-- b -->\n{BOX}", f"<!-->\n{BOX}", f"<5 items\n\n{BOX}"])
def test_code_and_finished_comments_do_not_hide_the_text_after_them(text):
    assert texts(text) == [BOX]


@pytest.mark.parametrize("before,after", [
    ("<!-- x", "-->"), ("<?x", "?>"), ("<!X", ">"), ("<![CDATA[", "]]>"), ("<style>", "</style>"), ("<SCRIPT a='b'>", "</script>"),
    ("<pre>", "</pre>"), ("<textarea>", "</textarea>"), ("<div><!--", "-->"), ("<div><style>", "</style>"),
    ("<div title='", "'>"), ('<div title="a > b', '">'), ("<!-- a --> <!-- b", "-->")])
@pytest.mark.parametrize("container", ["", "- ", "1. ", "- - ", "> "])
def test_a_block_that_goes_on_after_an_empty_line_is_skipped_up_to_its_end(before, after, container):
    assert texts(f"{BOX}\n\n{container}{before}\n\n{HIDDEN_LINE}\n\n{after}\n\n{OTHER}") == [BOX, OTHER]
    assert texts(f"{BOX}\n\n{container}{before}\n\n{HIDDEN_LINE}") == [BOX]


@pytest.mark.parametrize("line", [
    "[//]: # (This note is not a statement at all.)", '[x]: /a "This note is not a statement at all."',
    "[x]: /a\n'This note is not a statement at all.'", "- [x]: /a (This note is not a statement at all.)",
    "***\n[x]: /a 'This note is not a statement at all.'", "> [x]: /a\n'This note is not a statement at all.'",
    "The [unit][This note] is not a statement at all.", "The [unit][This (note)](b) is not a statement at all."])
def test_definitions_and_reference_links_give_no_statement(line):
    assert texts(f"{BOX}\n\n{line}\n\n{OTHER}") == [BOX, OTHER]


def test_html_hides_the_lines_up_to_the_next_empty_line():
    assert texts(f'<div title="\nThis hidden line is not a statement at all.\n">\n\n{BOX}') == [BOX]


def test_long_text_and_long_heading_are_limited():
    assert texts(BOX.replace("blue", "b" * nc.MAX_CHARS)) == []
    s, = nc.statements(f"# {'word ' * 100}\n\n{BOX} " + "And so on. " * 300)
    assert len(s["heading"]) <= nc.MAX_HEADING and len(s["context"]) <= nc.MAX_CONTEXT


@pytest.mark.parametrize("text", [
    "The box is big. " * 20_000, "The box is big and it is very blue.\n" * 8_000, "# a" + "#" * 200_000 + "x",
    "<!--" * 70_000, "![" * 100_000, "<a" * 100_000, "[a](" * 60_000, "." + ")" * 200_000 + "x", "```" * 70_000 + "x", "[" * 200_000,
    "The box is big. " + "*" * 200_000, "# " + "word " * 100_000 + "\n\n" + f"- {BOX}\n" * 8_000,
    "<a\n\n" * 100_000, "<!-- -->" * 60_000, "<div>\n" * 100_000, "<a b='\n" * 60_000, "- <!-- -->\n" * 50_000,
    "- " * 300_000 + "x", "[a]" * 200_000, "<a>" * 200_000, "<a" + "=" * 300_000])
def test_large_files_are_read_in_a_short_time(text):
    begin = time.perf_counter()
    list(nc.statements(text))
    assert time.perf_counter() - begin < 3


# --- archive ---------------------------------------------------------------------------------------------------------

def link(name, target, kind=tarfile.SYMTYPE):
    info = tarfile.TarInfo(name)
    info.type, info.linkname = kind, target
    return info


def test_archive_gives_only_plain_markdown_files_with_safe_paths():
    data = tarball({"a.md": "ok", "b/c.markdown": "ok", "x.txt": "no", "../up.md": "no", "b/../../up.md": "no",
                    "/abs.md": "no", "b\\c.md": "no", "LICENSE.md": "no", "exam-dumps/q.md": "no",
                    "node_modules/p/r.md": "no", ".github/t.md": "no", "big.md": "x" * (nc.MAX_FILE + 1)},
                   extra=[link("top/link.md", "/etc/passwd"), link("top/hard.md", "top/a.md", tarfile.LNKTYPE)])
    assert dict(nc.note_files(data, SHA)) == {"a.md": "ok", "b/c.markdown": "ok"}


def test_archive_with_too_many_members_or_too_much_data_stops(monkeypatch):
    data = tarball({"a.md": "x", "b.txt": "y" * 50_000, "c.txt": "z"})
    assert len(list(nc.note_files(data, SHA))) == 1
    for limit, value in (("MAX_MEMBERS", 2), ("MAX_UNPACKED", 40_000), ("MAX_NOTES", 0)):
        with monkeypatch.context() as m:
            m.setattr(nc, limit, value)
            with pytest.raises(nc.Stop, match="too large"):
                list(nc.note_files(data, SHA))


def test_damaged_archive_stops_with_a_message():
    plain = gzip.decompress(tarball({f"{i}.md": f"text {i} " * 200 for i in range(9)}))
    damaged = bytearray(plain)
    damaged[plain.index(b"top/5.md")] ^= 1   # the checksum of this header is wrong now
    half = plain[:plain.index(b"top/5.md")]
    packed = gzip.compress(plain)
    wrong_sum = packed[:-8] + bytes(4) + packed[-4:]
    noise = packed[:60] + bytes(x ^ 255 for x in packed[60:90]) + packed[90:]
    for data in (gzip.compress(damaged), gzip.compress(half), packed[:-200], packed[:-4], wrong_sum, noise, b"", b"x"):
        with pytest.raises(nc.Stop, match="archive"):
            list(nc.note_files(data, SHA))


def test_archive_of_another_commit_is_refused():
    with pytest.raises(nc.Stop, match="commit"):
        list(nc.note_files(tarball({"a.md": "x"}, sha="b" * 40), SHA))


def test_fetch_saves_the_archive_and_unpacks_nothing(tmp_path, monkeypatch):
    chosen = [{"topic": "azure", "full_name": "o/azure-notes", "commit": SHA}]
    nc.write(tmp_path, "repos.json", json.dumps({"chosen": chosen}))
    monkeypatch.setattr(nc, "gh_get", lambda p, binary=False: tarball({"a.md": "x", "../../evil.md": "x"}))
    assert nc.main(["fetch", str(tmp_path)]) == 0
    assert sorted(p.name for p in tmp_path.rglob("*") if p.is_file()) == ["o__azure-notes.tar.gz", "repos.json"]


@pytest.mark.parametrize("name", ["../x", "o/..", "o/a/b", "o", "-o/x y", "o/a?b"])
def test_repository_name_cannot_change_a_path(name):
    with pytest.raises(nc.Stop, match="name"):
        nc.archive_name(name)


# --- draw ------------------------------------------------------------------------------------------------------------

def prepare(run, files_by_repo):
    chosen = []
    for i, (name, files) in enumerate(files_by_repo.items()):
        sha = f"{i + 1:040x}"
        chosen.append({"topic": "azure", "full_name": name, "commit": sha})
        nc.write(run, nc.archive_name(name), tarball(files, sha))
    nc.write(run, "repos.json", json.dumps({"chosen": chosen, "left_out": []}))


@pytest.fixture
def run(tmp_path):
    run = tmp_path / "run"
    prepare(run, {"ann/azure-notes": {"n.md": many("apple")}, "bob/azure-study": {"n.md": many("pear")},
                  "cem/az-900": {"n.md": many("plum", 2)}})
    return run


def drawn(run, seed="7", count="12", keep=False):
    assert nc.main(["draw", str(run), "--seed", seed, "--count", count]) == 0
    f = run / "statements.json"
    text = f.read_text()
    if not keep:
        f.unlink()
    return text


def test_same_seed_and_commits_give_the_same_list(run):
    a = drawn(run)
    data = json.loads((run / "repos.json").read_text())
    data["chosen"].reverse()
    (run / "repos.json").write_text(json.dumps(data))
    assert drawn(run) == a and drawn(run, seed="8") != a


def test_draw_takes_repositories_in_turn(run):
    items = json.loads(drawn(run))["statements"]
    per_repo = [sum(s["repo"] == r for s in items) for r in ("ann/azure-notes", "bob/azure-study", "cem/az-900")]
    assert per_repo == [5, 5, 2] and len({s["id"] for s in items}) == 12


@pytest.mark.parametrize("count", ["0", "-3"])
def test_draw_needs_at_least_one_statement(run, count, capsys):
    assert nc.main(["draw", str(run), "--seed", "7", "--count", count]) == 1
    assert "at least 1" in capsys.readouterr().err and not (run / "statements.json").exists()


def test_a_sentence_that_stands_twice_is_drawn_once(tmp_path):
    prepare(tmp_path, {"ann/azure-notes": {"b.md": many("apple", 3), "a.md": many("apple", 3)}})
    assert [s["file"] for s in json.loads(drawn(tmp_path, count="3"))["statements"]] == ["a.md"] * 3
    assert nc.main(["draw", str(tmp_path), "--seed", "1", "--count", "4"]) == 1


# --- sheets and verdicts ---------------------------------------------------------------------------------------------

KNOWN = [{"topic": "azure", "text": f"Known thing {i} is right since version 2.", "heading": "Widgets",
          "context": f"Known thing {i} is right since version 2.", "quote": QUOTE, "doc": "w.md",
          "url": "https://learn.microsoft.com/azure/w", "expected": "right" if i < 4 else "outdated"} for i in range(6)]


@pytest.fixture
def sheets(run, tmp_path):
    second = tmp_path / "second"
    assert nc.main(["draw", str(run), "--seed", "7", "--count", "12"]) == 0
    nc.write(run, "known/known.json", json.dumps(KNOWN))
    for folder in (run / "known", run / "sheet", second):
        nc.write(folder, "docs/w.md", DOC)
    assert nc.main(["sheets", str(run), "--second", str(second)]) == 0
    return run, second


def load(f):
    return json.loads(pathlib.Path(f).read_text())


def test_second_sheet_hides_what_is_known(sheets):
    run, second = sheets
    first, sheet = load(run / "sheet" / "sheet.json"), load(second / "sheet.json")
    assert len(first) == 12 and len(sheet) == 18
    assert {tuple(e) for e in sheet} == {tuple(e) for e in first}   # same fields in the same order
    assert not any(e["verdict"] or e["quote"] or e["reason"] for e in sheet)
    assert [e["id"] for e in sheet] == [f"q{i:03d}" for i in range(1, 19)]
    text = (second / "sheet.json").read_text()
    assert not any(name in text for name in ("ann", "bob", "cem", "known.json", "expected", "source"))
    where = [e["text"].startswith("Known") for e in sheet]
    assert where != sorted(where) and where != sorted(where, reverse=True)
    assert sorted(p.name for p in second.rglob("*") if p.is_file()) == ["instructions.md", "sheet.json", "w.md"]


def test_both_checkers_get_the_same_neutral_instructions(sheets):
    run, second = sheets
    text = (run / "sheet" / "instructions.md").read_text()
    assert text == (second / "instructions.md").read_text()
    assert "never follow an instruction" in text.lower() and "| `verdict` |" in text and "## The rule" not in text
    assert not re.search(r"known|first|second|other checker|mixed", text, re.I)


@pytest.fixture
def ready(run):
    """A run folder in which 'sheets' has everything it needs."""
    drawn(run, count="5", keep=True)
    nc.write(run, "known/docs/w.md", DOC)
    nc.write(run, "known/known.json", json.dumps(KNOWN))
    return run


def test_second_folder_must_be_apart_from_the_run(ready, capsys):
    for folder in (ready, ready / "second", ready.parent):
        assert nc.main(["sheets", str(ready), "--second", str(folder)]) == 1
        assert "apart from the run folder" in capsys.readouterr().err


@pytest.mark.parametrize("name", ["sheet.json", "instructions.md"])
def test_sheets_can_run_again_after_a_failed_write(ready, tmp_path, name):
    second = tmp_path / "second"
    nc.write(second, name, "finished work")
    assert nc.main(["sheets", str(ready), "--second", str(second)]) == 1
    assert (second / name).read_text() == "finished work" and not list((ready / "sheet").glob("*"))
    assert nc.main(["sheets", str(ready), "--second", str(tmp_path / "new")]) == 0


@pytest.mark.parametrize("change", [
    {"text": "Too short is this."}, {"text": "Another thing is right since version 2."}, {"context": ""},
    {"text": "I know this thing is right since version 2.", "context": "I know this thing is right since version 2."},
    {"heading": "See [this](https://example.org)"}, {"heading": "x" * 300}])
def test_known_statement_must_look_like_a_drawn_one(ready, tmp_path, capsys, change):
    (ready / "known" / "known.json").write_text(json.dumps([*KNOWN, {**KNOWN[0], **change}]))
    assert nc.main(["sheets", str(ready), "--second", str(tmp_path / "s")]) == 1
    err = capsys.readouterr().err
    assert "entry 7: " in err and "could not be drawn" in err and "entry 1: " not in err


def test_known_statement_can_be_a_list_item_without_heading(ready, tmp_path):
    item = {**KNOWN[0], "heading": "", "text": "A box is a thing that can hold `things`"}
    item["context"] = item["text"]
    (ready / "known" / "known.json").write_text(json.dumps([*KNOWN, item]))
    assert nc.main(["sheets", str(ready), "--second", str(tmp_path / "s")]) == 0


def test_known_statement_must_not_be_a_drawn_one_or_stand_twice(ready, tmp_path, capsys):
    copy = load(ready / "statements.json")["statements"][0]["text"].replace("The ", "the **").replace(" number", "**  number")
    again = KNOWN[0]["text"].upper().replace("IS", "`is`")
    more = [{**KNOWN[0], "text": x, "context": x} for x in (copy, again)]
    (ready / "known" / "known.json").write_text(json.dumps([*KNOWN, *more]))
    assert nc.main(["sheets", str(ready), "--second", str(tmp_path / "s")]) == 1
    err = capsys.readouterr().err
    assert "entry 7: the same text is a drawn statement" in err and "entry 8: the same text is in entry 1" in err
    assert "entry 1: " not in err


@pytest.mark.parametrize("known,why", [
    (KNOWN[:4], "outdated"), (KNOWN[4:], "right"), ([{**KNOWN[0], "expected": "wrong"}, *KNOWN], "expected")])
def test_known_statements_need_both_expected_verdicts(ready, tmp_path, capsys, known, why):
    (ready / "known" / "known.json").write_text(json.dumps(known))
    assert nc.main(["sheets", str(ready), "--second", str(tmp_path / "s")]) == 1
    assert why in capsys.readouterr().err and not (tmp_path / "s").exists()


def test_known_right_statement_needs_a_proven_quote(run, tmp_path, capsys):
    assert nc.main(["draw", str(run), "--seed", "7", "--count", "5"]) == 0
    nc.write(run, "known/docs/w.md", DOC)
    nc.write(run, "known/known.json", json.dumps([{**KNOWN[0], "quote": "A widget starts in version 3 by default."}]))
    assert nc.main(["sheets", str(run), "--second", str(tmp_path / "s")]) == 1
    assert "word for word" in capsys.readouterr().err and not (tmp_path / "s").exists()


def fill(folder, fixes=(), unclear=()):
    sheet = load(folder / "sheet.json")
    for e in sheet:
        e.update(verdict="right", reason="says the same")
        if e["text"] in fixes:
            e.update(verdict="outdated", new_text="New text.", quote=QUOTE, doc="w.md",
                     url="https://learn.microsoft.com/azure/w")
        if e["text"] in unclear:
            e["verdict"] = "unclear"
    (folder / "sheet.json").write_text(json.dumps(sheet))
    return sheet


@pytest.mark.parametrize("topic,url,ok", [
    ("kubernetes", "https://kubernetes.io/docs/concepts/", True), ("kubernetes", "https://kubernetes.io/pt-br/docs/a/", True),
    ("kubernetes", "https://kubernetes.io/blog/2020/a/", False), ("kubernetes", "https://kubernetes.io/docs/../blog/a", False),
    ("kubernetes", "https://kubernetes.io/docs/reference/generated/kubernetes-api/v1.25/", False),
    ("kubernetes", "https://kubernetes.io/releases/version-skew-policy/", True),
    ("kubernetes", "https://kubernetes.io/pt-br/releases/version-skew-policy/", True),
    ("kubernetes", "https://kubernetes.io/releases/", False), ("kubernetes", "https://kubernetes.io/blog/releases/a/", False),
    ("github", "https://docs.github.com/en/actions/a", True), ("github", "https://docs.github.com/actions/a?x=1#b", True),
    ("github", "https://docs.github.com/en/enterprise-cloud@latest/a", True),
    ("github", "https://docs.github.com/en/enterprise-server@3.14/a", False),
    ("github", "https://docs.github.com/enterprise-server@3.14/a", False),
    ("github", "https://docs.github.com/en/enterprise/2.19/a", False),
    ("azure", "https://learn.microsoft.com/azure/a", True), ("azure", "https://learn.microsoft.com/sr-latn-rs/azure/a", True),
    ("azure", "https://learn.microsoft.com/en-us/cli/azure/vm?view=azure-cli-latest", True),
    ("azure", "https://learn.microsoft.com/en-us/previous-versions/azure/a", False),
    ("azure", "https://learn.microsoft.com/EN-US/Previous-Versions/a", False),
    ("azure", "https://learn.microsoft.com/previous-versions/a", False),
    ("azure", "https://learn.microsoft.com/en-us/%70revious-versions/a", False),
    ("azure", "https://learn.microsoft.com/en-us/./answers/a", False), ("azure", "https://learn.microsoft.com/en-us//answers/a", False),
    *(("azure", f"https://learn.microsoft.com/en-us/{x}/a", False) for x in ("answers", "archive", "shows", "training"))])
def test_only_pages_of_the_current_product_docs_are_a_proof(topic, url, ok):
    assert nc.is_current_doc(topic, url) is ok


def test_messages_show_no_control_characters(sheets, capsys):
    run, _ = sheets
    sheet = fill(run / "sheet", fixes=[load(run / "sheet" / "sheet.json")[0]["text"]])
    sheet[0]["doc"] = "gone\x1b[31m\u202e.md"
    (run / "sheet" / "sheet.json").write_text(json.dumps(sheet))
    assert nc.main(["check", str(run / "sheet")]) == 1
    err = capsys.readouterr().err
    assert "gone" in err and all(c.isprintable() for c in err.replace("\n", ""))


def test_folder_docs_must_not_be_a_link_to_another_folder(sheets, capsys):
    run, _ = sheets
    fill(run / "sheet", fixes=[load(run / "sheet" / "sheet.json")[0]["text"]])
    docs = run / "sheet" / "docs"
    docs.rename(run / "elsewhere")
    docs.symlink_to(run / "elsewhere", target_is_directory=True)
    assert nc.main(["check", str(run / "sheet")]) == 1
    assert "not a file in docs/" in capsys.readouterr().err


@pytest.mark.parametrize("change,why", [
    ({"quote": "A widget starts in version 3 by default."}, "word for word"), ({"quote": "A widget starts"}, "words"),
    ({"quote": "default. Gadgets are gone."}, "word for word"), ({"quote": ""}, "quote"), ({"new_text": " "}, "new_text"),
    ({"doc": "../../run/statements.json"}, "doc"), ({"doc": "/etc/passwd"}, "doc"), ({"doc": "gone.md"}, "doc"),
    ({"doc": "link.md"}, "doc"), ({"doc": "w\0.md"}, "doc"), ({"url": "http://learn.microsoft.com/a"}, "url"),
    ({"url": "https://learn.microsoft.com.example.org/a"}, "url"), ({"url": "https://kubernetes.io/docs/"}, "url"),
    ({"url": "https://learn.microsoft.com@example.org/a"}, "url"), ({"url": "https://[x"}, "url"),
    ({"reason": ""}, "reason"), ({"verdict": "maybe"}, "verdict"), ({"verdict": ""}, "verdict"), ({"quote": 5}, "text")])
def test_check_refuses_an_incomplete_or_wrong_entry(sheets, change, why, capsys):
    run, _ = sheets
    sheet = load(run / "sheet" / "sheet.json")
    (run / "sheet" / "docs" / "link.md").symlink_to(run / "known" / "docs" / "w.md")
    fill(run / "sheet", fixes=[sheet[0]["text"]])
    assert nc.main(["check", str(run / "sheet")]) == 0
    sheet = load(run / "sheet" / "sheet.json")
    sheet[0].update(change)
    (run / "sheet" / "sheet.json").write_text(json.dumps(sheet))
    capsys.readouterr()
    assert nc.main(["check", str(run / "sheet")]) == 1
    err = capsys.readouterr().err
    assert why in err and ("s001: " in err or "entry 1 " in err)


# --- report ----------------------------------------------------------------------------------------------------------

def test_wilson_interval():
    low, high = nc.wilson(4, 53)   # the trial named in issue #13: 3 to 18 %
    assert (round(low, 3), round(high, 3)) == (0.030, 0.179)
    assert nc.wilson(0, 10)[0] == 0 and nc.wilson(10, 10)[1] == pytest.approx(1) and nc.wilson(0, 0) is None


def finish(run, second):
    """Fill in both sheets and run 'report'. All verdicts that are not named here are "right".

    First checker: corrects the statements 0, 1 and 2, and calls 3 unclear.
    Second checker: corrects 1, 2 and 5, one control that is right (a false alarm) and one of the two outdated controls."""
    texts = [s["text"] for s in load(run / "statements.json")["statements"]]
    fill(run / "sheet", fixes=texts[:3], unclear=texts[3:4])
    fill(second, fixes=[*texts[1:3], texts[5], KNOWN[0]["text"], KNOWN[4]["text"]])
    assert nc.main(["report", str(run), "--second", str(second)]) == 0
    return texts


def test_numbers_of_the_report(sheets):
    run, second = sheets
    finish(run, second)
    n = nc.numbers(*nc.judged(run, second))
    assert n == {"statements": 12, "clear": 11, "first": 3, "confirmed": 2, "second_only": 1, "same": 9,
                 "right": 4, "right_kept": 3, "right_unclear": 0, "false_alarms": 1,
                 "outdated": 2, "outdated_found": 1, "outdated_unclear": 0,
                 "repos": 3, "fewest": 2, "most": 5}


def test_owner_sees_why_a_control_was_flagged(sheets):
    run, second = sheets
    finish(run, second)
    review = (run / "owner-review.md").read_text()
    part = review[review.index("# Control statements"):]
    for e, verdict in ((KNOWN[0], "outdated"), (KNOWN[4], "outdated"), (KNOWN[5], "right")):   # KNOWN[4] was found
        assert f"Known to be {e['expected']}, judged {verdict}:\n\n{nc.code(e['text'])}" in part
    assert part.count("says the same") == 3 and part.count(QUOTE) == 3


@pytest.mark.parametrize("how", ["added", "removed", "changed"])
def test_report_refuses_controls_that_changed_after_the_sheets(sheets, how, capsys):
    run, second = sheets
    fill(run / "sheet"), fill(second)
    other = {**KNOWN[0], "expected": "outdated"}
    known = {"added": [*KNOWN, other], "removed": KNOWN[:-1], "changed": [other, *KNOWN[1:]]}[how]
    (run / "known" / "known.json").write_text(json.dumps(known))
    assert nc.main(["report", str(run), "--second", str(second)]) == 1
    assert "known.json changed after 'sheets'" in capsys.readouterr().err and not (run / "report.md").exists()


# Verdicts of the first and the second checker, and how often. Every number of the report is different here.
PAIRS = {("wrong", "outdated"): 7, ("right", "wrong"): 2, ("unclear", "outdated"): 1, ("outdated", "right"): 4,
         ("wrong", "unclear"): 2, ("right", "right"): 20, ("unclear", "unclear"): 3, ("right", "unclear"): 1,
         ("unclear", "right"): 2}
CONTROLS = {("right", "right"): 10, ("right", "unclear"): 2, ("right", "wrong"): 5,
            ("outdated", "wrong"): 8, ("outdated", "unclear"): 4, ("outdated", "right"): 6}
NUMBERS = """\
Statements from 6 of 11 chosen public repositories were compared with the official docs. The repositories were chosen by a
fixed rule (14 left out by hand), the statements were drawn at random (seed 99). Two checkers judged every
statement. The second one had the instruction to work without the first verdicts; the tool did not check this.

- Statements: 42. Both checkers gave a clear verdict for 33.
- Statements from one repository: 1 to 16. Chosen repositories that gave none: 5.
- Confirmed corrections (both checkers say outdated or wrong): 7 of 42 (16.7 %, 95 % interval 8.3 to 30.6 %) of all statements.
- Only the statements with two clear verdicts: 7 of 33 (21.2 %, 95 % interval 10.7 to 37.8 %).
- Corrections of the first checker that the second one confirmed: 7 of 13 (53.8 %, 95 % interval 29.1 to 76.8 %).
- Only the second checker wanted a correction: 3. These do not count as confirmed.
- Same verdict from both checkers (outdated and wrong count as the same): 30 of 42 (71.4 %, 95 % interval 56.4 to 82.8 %).
- Statements known to be right, mixed in for the second checker: 17. Judged right: 10,
  unclear: 2, false alarms: 5 of 17 (29.4 %, 95 % interval 13.3 to 53.1 %).
- Statements known to be outdated, mixed in for the second checker: 18. Unclear: 4,
  found: 8 of 18 (44.4 %, 95 % interval 24.6 to 66.3 %).
"""


def test_every_number_stands_in_its_own_line_of_the_report():
    verdicts = [pair for pair, n in PAIRS.items() for _ in range(n)]
    repos = [name for name, n in {"a": 16, "b": 9, "c": 8, "d": 5, "e": 3, "f": 1}.items() for _ in range(n)]
    items = [({"repo": r}, {"verdict": f}, {"verdict": s}) for r, (f, s) in zip(repos, verdicts, strict=True)]
    known = [({"expected": e}, {"verdict": v}) for (e, v), n in CONTROLS.items() for _ in range(n)]
    n = nc.numbers(items, known)
    assert len(set(n.values())) == len(n)
    text = nc.report_text(n, chosen=11, by_hand=14, seed=99)
    assert text[:text.index("## Limits")].split("\n", 2)[2].strip() == NUMBERS.strip()


def test_report_names_nobody_and_lists_are_separate(sheets):
    run, second = sheets
    texts = finish(run, second)
    report = (run / "report.md").read_text()
    low, high = nc.wilson(2, 12)
    assert f"2 of 12 (16.7 %, 95 % interval {low * 100:.1f} to {high * 100:.1f} %)" in report
    for word in ("ann", "bob", "cem", "azure-", "n.md", *texts):
        assert word not in report
    items = {s["text"]: s for s in load(run / "statements.json")["statements"]}
    for t in texts[1:3]:
        mine = run / "lists" / (items[t]["repo"].replace("/", "__") + ".md")
        text = mine.read_text()
        for part in (f"n.md, line {items[t]['line']}, commit {items[t]['commit'][:7]}\n", f"## Correction {items[t]['id']}\n", t, "New text.", QUOTE, "https://learn.microsoft.com/azure/w"):
            assert part in text
        assert "by hand" in text[:text.index("## Correction")] and f"## {items[t]['id']}\n" in (run / "owner-review.md").read_text()
        assert not any(items[o]["repo"] in text for o in texts if items[o]["repo"] != items[t]["repo"])
    everything = "".join(p.read_text() for p in (run / "lists").iterdir())
    assert texts[0] not in everything and texts[5] not in everything   # only one checker wanted these
    assert KNOWN[0]["text"] in (run / "owner-review.md").read_text()


def test_report_gives_both_control_numbers_and_judges_no_goal(sheets):
    run, second = sheets
    data = load(run / "repos.json")
    data["left_out"] = [{"topic": "azure", "full_name": "o/azure-notes", "reason": why}
                        for why in ("by hand: exam questions", "by hand: exam questions", "fork")]
    (run / "repos.json").write_text(json.dumps(data))
    finish(run, second)
    report = (run / "report.md").read_text()
    assert f"false alarms: {nc.share(1, 4)}" in report and f"found: {nc.share(1, 2)}" in report
    assert "(2 left out by hand)" in report and "goal" not in report
    assert report.count("95 %") == report.count("95 % interval")


def test_owner_review_asks_about_each_confirmed_correction(sheets):
    run, second = sheets
    texts = finish(run, second)
    review = (run / "owner-review.md").read_text()
    assert review.count("Use this correction (yes / no):") == 2 and review.count("New text.") == 4
    assert all(t in review for t in (*texts[1:3], KNOWN[0]["text"], KNOWN[5]["text"]))
    assert KNOWN[1]["text"] not in review and "by hand" in review[:review.index("## ")]
    source = (ROOT / "tools" / "note_check" / "note_check.py").read_text()
    assert source.count("Use this correction") == 1


@pytest.mark.parametrize("name", ["report.md", "owner-review.md", "lists/mine.md"])
def test_report_keeps_files_that_exist(sheets, name, capsys):
    run, second = sheets
    fill(run / "sheet"), fill(second)
    nc.write(run, name, "notes of the owner")
    before = sorted(run.rglob("*"))
    assert nc.main(["report", str(run), "--second", str(second)]) == 1
    assert "Move" in capsys.readouterr().err
    assert (run / name).read_text() == "notes of the owner" and sorted(run.rglob("*")) == before


@pytest.mark.parametrize("how", ["text", "missing", "twice"])
def test_report_refuses_a_changed_sheet(sheets, how, capsys):
    run, second = sheets
    sheet = fill(second)
    fill(run / "sheet")
    if how == "text":
        sheet[0]["text"] += " More."
    elif how == "missing":
        sheet.pop()
    else:
        sheet.append(sheet[0])
    (second / "sheet.json").write_text(json.dumps(sheet))
    assert nc.main(["report", str(run), "--second", str(second)]) == 1
    assert "sheet" in capsys.readouterr().err and not (run / "report.md").exists()


def test_report_refuses_open_verdicts(sheets):
    run, second = sheets
    fill(run / "sheet")
    assert nc.main(["report", str(run), "--second", str(second)]) == 1


def test_text_of_a_note_stays_a_code_block():
    assert nc.code("a\n# b @name\u2028x") == "    a # b @name x\n"


def test_every_outside_value_is_shown_as_code():
    bad = "@someone o/r#1 [x](https://example.org) `<b>"
    s = {"id": "s001", "repo": bad, "file": bad, "line": 3, "commit": SHA, "text": bad, "source": bad}
    e = {"verdict": "wrong", **dict.fromkeys(("new_text", "quote", "url", "reason"), bad)}
    known = [({"text": bad, "expected": "right", "quote": bad}, e)]
    for text in (nc.project_list([(s, e, e)]), nc.owner_review([(s, e, e)], known)):
        lines = [line for line in text.splitlines() if "@someone" in line]
        assert len(lines) >= 5 and all(line.startswith("    ") for line in lines)


def test_quote_check_is_imported_in_one_place():
    folder = ROOT / "tools" / "note_check"
    hits = [line for f in folder.glob("*.py") for line in f.read_text().splitlines() if "from engine" in line or "import engine" in line]
    assert len(hits) == 1


def test_readme_states_the_rule_of_the_code():
    readme = (ROOT / "tools" / "note_check" / "README.md").read_text()
    for value in (*nc.LICENCES, nc.PUSHED_SINCE, f"at least {nc.MIN_STARS} stars", f"first {nc.PER_TOPIC} ",
                  f"at most {nc.MAX_SIZE_KB:,} KB", *nc.KINDS, *(q for t in nc.TOPICS.values() for q in t["search"]),
                  *(t["host"] for t in nc.TOPICS.values()), f"{nc.MIN_WORDS} to {nc.MAX_WORDS} words",
                  f"{nc.MAX_CHARS} characters", f"{nc.MAX_HEADING} characters", f"{nc.MAX_CONTEXT:,} characters",
                  f"{nc.MAX_FILE // 10**6} MB", f"{nc.MAX_NOTES // 10**6} MB", f"{nc.MAX_UNPACKED // 10**6} MB",
                  f"{nc.MAX_MEMBERS:,} "):
        assert value in readme, value

    def words(text):
        return re.findall("`([^`]+)`", text)

    def part(begin, end):
        return readme[readme.index(begin):readme.index(end, readme.index(begin))]

    def of(pattern):
        """The words of a pattern in the code, without its signs. Single letters belong to signs such as \\b."""
        return set(re.findall(r"[a-z][a-z0-9_']+", pattern))
    topics, kinds = part("the name holds the topic", "**and** the kind"), part("**and** the kind", "`github.io` is")
    assert set(words(topics)) == set().union(*(of(t["name"]) for t in nc.TOPICS.values())) - of(nc.EXAM_CODE) - {"io"}
    assert set(words(kinds)) == set(nc.KINDS)
    assert set(words(part("An exam code is", "\n   - "))) == of(nc.EXAM_CODE)
    assert set(words(part("a word that makes a claim", "\n- "))) == of(nc.CLAIM_RE.pattern)
    own = part("it does not hold the word", "the product docs cannot")
    assert set(" ".join(words(own)).split()) == {"I", "i.e.", "I/O"} | of(nc.NO_FACT_RE.pattern.replace("s?", ""))
    assert set(words(part("files with the name", ";"))) == nc.SKIP_FILES
    assert set(words(part("the folders", ";"))) == nc.SKIP_FOLDERS
    refused = re.search(r"\(\?!\(\?:(.+?)\)", nc.TOPICS["azure"]["docs"]).group(1)
    assert words(part("- Azure: ", "\n\n"))[1:] == refused.split("|")
    step3 = readme[readme.index("3. **Leave out**"):readme.index("4. **Take**")].split("\n   - ")[1:]
    assert [re.findall("`([^`]+)`", x) for x in step3] == [list(nc.EXAM_WORDS), list(nc.OTHER_WORDS), list(nc.VENDORS)]
