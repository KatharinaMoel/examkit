#!/usr/bin/env python3
"""Turn openly licensed sources into plain-text snapshots that cards can quote verbatim.

Usage: python3 engine/snapshot.py <pool.json> <out_dir>

pool.json lists what to read; every entry names a "kind":
  github-docs   a clone of github/docs        {"repo", "files": [glob under content/]}
  kubernetes    a clone of kubernetes/website {"repo", "files": [glob under content/en/]}
  ms-learn      a clone of MicrosoftDocs/learn{"repo", "modules": [path under learn-pr/]}
  markdown      any repo with plain Markdown  {"repo", "files", "url", "license", ...}
  gii           a law as XML (gesetze-im-internet.de) {"xml", "law", "sections": [optional]}
  ecfr          a CFR part as XML (ecfr.gov)  {"xml", "title", "date"}
  us-html       saved pages of a US agency    {"pages": [{"file","name","title","url"}], "folder", "attribution", "revision"}
  us-pdf        a PDF of a US agency by page  {"file","name","title","url","folder","attribution","revision"}
  text          one text file                 {"file", "url", "title", "license", ...}

Each source becomes <out_dir>/sources/<folder>/<name>.txt; <out_dir>/sources.json describes all of
them (title, url, license, attribution, revision). The text is what a reader of the published page
sees: link targets, emphasis marks and template tags are gone, one paragraph, list item or table row
per line. What cannot be resolved becomes the mark UNRESOLVED, which no card may quote.
"""
import glob
import html
import json
import pathlib
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

UNRESOLVED = "\u27e6?\u27e7"
# Hugo shortcodes that wrap or insert a whole block: dropping the tag leaves no hole in a sentence. Any other one becomes UNRESOLVED.
BLOCKS = set("""note caution warning alert pageinfo tab tabs table highlight details example include code_sample figure relref mermaid
comment tutorials thirdparty-content version-check api-reference page-api-reference legacy-repos-deprecation dockershim-removal
cncf-landscape doc-versions-list""".split())
CC_BY = {"license": "CC BY 4.0", "license_url": "https://creativecommons.org/licenses/by/4.0/"}
FRONT_RE = re.compile(r"\A\ufeff?---\s*\n(.*?)\n---\s*(?:\n|\Z)", re.S)


def head(repo):
    return subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()


def front(text):
    """(simple key: value pairs of the YAML head, body)."""
    m = FRONT_RE.match(text)
    if not m:
        return {}, text
    meta = {}
    for line in m.group(1).splitlines():
        k = re.match(r"^([A-Za-z_.]+):\s*(.*)$", line)
        if k:
            meta[k.group(1)] = k.group(2).strip().strip("'\"")
    meta["_raw"] = m.group(1)
    return meta, text[m.end():]


# ---------- Markdown to text ----------

def inline(s):
    """Inline Markdown to the text a reader sees. Code spans keep their content untouched."""
    codes = []

    def keep(m):
        codes.append(m.group(2).strip() if m.group(2).strip() else m.group(2))
        return f"\x00{len(codes) - 1}\x00"
    s = re.sub(r"(`+)(.+?)\1(?!`)", keep, s)
    s = re.sub(r"\\([\\`*_{}\[\]()#+\-.!|<>~])", lambda m: f"\x01{ord(m.group(1))}\x01", s)
    s = re.sub(r"!\[[^\]]*\]\([^)]*\)(\{[^}]*\})?", "", s)
    for _ in range(2):   # a link text may itself hold brackets
        s = re.sub(r"\[((?:[^\[\]]|\[[^\[\]]*\])*)\]\((?:[^()]|\([^()]*\))*\)(\{:[^}]*\})?", r"\1", s)
    s = re.sub(r"\[([^\[\]]+)\]\[[^\]]*\]", r"\1", s)
    s = re.sub(r"<(https?://[^>\s]+)>", r"\1", s)
    s = re.sub(r"<br\s*/?>", " ", s)
    s = re.sub(r"</?[A-Za-z][^<>]*>", "", s)
    s = re.sub(r"(\*\*\*|\*\*|__)(?=\S)(.+?)(?<=\S)\1", r"\2", s)
    s = re.sub(r"(?<![\w*])\*(?=[^\s*])(.+?)(?<=[^\s*])\*(?![\w*])", r"\1", s)
    s = re.sub(r"(?<![\w_])_(?=[^\s_])(.+?)(?<=[^\s_])_(?![\w_])", r"\1", s)
    s = html.unescape(s)
    s = re.sub("\x01(\\d+)\x01", lambda m: chr(int(m.group(1))), s)
    s = re.sub("\x00(\\d+)\x00", lambda m: codes[int(m.group(1))], s)
    return re.sub(r"[ \t\u00a0]+", " ", s).strip()


