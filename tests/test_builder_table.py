"""The table import of the browser builder (builder/trainer.py).

The expected cards are written by hand: a comparison with the command line build cannot see swapped
columns, because both ways use the same code. All cards are made up for these tests.
"""
import hashlib
import json
import pathlib
import re
import subprocess
import sys
import unicodedata

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from builder import trainer  # noqa: E402

LINK = "https://example.org/garden"

# name: (pasted text, [(question, answer, proof)], [(row, problem code)], [(row, note code)])
TABLES = {
    "german_header_umlauts_windows_line_ends": (
        "Frage\tAntwort\tQuelle\tZitat\r\n"
        f"Was frisst der Käfer?\tGrüne Blätter\t{LINK}\tDer Käfer frisst grüne Blätter.\r\n"
        f"Wie heißt die Straße?\tÖlmühlenweg\t{LINK}\t\r\n"
        "Wie viele Füße hat er?\tsechs\t\t\r\n",
        [("Was frisst der Käfer?", "Grüne Blätter", "quote"), ("Wie heißt die Straße?", "Ölmühlenweg", "link"),
         ("Wie viele Füße hat er?", "sechs", "none")], [], []),
    "columns_in_another_order": (
        "Source link\tAnswer\tQuote\tQuestion\n"
        f"{LINK}\tblue\tThe gate is blue.\tWhich colour has the gate?\n"
        "\tthree\t\tHow many steps are there?\n",
        [("Which colour has the gate?", "blue", "quote"), ("How many steps are there?", "three", "none")], [], []),
    "no_header_and_empty_rows": (
        "\n\nWhat is kept in the shed?\ttools\n\t\n   \t  \nWhat is on the roof?\tmoss\n\n\n",
        [("What is kept in the shed?", "tools", "none"), ("What is on the roof?", "moss", "none")], [],
        [(None, "empty_rows")]),
    "empty_cells": (
        "Question\tAnswer\tLink\n"
        "Who waters the plants?\t\t\n"
        "\tthe neighbour\t\n"
        f"\t\t{LINK}\n"
        "When is the gate open?\tat noon\t\n",
        [("When is the gate open?", "at noon", "none")],
        [(2, "answer_empty"), (3, "question_empty"), (4, "question_empty"), (4, "answer_empty")], []),
    "line_breaks_in_quoted_cells": (
        "Question\tAnswer\n"
        '"Name two tools.\nOne line each."\t"rake\nspade"\n'
        '"What does the sign say?\n(all of it)"\t"It says ""Keep out"".\nNothing else."\n'
        "What is next to it?\t\n",
        [("Name two tools.\nOne line each.", "rake\nspade", "none"),
         ("What does the sign say?\n(all of it)", 'It says "Keep out".\nNothing else.', "none")],
        [(4, "answer_empty")], []),
    "quote_marks_that_are_text": (
        '"Compost" means what?\trotted plants\n'
        'What is written on the door?\t"Welcome"\n'
        'What is a 5" pot?\t"small" pot\n'
        '"Open\tthe lid\n',
        [('"Compost" means what?', "rotted plants", "none"), ("What is written on the door?", '"Welcome"', "none"),
         ('What is a 5" pot?', '"small" pot', "none"), ('"Open', "the lid", "none")], [], []),
    "double_questions": (
        "Question\tAnswer\n"
        "Where is the café?\tat the corner\n"
        "Where is the café?\tat the corner\n"
        "Where  is the\u00a0café? \tat the corner\n"
        + unicodedata.normalize("NFD", "Where is the café?") + "\tin the park\n"
        "What is the symbol Co?\tcobalt\n"
        "What is the symbol CO?\tcarbon monoxide\n",
        [("Where is the café?", "at the corner", "none"), ("What is the symbol Co?", "cobalt", "none"),
         ("What is the symbol CO?", "carbon monoxide", "none")],
        [(5, "double_other")], [(3, "double_same"), (4, "double_same")]),
    "formulas": (
        "Question\tAnswer\tLink\n"
        "What is the sum?\t=SUM(A1:A3)\t\n"
        "=A2\tfour\t\n"
        f'Where is the map?\ton the wall\t=HYPERLINK("{LINK}")\n'
        "What is the result?\t= 5\t\n"
        "What does the arrow mean?\t=> it follows\t\n"
        "How cold is it?\t-5 degrees\t\n",
        [("What is the result?", "= 5", "none"), ("What does the arrow mean?", "=> it follows", "none"),
         ("How cold is it?", "-5 degrees", "none")],
        [(2, "formula"), (3, "formula"), (4, "formula")], []),
    "other_columns_and_a_source_without_link": (
        "No.\tFRAGE:\tThema\tAntwort\tQuelle\n"
        "1\tWas wächst am Zaun?\tGarten\tEfeu\tGartenheft, Seite 3\n"
        f"2\tWas wächst im Topf?\tGarten\tMinze\t{LINK}\n",
        [("Was wächst am Zaun?", "Efeu", "none"), ("Was wächst im Topf?", "Minze", "link")], [],
        [(1, "column_ignored"), (1, "column_ignored"), (2, "no_link")]),
    "broken_rows": (
        "Name two flowers.\trose\n"
        "and tulip\n"
        "What is in the box?\tseeds\t\t\tbulbs\n"
        "What is in the can?\twater\t\t\t\t\n",
        [("Name two flowers.", "rose", "none"), ("What is in the can?", "water", "none")],
        [(2, "one_cell"), (3, "too_many_cells")], []),
}


