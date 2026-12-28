#!/usr/bin/env python3
"""Pages HTML (page web et pages des plugins), sans navigateur : balises fermées, identifiants uniques, identifiants
demandés par le JavaScript présents dans la page, champs de saisie avec une étiquette, variables CSS définies.
Usage : python3 tools/test_html.py [FICHIER...]"""
import collections, glob, os, re, sys
from html.parser import HTMLParser

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "web"))
import audiopitx_page as web_page  # noqa: E402

PAGE = os.path.join(ROOT, "web", "page", "index.html")
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}


class Doc(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids, self.open, self.faults, self.labels, self.fields = collections.Counter(), [], [], set(), []

    def handle_starttag(self, tag, attrs):
        a, line = dict(attrs), self.getpos()[0]
        if a.get("id"):
            self.ids[a["id"]] += 1
        if tag == "label" and a.get("for"):
            self.labels.add(a["for"])
        if tag in ("input", "select", "textarea") and a.get("type") != "hidden" and "hidden" not in a:
            named = {"aria-label", "aria-labelledby", "title"} & set(a) or any(t == "label" for t, _ in self.open)
            self.fields.append((a.get("id"), bool(named), line))
        if tag not in VOID:
            self.open.append((tag, line))

    def handle_startendtag(self, tag, attrs):
        a = dict(attrs)                                         # <path/>, <circle/> : rien à refermer
        if a.get("id"):
            self.ids[a["id"]] += 1

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        if self.open and self.open[-1][0] == tag:
            self.open.pop()
        else:
            last = "<%s> ouvert ligne %d" % self.open[-1] if self.open else "rien d'ouvert"
            self.faults.append(f"ligne {self.getpos()[0]} : </{tag}> inattendu ({last})")
            while self.open and any(t == tag for t, _ in self.open):
                if self.open.pop()[0] == tag:
                    break


def faults(path):
    if path == PAGE:
        s = web_page.build()                                    # numéros de ligne : ceux du morceau de web/page
    else:
        with open(path, encoding="utf-8") as f:
            s = f.read()
    d = Doc()
    d.feed(s)
    d.close()
    out = d.faults + [f"ligne {n} : <{t}> jamais fermé" for t, n in d.open]
    out += [f"identifiant « {k} » en double" for k, v in d.ids.items() if v > 1]
    js = "\n".join(re.findall(r"<script[^>]*>(.*?)</script[^>]*>", s, re.S | re.I))
    asked = set(re.findall(r'\$\("#([\w-]+)"\)', js)) | set(re.findall(r'getElementById\("([\w-]+)"\)', js))
    # identifiants créés par le JavaScript : id="…" d'un modèle, .id = "…", {id: "…"}
    made = set(re.findall(r'\bid=\\?"([\w-]+)', js)) | set(re.findall(r'\bid\s*[:=]\s*"([\w-]+)"', js))
    # … ou passés à une fonction qui les pose : le nom figure seul, entre guillemets, ailleurs dans le script
    out += [f"identifiant « {k} » demandé par le JavaScript, absent de la page" for k in sorted(asked - set(d.ids) - made)
            if not re.search(rf'(?<!#)["\']{re.escape(k)}["\']', re.sub(r'(?:\$|getElementById)\("#?[\w-]+"\)', "", js))]
    out += [f"ligne {n} : champ « {i or '?'} » sans étiquette" for i, named, n in d.fields if not named and i not in d.labels]
    defined = set(re.findall(r"(--[\w-]+)\s*:", s)) | set(re.findall(r'setProperty\(\s*["\'](--[\w-]+)', s))
    out += [f"variable CSS {v} jamais définie" for v in sorted(set(re.findall(r"var\((--[\w-]+)\)", s)) - defined)]
    css = "".join(re.findall(r"<style>(.*?)</style>", s, re.S))
    if css.count("{") != css.count("}"):
        out.append("accolades CSS non appariées")
    if path == PAGE:
        out = [re.sub(r"\bligne (\d+)", lambda m: web_page.where(int(m.group(1))), x) for x in out]
    return out


def main():
    paths = sys.argv[1:] or [PAGE, *sorted(glob.glob(os.path.join(ROOT, "plugins", "*", "*.html")))]
    bad = 0
    for p in paths:
        f = faults(os.path.abspath(p))
        bad += len(f)
        print(f"{os.path.relpath(p, ROOT).replace(os.sep, '/'):<32} {'OK' if not f else 'ÉCHEC'}")
        for x in f:
            print("  " + x)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