BLOCK_RE = re.compile(r"^\s*(?:#{1,6}\s|[-*+]\s|\d+[.)]\s|\||>|```|~~~|:::)")


RULE_RE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$")


def table_line(lines, n):
    """True when line n belongs to a table written without leading pipes (a ---|--- rule in the same block)."""
    if "|" not in lines[n]:
        return False
    for step in (1, -1):
        i = n
        while 0 <= i < len(lines) and "|" in lines[i]:
            if RULE_RE.match(lines[i]):
                return True
            i += step
    return False


def md_text(body):
    """Markdown body to lines: one paragraph, heading, list item or table row per line."""
    out, para, fence = [], [], None
    body = re.sub(r':::no-loc\s+text="((?:[^"\\]|\\.)*)":::', lambda m: m.group(1).replace('\\"', '"'), body)

    def flush():
        if para:
            t = inline(" ".join(x.strip() for x in para))
            if t:
                out.append(t)
            para.clear()
    lines = re.sub(r"<!--.*?-->", "", body, flags=re.S).splitlines()
    for n, line in enumerate(lines):
        f = re.match(r"^\s*(?:>\s*)?(```+|~~~+)", line)
        if fence:
            if f and f.group(1).startswith(fence):
                fence = None
            else:
                out.append("    " + line.rstrip())
            continue
        if f:
            flush()
            fence = f.group(1)
            continue
        line = re.sub(r"^\s*(?:>\s?)+", "", line)
        line = re.sub(r"^\s*\[!(?:NOTE|TIP|WARNING|IMPORTANT|CAUTION)\]\s+", "", line)
        if re.match(r"^\s*\[!(?:\w+)[^\]]*\]\s*$", line) or re.match(r"^\s*:::", line):
            flush()
            continue
        if not line.strip():
            flush()
            continue
        h = re.match(r"^\s*(#{1,6})\s+(.*?)\s*#*\s*(\{[^}]*\})?\s*$", line)
        if h:
            flush()
            t = inline(h.group(2))
            if t:
                out.append(f"{h.group(1)} {t}")
            continue
        if re.match(r"^\s*\|", line) or table_line(lines, n):
            flush()
            if not re.match(r"^[\s|:\-]+$", line):
                cells = [inline(c) for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))]
                out.append("| " + " | ".join(cells) + " |")
            continue
        li = re.match(r"^\s*([-*+]|\d+[.)])\s+(.*)$", line)
        if li:
            flush()
            out.append("")   # marker replaced below once the item is complete
            out.pop()
            para.append("\x02" + ("- " if li.group(1) in "-*+" else li.group(1) + " ") + li.group(2))
            continue
        if re.match(r"^\s*[-=*_]{3,}\s*$", line):
            flush()
            continue
        para.append(line)
    flush()
    return "\n".join(t.replace("\x02", "") for t in out) + "\n"


# ---------- GitHub Docs (Liquid) ----------