def test_there_are_ten_tables():
    assert len(TABLES) == 10


@pytest.mark.parametrize("name", TABLES)
def test_untidy_table(name):
    text, cards, problems, notes = TABLES[name]
    got = trainer.read_table(text)
    assert [(c["q"], c["a"], c["proof"]) for c in got["cards"]] == cards
    assert [(p["row"], p["code"]) for p in got["problems"]] == problems
    assert [(n["row"], n["code"]) for n in got["notes"]] == notes


@pytest.mark.parametrize("language, word", [("en", "Row"), ("de", "Zeile")])
@pytest.mark.parametrize("name", TABLES)
def test_every_problem_and_note_names_its_row(name, language, word):
    got = trainer.read_table(TABLES[name][0], language)
    for item in got["problems"] + got["notes"]:
        assert "{" not in item["text"]
        if item["row"]:
            assert item["text"].startswith(f"{word} {item['row']}:"), item


@pytest.mark.parametrize("text, code", [
    ("", "nothing_pasted"), (" \n\t\n", "nothing_pasted"),
    ("Question\tAnswer\n", "only_header"),
    ("one\ntwo\n", "one_column"),
    ("Question\tMeaning\nWhat is it?\ta gate\n", "column_missing"),
    ("Meaning\tAnswer\nWhat is it?\ta gate\n", "column_missing"),
    ("Question\tAnswer\tSource\tLink\nWhat is it?\ta gate\t\t\n", "column_twice"),
])
def test_table_that_cannot_be_read_gives_no_cards_and_one_problem(text, code):
    got = trainer.read_table(text)
    assert got["cards"] == [] and [p["code"] for p in got["problems"]] == [code]


def test_vocabulary_row_is_not_taken_for_column_names():
    got = trainer.read_table("Antwort\tanswer\nFrage\tquestion\nQuelle\tsource\n")
    assert [(c["q"], c["a"]) for c in got["cards"]] == [("Antwort", "answer"), ("Frage", "question"), ("Quelle", "source")]


def test_single_letters_name_columns_only_as_a_pair():
    assert [c["q"] for c in trainer.read_table("a\tein\nthe\tder\n")["cards"]] == ["a", "the"]
    assert [c["q"] for c in trainer.read_table("A\tQ\nfour\tWhat is two and two?\n")["cards"]] == ["What is two and two?"]


