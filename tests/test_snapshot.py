"""Text snapshots (engine/snapshot.py): the text must be what a reader of the published page sees."""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from engine import snapshot as s  # noqa: E402


def test_markdown_marks_disappear_but_words_stay():
    md = ("> [!NOTE]\n> Use **one** [link](https://x.org/a_(b)) and `a_b*c`.\n\nA wrapped\nparagraph with _stress_ and snake_case_name.\n\n"
          "* item\n  goes on\n* second\n\nA | B\n---|---\n`x` | y\n\n| C | D |\n|---|---|\n| 1 | 2 |\n\n```yaml\na: *b\n```\n")
    assert s.md_text(md).splitlines() == [
        "Use one link and a_b*c.", "A wrapped paragraph with stress and snake_case_name.", "- item goes on", "- second",
        "| A | B |", "| x | y |", "| C | D |", "| 1 | 2 |", "    a: *b"]


def docs(tmp_path):
    def w(p, t):
        f = tmp_path / p
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(t, encoding="utf-8")
    w("data/variables/product.yml", "github: 'GitHub'\nlong: >-\n  {% data variables.product.github %}\n  Pro\nq: 'it''s' # note\n")
    w("data/reusables/a/b.md", "Reused {% data variables.product.github %} text.")
    w("data/features/new.yml", "versions:\n  fpt: '*'\n")
    w("data/features/old.yml", "versions:\n  ghes: '*'\n")
    w("content/x/other.md", "---\ntitle: Other {% data variables.product.github %} page\nversions:\n  fpt: '*'\n---\n")
    return w


def test_liquid_is_resolved_for_the_free_plan(tmp_path):
    w = docs(tmp_path)
    w("content/x/page.md", "---\ntitle: T\nintro: 'Intro.'\nversions:\n  fpt: '*'\n  ghec: '*'\n---\n"
      "{% ifversion fpt or new %}On {% data variables.product.long %}.{% else %}Off.{% endif %} {% data variables.product.q %}\n\n"
      "{% ifversion ghec %}Enterprise only.{% endif %}{% ifversion not old %}Kept.{% endif %}\n\n{% data reusables.a.b %} See [AUTOTITLE](/x/other).\n\n"
      "{% raw %}${{ secrets.X }}{% endraw %} and {% unknown %}\n")
    g = s.GitHubDocs(tmp_path)
    p = g.page(tmp_path / "content/x/page.md")
    assert p["text"].splitlines() == ["# T", "Intro.", "On GitHub Pro. it's", "Kept.", "Reused GitHub text. See Other GitHub page.",
                                      "${{ secrets.X }} and " + s.UNRESOLVED]
    assert p["url"] == "https://docs.github.com/en/x/page"


def test_enterprise_only_page_gets_the_enterprise_address(tmp_path):
    w = docs(tmp_path)
    w("content/x/e.md", "---\ntitle: T\nversions:\n  ghec: '*'\n---\n{% ifversion ghec %}Yes.{% endif %}\n")
    w("content/x/s.md", "---\ntitle: T\nversions:\n  ghes: '*'\n---\nServer.\n")
    g = s.GitHubDocs(tmp_path)
    p = g.page(tmp_path / "content/x/e.md")
    assert "Yes." in p["text"] and "/enterprise-cloud@latest/" in p["url"]
    assert g.page(tmp_path / "content/x/s.md") is None


def test_law_sections_become_lines(tmp_path):
    f = tmp_path / "l.xml"
    f.write_text("<dokumente><norm><metadaten><enbez>§ 14</enbez><titel>Pflichten</titel></metadaten><textdaten><text><Content>"
                 "<P>(1) Ausbildende haben <DL><DT>1.</DT><DD><LA>dafür zu sorgen,</LA></DD><DT>2.</DT><DD><LA>selbst auszubilden.</LA></DD></DL></P>"
                 "<P>(2) Zweiter Absatz.</P></Content></text></textdaten></norm></dokumente>", encoding="utf-8")
    n = next(s.gii_norms(f, {"id": "bbig_2005", "abbr": "BBiG", "full": "Berufsbildungsgesetz"}))
    assert n["text"].splitlines() == ["# § 14 Pflichten", "(1) Ausbildende haben", "1. dafür zu sorgen,", "2. selbst auszubilden.", "(2) Zweiter Absatz."]
    assert n["url"] == "https://www.gesetze-im-internet.de/bbig_2005/__14.html"


def test_gii_keeps_rulings_that_change_a_section(tmp_path):
    f = tmp_path / "l.xml"
    f.write_text("""<dokumente><norm><metadaten><enbez>§ 4</enbez><titel>Sitze</titel></metadaten><textdaten>
<text><Content><P>(1) Alte Regel.</P></Content></text>
<fussnoten><Content><P>§ 4 Abs. 1: Nichtig gem. X; unvereinbar gem. BVerfGE v. 1.1.2024.</P><P>(+++ § 4: Zur Anwendung vgl. § 9 +++)</P></Content></fussnoten>
</textdaten></norm></dokumente>""", encoding="utf-8")
    n = next(s.gii_norms(f, {"id": "x", "abbr": "X", "full": "X-Gesetz"}))
    assert n["text"].splitlines() == ["# § 4 Sitze", "(1) Alte Regel.",
                                      "Amtliche Fußnote: § 4 Abs. 1: Nichtig gem. X; unvereinbar gem. BVerfGE v. 1.1.2024."]


def test_kubernetes_shortcodes_leave_no_silent_hole(tmp_path):
    gates = tmp_path / "content/en/docs/reference/command-line-tools-reference/feature-gates"
    gates.mkdir(parents=True)
    (gates / "New.md").write_text('stages:\n  - stage: alpha\n    fromVersion: "1.30"\n    toVersion: "1.31"\n  - stage: beta\n    fromVersion: "1.32"\n')
    kb = s.Kubernetes.__new__(s.Kubernetes)
    kb.en, kb.terms, kb.version = tmp_path / "content/en", {}, "v1.38"
    assert kb.shortcodes("{{< note >}}\nKeep this.\n{{< /note >}}").strip() == "Keep this."
    assert kb.shortcodes("The timeout is {{< unknown-value foo >}} seconds.") == f"The timeout is {s.UNRESOLVED} seconds."
    assert kb.shortcodes('{{< feature-state feature_gate_name="New" >}}').strip() == "FEATURE STATE: Kubernetes v1.32 [beta]"
    assert kb.shortcodes('{{< feature-state for_k8s_version="v1.20" state="stable" >}}').strip() == "FEATURE STATE: Kubernetes v1.20 [stable]"