class GitHubDocs:
    def __init__(self, repo):
        self.repo = pathlib.Path(repo)
        self.cache = {}
        self.plan = "fpt"

    def variable(self, path):
        parts = path.split(".")
        for cut in range(len(parts) - 1, 0, -1):
            f = self.repo / "data" / "variables" / ("/".join(parts[:cut]) + ".yml")
            if f.is_file():
                if f not in self.cache:
                    self.cache[f] = self._yaml(f.read_text(encoding="utf-8"))
                return self.cache[f].get(".".join(parts[cut:]))
        return None

    @staticmethod
    def _yaml(text):
        """Flat and one-level nested string values, including folded blocks (enough for data/variables)."""
        vals, stack, key, block, indent = {}, [], None, None, 0
        for line in text.splitlines():
            if block is not None:
                if not line.strip() or len(line) - len(line.lstrip()) > indent:
                    block.append(line.strip())
                    continue
                vals[key] = " ".join(x for x in block if x)
                block = None
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            m = re.match(r"^(\s*)([\w-]+):\s*(.*)$", line)
            if not m:
                continue
            ind, k, v = len(m.group(1)), m.group(2), m.group(3).strip()
            while stack and stack[-1][0] >= ind:
                stack.pop()
            key = ".".join([s[1] for s in stack] + [k])
            if re.match(r"^[>|][-+]?\s*$", v):
                block, indent = [], ind
            elif v == "":
                stack.append((ind, k))
            else:
                q = re.match(r"^('(?:[^']|'')*'|\"(?:[^\"\\\\]|\\\\.)*\")\s*(?:#.*)?$", v)
                v = q.group(1) if q else re.sub(r"\s+#\s.*$", "", v)
                vals[key] = v[1:-1].replace("''", "'") if len(v) > 1 and v[0] == v[-1] and v[0] in "'\"" else v
        if block is not None:
            vals[key] = " ".join(x for x in block if x)
        return vals

    def feature(self, name):
        f = self.repo / "data" / "features" / f"{name}.yml"
        if not f.is_file():
            return None
        return self._plan_in(f.read_text(encoding="utf-8"))

    def _plan_in(self, text):
        m = re.search(rf"^\s*{self.plan}:\s*(.*)$", text, re.M)
        return bool(m)

    def cond(self, expr):
        """Value of an ifversion expression for the chosen plan, None when unknown."""
        def atom(a):
            a = a.strip()
            neg = a.startswith("not ")
            a = a[4:].strip() if neg else a
            word = a.split()[0] if a else ""
            if word in ("fpt", "ghec", "ghes"):
                v = word == self.plan
            else:
                v = self.feature(word)
            return None if v is None else (v != neg)
        any_ = False
        for part in re.split(r"\s+or\s+", expr):
            vals = [atom(a) for a in re.split(r"\s+and\s+", part)]
            if None in vals:
                return None
            any_ = any_ or all(vals)
        return any_

    def liquid(self, text, depth=0):
        if depth > 8:
            return UNRESOLVED
        raws = []

        def raw(m):
            raws.append(m.group(1))
            return f"\x03{len(raws) - 1}\x03"
        text = re.sub(r"\{%-?\s*raw\s*-?%\}(.*?)\{%-?\s*endraw\s*-?%\}", raw, text, flags=re.S)
        text = re.sub(r"\{%-?\s*comment\s*-?%\}.*?\{%-?\s*endcomment\s*-?%\}", "", text, flags=re.S)
        text = re.sub(r"\{%-?\s*for\b.*?endfor\s*-?%\}", UNRESOLVED, text, flags=re.S)
        # ifversion blocks, innermost first
        block = re.compile(r"\{%-?\s*(?:ifversion|if)\s+((?:(?!%\}).)*?)\s*-?%\}((?:(?!\{%-?\s*(?:ifversion|if)\s).)*?)\{%-?\s*endif\s*-?%\}", re.S)

        def choose(m):
            parts = re.split(r"\{%-?\s*(elsif\s+(?:(?!%\}).)*?|else)\s*-?%\}", m.group(2))
            conds = [m.group(1)] + [p[5:].strip() if p.startswith("elsif") else None for p in parts[1::2]]
            for c, body in zip(conds, parts[0::2]):
                v = True if c is None else self.cond(c)
                if v is None:
                    return UNRESOLVED
                if v:
                    return body
            return ""
        for _ in range(200):
            new = block.sub(choose, text)
            if new == text:
                break
            text = new

        def data(m):
            kind, _, rest = m.group(1).partition(".")
            if kind == "variables":
                v = self.variable(rest)
                return UNRESOLVED if v is None else self.liquid(v, depth + 1)
            if kind == "reusables":
                f = self.repo / "data" / "reusables" / (rest.replace(".", "/") + ".md")
                return self.liquid(f.read_text(encoding="utf-8").strip(), depth + 1) if f.is_file() else UNRESOLVED
            return UNRESOLVED

        # a reusable on its own, indented line keeps the list indentation of that line
        text = re.sub(r"\{%-?\s*(?:indented_data_reference|data)\s+([\w.-]+)[^%]*?-?%\}", data, text)
        text = re.sub(r"\{%-?\s*octicon\s+\"[^\"]+\"(?:[^%]*?aria-label=\"([^\"]*)\")?[^%]*?-?%\}", lambda m: m.group(1) or "", text)
        text = re.sub(r"\{%-?\s*(?:end)?(?:note|tip|warning|danger|rowheaders|webui|cli|curl|desktop|javascript|mac|linux|windows|vscode|visualstudio|"
                      r"jetbrains|xcode|eclipse|vimneovim|azuredatastudio|bash|powershell|codespaces|mobile|prompt|ghes|api|graphql|importer_cli|"
                      r"codetabs|codetab|copilotcli|webui)\b[^%]*?-?%\}", "", text)
        text = re.sub(r"\{%.*?%\}", UNRESOLVED, text, flags=re.S)
        return re.sub("\x03(\\d+)\x03", lambda m: raws[int(m.group(1))], text)

    def title(self, href):
        p = self.repo / "content" / href.split("#")[0].split("?")[0].strip("/").removeprefix("en/")
        for f in (p.with_name(p.name + ".md"), p / "index.md"):
            if f.is_file():
                meta, _ = front(f.read_text(encoding="utf-8"))
                return self.liquid(meta.get("title", UNRESOLVED))
        return UNRESOLVED

    def page(self, f):
        meta, body = front(f.read_text(encoding="utf-8"))
        v = re.search(r"^versions:\s*(.*(?:\n[ \t]+.*)*)", meta.get("_raw", ""), re.M)
        vt = v.group(1) if v else "fpt"
        self.plan = "fpt"
        if "feature" in vt and not re.search(r"^\s*(fpt|ghec):", vt, re.M):
            names = re.findall(r"feature:\s*'?\"?([\w-]+)", vt)
            if not any(self.feature(n) for n in names):
                self.plan = "ghec"
                if not any(self.feature(n) for n in names):
                    return None
        elif not re.search(r"(?m)^\s*('?\*'?|fpt\b)", vt):
            self.plan = "ghec"
            if not re.search(r"(?m)^\s*ghec\b", vt):
                return None
        body = re.sub(r"\[AUTOTITLE\]\(\s*([^)\s]+)[^)]*\)", lambda m: self.title(m.group(1)), self.liquid(body))
        body = body.replace("AUTOTITLE", UNRESOLVED)
        title = inline(self.liquid(meta.get("title", f.stem)))
        intro = inline(self.liquid(meta.get("intro", "")))
        rel = f.relative_to(self.repo / "content").as_posix()[:-3].removesuffix("/index")
        base = "https://docs.github.com/en/" + ("enterprise-cloud@latest/" if self.plan == "ghec" else "")
        text = f"# {title}\n" + (intro + "\n" if intro and intro not in (">-", ">", "|") else "") + md_text(body)
        return {"name": rel.replace("/", "__"), "title": title, "url": base + rel, "text": text,
                "path": f"content/{rel}.md", "attribution": "GitHub Docs, GitHub, Inc."}