def test_missing_column_names_the_cell_that_was_found():
    got = trainer.read_table("a\tAnswer\nfour\tWhat is two and two?\n")
    assert [p["code"] for p in got["problems"]] == ["column_missing"] and "“Answer”" in got["problems"][0]["text"]


@pytest.mark.parametrize("title", ["My garden", "My garden\t\t", "\tMy garden\t"])
def test_title_above_the_column_names_is_ignored(title):
    got = trainer.read_table(f"\n{title}\n\nAnswer\tQuestion\tTopic\nblue\tWhich colour has the gate?\tgate\n\tWho is there?\n")
    assert [(c["row"], c["q"], c["a"]) for c in got["cards"]] == [(5, "Which colour has the gate?", "blue")]
    assert [(p["row"], p["code"]) for p in got["problems"]] == [(6, "answer_empty")]
    assert [(n["row"], n["code"]) for n in got["notes"]] == [(2, "title_ignored"), (4, "column_ignored"), (None, "empty_rows")]
    assert "My garden" in got["notes"][0]["text"]


@pytest.mark.parametrize("above", [["My garden"], ["My garden", "Spring"], ["My garden\t\t", "\tSpring"]])
def test_up_to_two_title_rows_above_the_column_names_are_ignored(above):
    got = trainer.read_table("\n".join([*above, "", "Answer\tQuestion", "blue\tWhich colour has the gate?", "\tWho is there?"]))
    names = len(above) + 2
    assert [(c["row"], c["q"], c["a"]) for c in got["cards"]] == [(names + 1, "Which colour has the gate?", "blue")]
    assert [(p["row"], p["code"]) for p in got["problems"]] == [(names + 2, "answer_empty")]
    assert [(n["row"], n["code"]) for n in got["notes"]] == [
        *[(row, "title_ignored") for row in range(1, names - 1)], (None, "empty_rows")]
    for note, line in zip(got["notes"], above):
        assert f"“{line.strip()}”" in note["text"] and f"row {names}." in note["text"]


def test_column_names_below_three_title_rows_are_a_card():
    got = trainer.read_table("one\ntwo\nthree\nquestion\tanswer\nfour\tvier\n")
    assert [c["q"] for c in got["cards"]] == ["question", "four"] and got["notes"] == []
    assert [(p["row"], p["code"]) for p in got["problems"]] == [(1, "one_cell"), (2, "one_cell"), (3, "one_cell")]


@pytest.mark.parametrize("pair", [("front", "back"), ("back", "front"), ("question", "answer")])
@pytest.mark.parametrize("title", ["", "My words\n"])
def test_word_list_with_a_pair_of_column_names_keeps_all_cards(title, pair):
    words = [("left", "right"), pair, ("up", "down")]
    text = title + "".join(f"{q}\t{a}\n" for q, a in words)
    got = trainer.read_table(text)
    assert [(c["q"], c["a"]) for c in got["cards"]] == words and got["notes"] == []
    assert ids(text) == {q: "q-" + hashlib.sha256(q.encode()).hexdigest()[:12] for q, _ in words}


def test_column_names_in_the_last_row_below_a_full_row_are_a_card():
    got = trainer.read_table("left\tright\nfront\tback\n")
    assert [(c["q"], c["a"]) for c in got["cards"]] == [("left", "right"), ("front", "back")] and got["notes"] == []


def test_title_and_column_names_without_cards():
    got = trainer.read_table("My garden\nQuestion\tAnswer\n")
    assert [p["code"] for p in got["problems"]] == ["only_header"] and [n["code"] for n in got["notes"]] == ["title_ignored"]


