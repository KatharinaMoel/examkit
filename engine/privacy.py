#!/usr/bin/env python3
"""Put the privacy page into the public site and make sure that no page loads anything from another server.

Usage: python3 engine/privacy.py <site_dir> [--strict]
The gaps [[NAME]], [[ADDRESS]], [[EMAIL]] and [[AUTHORITY]] in pages/datenschutz.html are filled from the environment
variables PRIVACY_NAME and so on. The workflow takes them from repository secrets, so that the owner's address does not
stay in the git history for ever. With --strict (the deployment) a missing value is an error.
"""
import html
import os
import pathlib
import re
import sys

PAGE = pathlib.Path(__file__).resolve().parent.parent / "pages" / "datenschutz.html"
CHARSET = '<meta charset="utf-8">'
# The browser itself then blocks every load from another server. Only the published copies get this line: inside claude.ai
# a page may need the CDN for Mermaid.
POLICY = """<meta http-equiv="Content-Security-Policy" content="default-src 'self' 'unsafe-inline' data: blob:">"""
GAP_RE = re.compile(r"\[\[([^\]]*)\]\]")
# An early warning, because a blocked picture or formula would only be missing on the page: addresses in the markup and the
# MathJax loader (exam.json "math"). It does not see everything; POLICY does the real work.
# Notes and cards lie in the page as JSON, so a quote can have a backslash before it.
LOADS_RE = re.compile(r"""<(?:img|script|link|iframe|source|video|audio|embed|object|image)\b[^>]*?\b(?:src|srcset|href|data|poster)\s*=\s*\\?["']?\s*(?:[^"'>]*,\s*)?(?:https?:)?//[^\s"'>\\]*"""
                      r"""|url\(\s*\\?["']?(?:https?:)?//[^)]*|@import[^;]*//[^;]*|cdnjs\.cloudflare\.com/ajax/libs/mathjax[^\s"']*""", re.I)


def fill(text, env):
    """(page with the values from env, names without a value); a gap without a value stays visible."""
    missing = []

    def value(m):
        v = env.get(f"PRIVACY_{m.group(1)}", "").strip()
        if not v:
            missing.append(f"PRIVACY_{m.group(1)}")
            return m.group(0)
        return "<br>".join(html.escape(line.strip()) for line in v.splitlines())
    return GAP_RE.sub(value, text), missing


def protect(path):
    """Write POLICY into a page, before anything that could load."""
    text = path.read_text(encoding="utf-8")
    if POLICY in text:
        return
    if CHARSET not in text:
        raise SystemExit(f"error: {path}: no {CHARSET}, so the rule against outside loads has no place")
    path.write_text(text.replace(CHARSET, f"{CHARSET}\n{POLICY}", 1), encoding="utf-8")


def main():
    args = [a for a in sys.argv[1:] if a != "--strict"]
    if len(args) != 1:
        raise SystemExit(__doc__)
    site = pathlib.Path(args[0])
    page, missing = fill(PAGE.read_text(encoding="utf-8"), os.environ)
    (site / PAGE.name).write_text(page, encoding="utf-8")
    loads = [f"{f.relative_to(site)}: {m.group(0)[:160]}" for f in sorted(site.rglob("*.html")) for m in LOADS_RE.finditer(f.read_text(encoding="utf-8"))]
    if loads:
        raise SystemExit("error: a public page would load something from another server:\n" + "\n".join(loads))
    for f in site.rglob("*.html"):
        protect(f)
    if missing:
        print(f"{'error' if '--strict' in sys.argv else 'note'}: privacy page without {', '.join(missing)} (repository secrets)", file=sys.stderr)
        sys.exit(1 if "--strict" in sys.argv else 0)


if __name__ == "__main__":
    main()