# ---------- Kubernetes (Hugo shortcodes) ----------

class Kubernetes:
    def __init__(self, repo):
        self.repo = pathlib.Path(repo)
        self.en = self.repo / "content" / "en"
        self.version = re.search(r'^latest\s*=\s*"v?([\d.]+)"', (self.repo / "hugo.toml").read_text(encoding="utf-8"), re.M).group(1)
        self.terms = {}
        for f in (self.en / "docs/reference/glossary").glob("*.md"):
            m, b = front(f.read_text(encoding="utf-8"))
            self.terms[m.get("id", f.stem)] = (m.get("title", f.stem), b, m)

    def shortcodes(self, t, depth=0):
        t = re.sub(r"\{\{[<%]\s*comment\s*[%>]\}\}.*?\{\{[<%]\s*/comment\s*[%>]\}\}", "", t, flags=re.S)
        t = re.sub(r"\{\{[<%]\s*mermaid.*?/mermaid\s*[%>]\}\}", "", t, flags=re.S)

        def one(m):
            name, args = m.group(1), m.group(2)
            kv = {k: a or b for k, a, b in re.findall(r"(\w+)\s*=\s*(?:\"([^\"]*)\"|(\S+))", args)}
            if name == "glossary_tooltip":
                return kv.get("text") or self.terms.get(kv.get("term_id"), (UNRESOLVED,))[0]
            if name == "glossary_definition":
                term = self.terms.get(kv.get("term_id"))
                if not term or depth > 2:
                    return UNRESOLVED
                parts = term[1].split("<!--more-->")
                body = (parts[0] if kv.get("length") == "short" else " ".join(parts)).strip()
                if kv.get("prepend"):
                    body = kv["prepend"] + " " + body[:1].lower() + body[1:]
                return self.shortcodes(body, depth + 1)
            if name == "skew":
                major, minor = self.version.split(".")[:2]
                if "currentVersion" in args or "latestVersion" in args:
                    n = re.search(r"AddMinor\s+(-?\d+)", args)
                    return f"{major}.{int(minor) + (int(n.group(1)) if n else 0)}"
                return UNRESOLVED
            if name == "param":
                return self.version if "version" in args.lower() else UNRESOLVED
            if name == "heading":
                return {"whatsnext": "What's next", "prerequisites": "Before you begin", "objectives": "Objectives",
                        "cleanup": "Cleaning up", "synopsis": "Synopsis", "options": "Options"}.get(args.strip().strip('"'), UNRESOLVED)
            if name == "tab":
                return ""
            if name == "feature-state":   # alpha or beta: a reader must see it next to the sentence
                state, version, gate = kv.get("state"), kv.get("for_k8s_version"), kv.get("feature_gate_name")
                f = self.en / f"docs/reference/command-line-tools-reference/feature-gates/{gate}.md"
                if gate and f.is_file():
                    stages = re.findall(r"stage:\s*(\w+).*?fromVersion:\s*[\"']?([\d.]+)", f.read_text(encoding="utf-8"), flags=re.S)
                    state, version = stages[-1] if stages else (None, None)
                return f"\nFEATURE STATE: Kubernetes v{version.lstrip('v')} [{state}]\n" if state and version else "\n" + UNRESOLVED + "\n"
            return "" if name in BLOCKS else UNRESOLVED
        t = re.sub(r"\{\{[<%]\s*([\w-]+)((?:(?![%>]\}\}).)*?)\s*/?[%>]\}\}", one, t, flags=re.S)
        t = re.sub(r"\{\{[<%]\s*/[\w-]+\s*[%>]\}\}", "", t)
        return re.sub(r"\{\{[<%].*?[%>]\}\}", UNRESOLVED, t, flags=re.S)

    def page(self, f):
        meta, body = front(f.read_text(encoding="utf-8"))
        rel = f.relative_to(self.en).as_posix()[:-3].removesuffix("/_index")
        if "/glossary/" in rel:
            short = self.shortcodes(re.sub(r"<!--\s*more\s*-->", "\n\n", body))
            title = meta.get("title", f.stem)
            return {"name": rel.replace("/", "__"), "title": f"Glossary: {title}", "text": f"# {title}\n" + md_text(short),
                    "url": f"https://kubernetes.io/docs/reference/glossary/?all=true#term-{meta.get('id', f.stem)}",
                    "path": f.relative_to(self.repo).as_posix(), "attribution": "The Kubernetes Authors"}
        title = meta.get("title", f.stem)
        text = f"# {title}\n" + md_text(self.shortcodes(body))
        return {"name": rel.replace("/", "__"), "title": title, "url": f"https://kubernetes.io/{rel}/", "text": text,
                "path": f.relative_to(self.repo).as_posix(), "attribution": "The Kubernetes Authors"}