def test_title_is_a_problem_when_a_full_row_stands_above_the_column_names():
    got = trainer.read_table("My garden\nWhich colour has the gate?\tblue\nQuestion\tAnswer\n")
    assert [(p["row"], p["code"]) for p in got["problems"]] == [(1, "one_cell")]
    assert [c["q"] for c in got["cards"]] == ["Which colour has the gate?", "Question"] and got["notes"] == []


@pytest.mark.parametrize("mark", ["-", "?", "—", "...", "=-"])
def test_cell_without_letter_or_digit_is_no_proof(mark):
    got = trainer.read_table(f"Question\tAnswer\tLink\tQuote\nq1\ta1\t{mark}\t{mark}\nq2\ta2\t{LINK}\t{mark}\n")
    assert [(c["link"], c["quote"], c["proof"]) for c in got["cards"]] == [("", "", "none"), (LINK, "", "link")]
    assert got["problems"] == [] and got["notes"] == []


def test_words_and_other_scripts_stay_a_quote():
    got = trainer.read_table("Question\tAnswer\tLink\tQuote\nq1\ta1\t\tn/a\nq2\ta2\t\t門\nq3\ta3\t\t7\n")
    assert [(c["quote"], c["proof"]) for c in got["cards"]] == [("n/a", "quote"), ("門", "quote"), ("7", "quote")]


@pytest.mark.parametrize("cell", [f"{LINK} , page 3", f"{LINK} {LINK}2"])
def test_link_with_other_text_stays_as_text_without_proof(cell):
    got = trainer.read_table(f"Question\tAnswer\tLink\nq1\ta1\t{cell}\n")
    assert [(c["link"], c["proof"]) for c in got["cards"]] == [(cell, "none")]
    assert [(n["row"], n["code"]) for n in got["notes"]] == [(2, "no_link")]


def test_counts_of_proof():
    got = trainer.read_table(TABLES["german_header_umlauts_windows_line_ends"][0])
    assert got["counts"] == {"quote": 1, "link": 1, "none": 1}


def ids(text, name="Garden"):
    return {c["q"]: c["id"] for c in trainer.exam_files(name, trainer.read_table(text), "en")["cards/table.json"]}


def test_ids_stay_when_rows_move_and_answers_change():
    before = ids("What is red?\tthe rose\nWhat is green?\tthe grass\n")
    after = ids(f"What is new?\ta bench\nWhat is green?\tall grass\t{LINK}\nWhat is red?\tthe rose\n")
    assert after["What is red?"] == before["What is red?"] and after["What is green?"] == before["What is green?"]
    assert len(set(after.values())) == 3


def test_changed_question_is_a_new_card():
    assert set(ids("What is red?\tthe rose\n").values()).isdisjoint(ids("What is dark red?\tthe rose\n").values())


def storage_key(name):
    return trainer.exam_files(name, trainer.read_table("a\tb\n"), "en")["exam.json"]["storage_key"]


def test_storage_key_belongs_to_the_name():
    assert storage_key("Garden") == storage_key("  garden ")
    assert storage_key("Garden") != storage_key("Garden 2")
    with pytest.raises(ValueError):
        storage_key("  ")


def test_no_card_claims_more_than_the_table_says():
    text = (f"Question\tAnswer\tLink\tQuote\nq1\ta1\t{LINK}\tWords of the source.\nq2\ta2\t{LINK}\t\nq3\ta3\t\t\n"
            "q4\ta4\tmy notes\t\nq5\ta5\t\tOnly a quote.\n")
    files = trainer.exam_files("Garden", trainer.read_table(text), "en")
    cards = files["cards/table.json"]
    assert files["sources/pasted-table.tsv"] == text
    assert all(c["src"] == "source:pasted-table.tsv" and c["ctx_src"] == "source" for c in cards)
    assert not any("quote" in c or "quote_url" in c for c in cards) and "quotes" not in files["exam.json"]
    labels = files["exam.json"]["origins"]
    assert ["not checked" in labels[c["origin"]] for c in cards] == [True, True, False, False, True]
    assert ["No proof" in labels[c["origin"]] and "No proof" in c["ctx"] for c in cards] == [False, False, True, True, False]
    assert ["not checked" in c["ctx"] for c in cards] == [True, True, False, False, True]
    assert LINK in cards[0]["ctx"] and "Words of the source." in cards[0]["ctx"] and "my notes" in cards[3]["ctx"]


