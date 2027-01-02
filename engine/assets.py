"""Fonts and the diagram script that the pages carry themselves (engine/vendor/).

A page that loads them from another server tells that server the address of every visitor.
The fonts go into the page, because it must work as a single file. Mermaid is too large for that:
it lies next to the page and is loaded only when a diagram is shown.
"""
import base64
import pathlib
import shutil

VENDOR = pathlib.Path(__file__).resolve().parent / "vendor"
MERMAID, LICENCES = "mermaid.min.js", "licences.txt"
ATKINSON, PLEX = "Atkinson Hyperlegible", "IBM Plex Mono"
FACES = [   # family, weight, style, file
    (ATKINSON, 400, "normal", "atkinson-hyperlegible-latin-400-normal.woff2"),
    (ATKINSON, 400, "italic", "atkinson-hyperlegible-latin-400-italic.woff2"),
    (ATKINSON, 700, "normal", "atkinson-hyperlegible-latin-700-normal.woff2"),
    (PLEX, 400, "normal", "ibm-plex-mono-latin-400-normal.woff2"),
    (PLEX, 500, "normal", "ibm-plex-mono-latin-500-normal.woff2"),
]


def font_css(*families):
    """@font-face rules with the files inside, for the given families (default: all)."""
    def data(name):
        return base64.b64encode((VENDOR / "fonts" / name).read_bytes()).decode("ascii")
    return "/* Fonts: SIL Open Font License 1.1, text in licences.txt of the site and in engine/vendor/fonts of examkit */\n" + "\n".join(f'@font-face{{font-family:"{family}";font-weight:{weight};font-style:{style};font-display:swap;'
                     f'src:url(data:font/woff2;base64,{data(name)}) format("woff2")}}'
                     for family, weight, style, name in FACES if not families or family in families)


def copy_mermaid(folder):
    """Put the diagram script next to the pages in folder."""
    shutil.copyfile(VENDOR / MERMAID, pathlib.Path(folder) / MERMAID)


def write_licences(folder):
    """The licence texts must go with every copy of the fonts and of Mermaid."""
    texts = [VENDOR / "mermaid-LICENSE.txt", *sorted((VENDOR / "fonts").glob("*-OFL.txt"))]
    (pathlib.Path(folder) / LICENCES).write_text(
        "\n\n".join(f"===== {t.stem} =====\n\n{t.read_text(encoding='utf-8').strip()}" for t in texts) + "\n", encoding="utf-8")