# ---------- Microsoft Learn training modules ----------

def learn_units(repo, module):
    """Units of one module in order; units with a quiz are left out (own questions only)."""
    d = pathlib.Path(repo) / "learn-pr" / module
    idx = (d / "index.yml").read_text(encoding="utf-8")
    mtitle = re.search(r"^title:\s*(.+)$", idx, re.M).group(1).strip().strip("'\"")
    for y in sorted(d.glob("*.yml"), key=lambda p: [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", p.name)]):
        t = y.read_text(encoding="utf-8-sig")
        if y.name == "index.yml" or re.search(r"^quiz:", t, re.M) or re.search(r"knowledge-check|assessment", y.stem):
            continue
        title = re.search(r"^title:\s*(.+)$", t, re.M)
        inc = re.findall(r"\[!include\s*\[[^\]]*\]\(([^)]+)\)\]", t, re.I)
        body = "\n\n".join((d / i.strip()).read_text(encoding="utf-8-sig") for i in inc if (d / i.strip()).is_file())
        if not title or not body.strip():
            continue
        _, body = front(body)
        body = re.sub(r"\[!(?:VIDEO|include|INCLUDE)[^\n]*", "", body)
        body = re.sub(r"^\s*\[!div[^\n]*", "", body, flags=re.M)
        body = re.sub(r"^::: zone[^\n]*", "", body, flags=re.M)
        name = title.group(1).strip().strip("'\"")
        yield {"name": module.replace("/", "__") + "__" + y.stem, "title": f"{name} (module: {mtitle})",
               "url": f"https://learn.microsoft.com/en-us/training/modules/{pathlib.PurePath(module).name}/{y.stem}",
               "text": f"# {name}\n" + md_text(body), "path": "learn-pr/" + module + "/" + (inc[0] if inc else y.name),
               "attribution": "Microsoft Learn, Microsoft Corporation"}


# ---------- German federal law (gesetze-im-internet.de XML) ----------

def gii_rulings(norm):
    """Official footnotes in which the Constitutional Court struck down or changed the section.

    The printed text stays as it was after such a ruling, so a quote from it alone can be wrong."""
    out = []
    for p in norm.iterfind("textdaten/fussnoten/Content/P"):
        t = " ".join("".join(p.itertext()).split())
        if "BVerfG" in t and re.search(r"unvereinbar|nichtig|mit der Maßgabe", t):
            out.append("Amtliche Fußnote: " + t)
    return out


def gii_norms(xml, law, only=None):
    """One snapshot per section; numbering (DT/DD) goes in front of its text, one item per line."""
    root = ET.parse(xml).getroot()

    def walk(el, buf):
        tag = el.tag
        if tag in ("Footnotes", "FnR", "IMG", "noindex"):
            buf.append(el.tail or "")
            return
        if tag in ("P", "DL", "DD", "row", "Title", "BR"):
            buf.append("\n" if tag != "DD" else " ")
        if tag == "DT":
            buf.append("\n")
        if tag == "entry":
            buf.append(" | ")
        buf.append(el.text or "")
        for ch in el:
            walk(ch, buf)
        if tag in ("P", "DL", "row"):
            buf.append("\n")
        buf.append(el.tail or "")

    abbr = law["abbr"]
    for n in root.iter("norm"):
        meta = n.find("metadaten")
        enbez = (meta.findtext("enbez") or "").strip()
        title = " ".join((meta.findtext("titel") or "").split())
        content = n.find("textdaten/text/Content")
        if not enbez or content is None:
            continue
        if only and enbez not in only:
            continue
        buf = []
        for ch in content:
            walk(ch, buf)
        text = "\n".join(" ".join(x.split()) for x in "".join(buf).splitlines() if x.strip())
        if not text or text in ("-", "(weggefallen)"):
            continue
        text = "\n".join([text, *gii_rulings(n)])
        m = re.match(r"^(§|Art\.?|Art)\s*(\d+)\s*([a-z]?)$", enbez)
        if m:
            page = ("__" if m.group(1) == "§" else "art_") + m.group(2) + m.group(3) + ".html"
        elif enbez.startswith("Anlage"):
            page = "anlage" + ("_" + re.sub(r"\D", "", enbez) if re.search(r"\d", enbez) else "") + ".html"
        else:
            page = ""
        slug = re.sub(r"[^a-z0-9]+", "-", enbez.lower().replace("§", "par")).strip("-")
        yield {"name": f"{law['id']}__{slug}", "title": f"{enbez} {abbr}" + (f" ({title})" if title else ""),
               "url": f"https://www.gesetze-im-internet.de/{law['id']}/{page}", "text": f"# {enbez} {title}".rstrip() + "\n" + text + "\n",
               "license": "Amtliches Werk, gemeinfrei (§ 5 Abs. 1 UrhG)", "license_url": "https://www.gesetze-im-internet.de/urhg/__5.html",
               "attribution": f"{law['full']} ({abbr}), Bundesministerium der Justiz"}


# ---------- US Code of Federal Regulations (ecfr.gov XML) ----------

def ecfr_sections(xml, title, date):
    root = ET.parse(xml).getroot()
    for d in root.iter("DIV8"):
        num = d.get("N")
        hd = " ".join("".join(d.find("HEAD").itertext()).split())
        lines = [" ".join("".join(p.itertext()).split()) for p in d.iter() if p.tag in ("P", "FP", "LI", "HD1", "HD2")]
        rows = [" | ".join(" ".join("".join(c.itertext()).split()) for c in r if c.tag in ("TD", "TH")) for r in d.iter("TR")]
        text = "\n".join(x for x in lines + [f"| {r} |" for r in rows] if x)
        if not text:
            continue
        yield {"name": f"cfr{title}-{num.replace('.', '-')}", "title": f"{title} CFR {hd}",
               "url": f"https://www.ecfr.gov/current/title-{title}/section-{num}", "text": f"# {hd}\n{text}\n", "revision": f"eCFR as of {date}",
               "license": "US government work, public domain (17 U.S.C. § 105)",
               "license_url": "https://www.govinfo.gov/link/uscode/17/105", "attribution": "Electronic Code of Federal Regulations (eCFR)"}


# ---------- US government web pages and PDFs ----------

def html_text(t, start=None):
    """Main text of an HTML page: one paragraph, heading, list item or table row per line."""
    t = re.sub(r"(?s)<(script|style|nav|header|footer|noscript)\b.*?</\1>", "", t)
    m = re.search(r"(?s)<main\b.*?</main>|<body\b.*?</body>", t)
    t = m.group(0) if m else t
    t = re.sub(r"\s+", " ", t)
    t = re.sub(r"<h([1-6])\b[^>]*>", lambda m: "\n" + "#" * int(m.group(1)) + " ", t)
    t = re.sub(r"<t[dh]\b[^>]*>", " | ", t)
    t = re.sub(r"</?(?:p|div|li|ul|ol|tr|table|h[1-6]|section|article|dl|dt|dd|br|figure|figcaption)\b[^>]*>", "\n", t)
    t = html.unescape(re.sub(r"<[^>]+>", "", t)).replace("\u00a0", " ")
    return "\n".join(x for x in (" ".join(y.split()) for y in t.split("\n")) if x.strip("# |")) + "\n"


def pdf_pages(pdf):
    """Text of each PDF page (pdftotext), lines of a paragraph joined; yields (page number, text)."""
    raw = subprocess.run(["pdftotext", "-enc", "UTF-8", str(pdf), "-"], capture_output=True, text=True, check=True).stdout
    for n, page in enumerate(raw.split("\f"), 1):
        paras = [" ".join(p.split()) for p in re.split(r"\n\s*\n", page)]
        text = "\n".join(p for p in paras if p)
        if len(text) > 200:
            yield n, text + "\n"


US_GOV = {"license": "US government work, public domain (17 U.S.C. § 105)", "license_url": "https://www.govinfo.gov/link/uscode/17/105"}


def files(base, globs):
    seen = {}
    for g in globs:
        for p in sorted(glob.glob(str(pathlib.Path(base) / g), recursive=True)):
            if p.endswith(".md"):
                seen[p] = None
    return [pathlib.Path(p) for p in seen]


def read_entry(e):
    """All snapshots of one pool entry as (folder, item) pairs."""
    k = e["kind"]
    if k == "github-docs":
        g, rev = GitHubDocs(e["repo"]), head(e["repo"])
        for f in files(g.repo / "content", e["files"]):
            it = g.page(f)
            if it:
                yield "github-docs", {**CC_BY, **it, "revision": f"github/docs@{rev[:12]}"}
    elif k == "kubernetes":
        kb, rev = Kubernetes(e["repo"]), head(e["repo"])
        for f in files(kb.en, e["files"]):
            yield "kubernetes", {**CC_BY, **kb.page(f), "revision": f"kubernetes/website@{rev[:12]}"}
    elif k == "ms-learn":
        rev = head(e["repo"])
        for m in e["modules"]:
            for it in learn_units(e["repo"], m):
                yield "ms-learn", {**CC_BY, **it, "revision": f"MicrosoftDocs/learn@{rev[:12]}"}
    elif k == "markdown":
        rev = head(e["repo"])
        for f in files(e["repo"], e["files"]):
            meta, body = front(f.read_text(encoding="utf-8"))
            body = re.sub(r"\{\{[<%]\s*/?\s*([\w-]+).*?[%>]\}\}", lambda m: "" if m.group(1) in BLOCKS else UNRESOLVED, body, flags=re.S)
            rel = f.relative_to(e["repo"]).as_posix()
            page = re.sub(e["strip"], "", rel[:-3]).removesuffix("/_index").removesuffix("/index")
            title = inline(meta.get("title") or next((x.lstrip("# ") for x in body.splitlines() if x.startswith("# ")), f.stem))
            yield e["folder"], {"name": page.replace("/", "__"), "title": title, "url": e["url"].format(page=page, path=rel, rev=rev),
                                "text": f"# {title}\n" + md_text(body), "path": rel, "license": e["license"], "license_url": e["license_url"],
                                "attribution": e["attribution"], "revision": f"{e['name']}@{rev[:12]}"}
    elif k == "gii":
        for it in gii_norms(e["xml"], e["law"], e.get("sections")):
            yield "gesetze", {**it, "revision": e["revision"]}
    elif k == "ecfr":
        for it in ecfr_sections(e["xml"], e["title"], e["date"]):
            yield "cfr", it
    elif k == "us-html":
        for p in e["pages"]:
            t = html_text(pathlib.Path(p["file"]).read_text(encoding="utf-8", errors="replace"))
            yield e["folder"], {**US_GOV, "name": p["name"], "title": p["title"], "url": p["url"], "text": t,
                                "attribution": e["attribution"], "revision": e["revision"]}
    elif k == "us-pdf":
        for n, t in pdf_pages(e["file"]):
            if e.get("first", 1) <= n <= e.get("last", 10**6):
                yield e["folder"], {**US_GOV, "name": f"{e['name']}__p{n:03d}", "title": f"{e['title']}, PDF page {n}",
                                    "url": f"{e['url']}#page={n}", "text": t, "attribution": e["attribution"], "revision": e["revision"]}
    elif k == "text":
        yield e["folder"], {"text": pathlib.Path(e["file"]).read_text(encoding="utf-8"),
                            **{x: e[x] for x in ("name", "title", "url", "license", "license_url", "attribution", "revision")}}
    else:
        raise SystemExit(f"pool: unknown kind '{k}'")


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    pool, out = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8")), pathlib.Path(sys.argv[2])
    manifest, marks = {}, 0
    for e in pool:
        for folder, it in read_entry(e):
            d = out / "sources" / folder
            d.mkdir(parents=True, exist_ok=True)
            text = it.pop("text").replace("\r", "")
            marks += text.count(UNRESOLVED)
            (d / f"{it['name']}.txt").write_text(text, encoding="utf-8")
            manifest[f"{folder}/{it.pop('name')}.txt"] = it
    (out / "sources.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"{len(manifest)} sources, {marks} unresolved marks -> {out}")


if __name__ == "__main__":
    main()