def card_text(link, language):
    table = trainer.read_table(f"Question\tAnswer\tLink\nq1\ta1\t{link}\n", language)
    return trainer.exam_files("Garden", table, language)["cards/table.json"][0]["ctx"]


@pytest.mark.parametrize("language, no_proof, no_link, without_link", [
    ("en", "No proof", "no source link", "without a link"), ("de", "Kein Beleg", "keinen Quellenlink", "ohne Link")])
@pytest.mark.parametrize("link", [f"{LINK} , page 3", f"{LINK} {LINK}2", "my notes, page 3"])
def test_card_text_for_a_source_that_is_not_one_link(link, language, no_proof, no_link, without_link):
    text = card_text(link, language)
    assert no_proof in text and link in text
    assert no_link not in text and without_link not in text
    assert no_link in card_text("", language)


def without_build_data(html):
    html, n = re.subn(r'"built_at": "[^"]*", "repo_head": (?:"[^"]*"|null)', "", html)
    assert n == 1
    return html


@pytest.mark.parametrize("language", ["en", "de"])
def test_trainer_equals_command_line_build(tmp_path, language):
    text = TABLES["german_header_umlauts_windows_line_ends"][0]
    html = trainer.make_trainer("Käfer & <Garten>", text, language)
    exam = tmp_path / "exam"
    trainer.write_exam(exam, trainer.exam_files("Käfer & <Garten>", trainer.read_table(text, language), language))
    r = subprocess.run([sys.executable, str(ROOT / "engine" / "build.py"), str(exam)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert without_build_data(html) == without_build_data((exam / "build" / "index.html").read_text(encoding="utf-8"))
    embedded = json.loads(re.search(r'<script id="cards" type="application/json">(.*?)</script>', html, re.S).group(1))
    assert [(c["q"], c["a"]) for c in embedded] == [("Was frisst der Käfer?", "Grüne Blätter"),
                                                   ("Wie heißt die Straße?", "Ölmühlenweg"), ("Wie viele Füße hat er?", "sechs")]


def test_second_trainer_with_fewer_cards_is_not_refused():
    trainer.make_trainer("Garden", "q1\ta1\nq2\ta2\n", "en")
    assert '"q": "q2"' not in trainer.make_trainer("Garden", "q1\ta1\n", "en")


def test_trainer_needs_a_card():
    with pytest.raises(ValueError):
        trainer.make_trainer("Garden", "q1\t\n", "en")


def test_texts_have_the_same_keys_and_placeholders():
    texts = json.loads((ROOT / "builder" / "texts.json").read_text(encoding="utf-8"))
    assert set(texts) == {"en", "de"} and set(texts["en"]) == set(texts["de"])
    for key in texts["en"]:
        assert texts["en"][key].strip() and texts["de"][key].strip()
        assert set(re.findall(r"\{\w+\}", texts["en"][key])) == set(re.findall(r"\{\w+\}", texts["de"][key])), key


@pytest.mark.parametrize("language", ["en", "de"])
def test_sample_table_has_every_kind_of_proof_and_no_problem(language):
    got = trainer.read_table(trainer.TEXTS[language]["sample_table"], language)
    assert got["problems"] == [] and got["notes"] == [] and all(got["counts"].values())


def test_quotes_in_the_sample_table_stand_in_the_readme():
    readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
    for language in ("en", "de"):
        quotes = [c["quote"] for c in trainer.read_table(trainer.TEXTS[language]["sample_table"])["cards"] if c["quote"]]
        assert quotes and all(q in readme for q in quotes)
