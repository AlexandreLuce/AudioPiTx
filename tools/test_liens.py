#!/usr/bin/env python3
"""Liens du wiki et du dépôt : chaque lien vers une page du wiki, une ancre (#titre) ou un fichier du dépôt mène
quelque part. Sans réseau : les liens vers d'autres sites ne sont pas suivis.

Liens lus :
- dans le wiki (dossier AudioPiTx.wiki à côté du dépôt, ou --wiki DOSSIER) : [texte](Page#ancre), (#ancre),
  et les adresses complètes ci-dessous ;
- dans le dépôt : fichiers Markdown, page web (web/page), plugin.json et sources Python ou Kotlin :
  adresses https://github.com/AlexandreLuce/AudioPiTx/wiki/…, …/blob/main/…, …/tree/main/…,
  https://raw.githubusercontent.com/AlexandreLuce/AudioPiTx/main/…, et liens relatifs des fichiers Markdown.
Les ancres suivent la règle de GitHub (titre en minuscules, ponctuation retirée, espaces en tirets, -1, -2… pour
les titres répétés), plus les id et name posés à la main.

Usage : python3 tools/test_liens.py [-v] [--wiki DOSSIER]
Sans wiki trouvé : seuls les liens du dépôt vers lui-même sont contrôlés (avertissement)."""
import html, os, re, subprocess, sys, urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ARGS = sys.argv[1:]
VERBOSE = "-v" in ARGS
REPO = "AlexandreLuce/AudioPiTx"
GH = re.compile(r"https://github\.com/" + REPO + r"(/wiki|/blob/main|/tree/main)(/[^\s\"'`)<>\]…]*)?")
RAW = re.compile(r"https://raw\.githubusercontent\.com/" + REPO + r"/main(/[^\s\"'`)<>\]…]*)")
MD_LINK = re.compile(r"!?\[(?:[^\[\]]|\[[^\]]*\])*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
HTML_LINK = re.compile(r"""(?:href|src)\s*=\s*["']([^"']+)["']""")
SCANNED = (".md", ".html", ".js", ".py", ".json", ".kt", ".sh", ".txt", ".conf", ".service")


def arg(name):
    return ARGS[ARGS.index(name) + 1] if name in ARGS and ARGS.index(name) + 1 < len(ARGS) else None


# ---------------------------------------------------------------- ancres à la manière de GitHub

def strip_md(t):
    t = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", t)             # images : leur texte
    t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", t)              # liens : leur texte
    t = re.sub(r"<[^>]+>", "", t)                               # balises HTML
    return html.unescape(t)


def slug(title):
    s = strip_md(title).strip().lower()
    s = re.sub(r"[^\w\- ]", "", s)
    return s.replace(" ", "-")


def anchors_md(text):
    """Ancres d'un fichier Markdown : titres (hors blocs de code) et id / name posés à la main."""
    out, seen, fence = set(), {}, None
    for line in text.split("\n"):
        m = re.match(r"^\s*(```+|~~~+)", line)
        if m:
            fence = None if fence and m.group(1)[0] == fence[0] else (fence or m.group(1))
            continue
        if fence:
            continue
        h = re.match(r"^ {0,3}#{1,6}\s+(.*?)\s*#*\s*$", line)
        if h:
            base = slug(h.group(1))
            n = seen.get(base, 0)
            seen[base] = n + 1
            out.add(base if n == 0 else f"{base}-{n}")
    out |= set(re.findall(r"""<[a-zA-Z][^>]*\s(?:id|name)\s*=\s*["']([^"']+)["']""", text))
    return out


def anchors_html(text):
    return set(re.findall(r"""\sid\s*=\s*["']([^"']+)["']""", text))


# ---------------------------------------------------------------- fichiers

def repo_files():
    try:
        out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
        return [f for f in out.split("\n") if f]
    except (OSError, subprocess.CalledProcessError):
        files = []
        for d, dirs, names in os.walk(ROOT):
            dirs[:] = [x for x in dirs if x not in (".git", "__pycache__", "build", ".gradle")]
            files += [os.path.relpath(os.path.join(d, n), ROOT).replace(os.sep, "/") for n in names]
        return files


def read(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


def find_wiki():
    for d in (arg("--wiki"), os.environ.get("AUDIOPITX_WIKI"), os.path.join(os.path.dirname(ROOT), "AudioPiTx.wiki")):
        if d and os.path.isdir(d) and os.path.isfile(os.path.join(d, "Home.md")):
            return d
    return None


class Checker:
    def __init__(self, wiki):
        self.files = set(repo_files())
        self.dirs = {"/".join(f.split("/")[:i]) for f in self.files for i in range(1, f.count("/") + 1)}
        self.wiki = wiki
        self.pages = {}
        if wiki:
            for n in os.listdir(wiki):
                if n.endswith(".md"):
                    self.pages[n[:-3]] = n
        self.cache = {}
        self.fails, self.notes = [], []
        self.count = 0

    def anchors_of(self, kind, name):
        key = (kind, name)
        if key not in self.cache:
            if kind == "wiki":
                self.cache[key] = anchors_md(read(os.path.join(self.wiki, self.pages[name])))
            else:
                text = read(os.path.join(ROOT, name))
                self.cache[key] = anchors_html(text) if name.endswith(".html") else anchors_md(text)
        return self.cache[key]

    def bad(self, where, link, why, across=False):
        """across : lien d'un dépôt à l'autre. Le wiki n'a pas de version : comparé à une release d'hier, il parle déjà des
        fichiers d'aujourd'hui. Sur une étiquette (RELEASE_TAG), ces liens sont signalés sans faire échouer."""
        (self.notes if across and os.environ.get("RELEASE_TAG") else self.fails).append(f"{where} : {link} : {why}")

    def in_wiki(self, where):
        return "/" not in where and where in self.pages.values() and where not in self.files

    def wiki_page(self, where, link, page, frag):
        if not self.wiki or link.endswith("/"):         # …/wiki/ : exemple d'adresse (documentation), pas une page
            return
        page = urllib.parse.unquote(page).strip("/")
        if page in ("", "Home", "_pages"):
            page = "Home" if page != "_pages" else None
        if page is None:
            return
        if page not in self.pages:
            low = {p.lower(): p for p in self.pages}
            hint = f" (voulu : {low[page.lower()]} ?)" if page.lower() in low else ""
            return self.bad(where, link, "page du wiki introuvable" + hint, not self.in_wiki(where))
        self.fragment(where, link, ("wiki", page), frag)

    def fragment(self, where, link, target, frag):
        if not frag:
            return
        frag = urllib.parse.unquote(frag)
        if frag.lower() not in {a.lower() for a in self.anchors_of(*target)}:
            self.bad(where, link, f"ancre #{frag} absente de {target[1]}", self.in_wiki(where) != (target[0] == "wiki"))

    def repo_path(self, where, link, path, frag):
        path = urllib.parse.unquote(path).strip("/")
        if path and path not in self.files and path not in self.dirs:
            return self.bad(where, link, "fichier absent du dépôt", self.in_wiki(where))
        if frag and path in self.files and path.endswith((".md", ".html")):
            self.fragment(where, link, ("repo", path), frag)

    def absolute(self, where, link):
        self.count += 1
        url, _, frag = link.partition("#")
        m = GH.fullmatch(url) or GH.match(url)
        if m:
            kind, rest = m.group(1), (m.group(2) or "")
            if kind == "/wiki":
                return self.wiki_page(where, link, rest, frag)
            return self.repo_path(where, link, rest, frag)
        m = RAW.match(url)
        if m:
            return self.repo_path(where, link, m.group(1), None)

    def relative(self, where, link, base_dir, in_wiki):
        self.count += 1
        url, _, frag = link.partition("#")
        url = url.split("?")[0]
        if in_wiki:
            if not url:
                return self.fragment(where, link, ("wiki", where[:-3]), frag)
            if "/" not in url and "." not in url:
                return self.wiki_page(where, link, url, frag)
            if url.startswith("/" + REPO + "/wiki/"):
                return self.wiki_page(where, link, url.split("/wiki/", 1)[1], frag)
            return self.bad(where, link, "lien relatif inattendu dans le wiki (adresse complète conseillée)")
        if not url:
            return self.fragment(where, link, ("repo", where), frag) if where.endswith((".md", ".html")) else None
        path = os.path.normpath(os.path.join(base_dir, urllib.parse.unquote(url))).replace(os.sep, "/")
        self.repo_path(where, link, path, frag)

    def scan(self, where, text, base_dir, markdown, in_wiki):
        links = set()
        for m in GH.finditer(text):
            links.add(("abs", m.group(0) + self._frag(text, m.end())))
        for m in RAW.finditer(text):
            links.add(("abs", m.group(0)))
        if markdown:
            body = re.sub(r"(?ms)^\s*(```+|~~~+).*?^\s*\1", "", text)   # pas les blocs de code
            body = re.sub(r"`[^`\n]*`", "", body)
            for m in list(MD_LINK.finditer(body)) + list(HTML_LINK.finditer(body)):
                t = m.group(1)
                if re.match(r"^[a-z][a-z0-9+.-]*:", t, re.I):
                    continue                                    # https:, mailto:… : vues plus haut ou ignorées
                links.add(("rel", t))
        for kind, link in sorted(links):
            if kind == "abs":
                self.absolute(where, link.rstrip(".,;:"))
            else:
                self.relative(where, link, base_dir, in_wiki)

    @staticmethod
    def _frag(text, end):
        m = re.match(r"#[^\s\"'`)<>\]]*", text[end:])
        return m.group(0) if m else ""


def main():
    wiki = find_wiki()
    c = Checker(wiki)
    if not wiki:
        print("Wiki introuvable (dossier AudioPiTx.wiki à côté du dépôt, ou --wiki) : liens vers le wiki non contrôlés")
    for f in sorted(c.files):
        if f.endswith(SCANNED) and os.path.isfile(os.path.join(ROOT, f)) and not f.startswith("tools/page/"):
            c.scan(f, read(os.path.join(ROOT, f)), os.path.dirname(f), f.endswith(".md"), False)
    if wiki:
        for page, name in sorted(c.pages.items()):
            c.scan(name, read(os.path.join(wiki, name)), "", True, True)
    for line in c.notes:
        print("À noter (release comparée au wiki du jour)", line)
    for line in c.fails:
        print("ÉCHEC", line)
    pages = f", {len(c.pages)} pages du wiki" if wiki else ""
    print(f"Liens : {c.count} contrôlés{pages} :", "tout est bon" if not c.fails else f"{len(c.fails)} cassé(s)")
    sys.exit(1 if c.fails else 0)


if __name__ == "__main__":
    main()
