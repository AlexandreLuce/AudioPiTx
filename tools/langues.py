#!/usr/bin/env python3
"""Textes de la page web à traduire. Le français est la langue du code ; les autres sont des dictionnaires,
web/lang/en.json et web/lang/de.json : {"texte français": "traduction"} ; un plugin qui a sa propre page a les siens,
plugins/ID/lang/en.json et de.json, qui couvrent sa page et tout ce que son programme peut y montrer. Ce programme relève les textes dans les sources
de la page, des plugins fournis et des messages du serveur, et les compare aux dictionnaires.

  langues.py            contrôle : textes sans traduction, traductions sans texte, repères et balises différents
  langues.py --liste    tous les textes relevés, avec leur origine
                        (--plugin ID : ceux de la page de ce plugin)
  langues.py --manque   seulement ceux qui n'ont pas de traduction

Clés : un texte tel qu'il s'affiche, espaces réduits ; {0}, {1}… : ce que le programme y met (nombre, nom). Un paragraphe
de la page qui mêle texte et balises (<b>, <code>, <a>) est une seule clé, balises comprises.
Texte à ne pas traduire : élément marqué translate="no", ou tools/page/langues_exclues.json (avec la raison)."""
import ast, glob, html.parser, json, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "web"))
import audiopitx_page as web_page  # noqa: E402
LANGS = ("en", "de")
# Plugins qui ont leur propre page (en français) : leurs textes d'état, montrés dans la carte de la page, sont traduits aussi,
# mais le contrôle ne peut pas les distinguer des autres
PAGES_ONLY = ("plugins/midi/main.py", "plugins/analyzer/main.py", "web/audiopitx_report.py")
EXCLUDED = os.path.join(ROOT, "tools", "page", "langues_exclues.json")
INLINE = {"b", "i", "em", "strong", "code", "a", "small", "br", "kbd", "sub", "sup"}
ATTRS = ("title", "aria-label", "placeholder", "data-confirm", "data-tr")
VOID = {"br", "input", "img", "meta", "link", "hr", "path", "circle", "rect", "line", "source"}
# Mots qui s'écrivent pareil partout : un texte fait seulement de ces mots, de nombres et de repères n'est pas relevé
SAME = set("""audiopitx audiopi tx vban sendspin dlna snapcast airplay homepod apple snapserver snapweb music assistant wi-fi wifi ethernet raspberry pi bluetooth zerotier
 wled discord midi usb sd cpu ip udp tcp ssdp mdns http https url ssid ssh github pcm wav flac opus mp3 lpcm l16 aptx ldac sbc aac hd bit bits khz hz db dbfs dbtp lufs lu
 lra thd ms mhz ppm bpm mbit s mo go ko mio rms eq fx dsp led pwm gpio adc i2s bypass kill rec a b c d g l h q hp lp bp bbd wpa wpa2 wpa3 dhcp dns rtc ntp os web api bitperfect
 volumio foobar2000 bass33 beat88 vlc voicemeeter home android companion mqtt json zip x y z on off ok uuid mac min max""".split())


def norm(s):
    return re.sub(r"[ \t\r\n]+", " ", s).strip()


def wordy(s):
    """Le texte contient-il au moins un mot à traduire ?"""
    s = re.sub(r"<[^>]*>|\{\d+\}|&\w+;|https?://\S+", " ", s)
    words = [w for w in re.findall(r"[A-Za-zÀ-ÿœŒ][A-Za-zÀ-ÿœŒ0-9.'’-]*", s)]
    return any(len(w) > 1 and w.lower().strip(".'’-") not in SAME for w in words)


class Static(html.parser.HTMLParser):
    """Textes du HTML : blocs mêlant texte et balises simples (une clé), ou textes seuls ; attributs lus à l'écran."""

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.out, self.stack, self.skip = [], [], 0

    def flush(self, el):
        parts = el["parts"]
        if not el["mixed"]:                         # textes voisins (« Flux &amp; réglages » en fait trois) : un seul
            run = ""
            for kind, v in parts + [("x", "")]:
                if kind == "t":
                    run += html.unescape(v)
                else:
                    self.add(run, el["line"])
                    run = ""
        else:
            self.add("".join(v for _, v in parts), el["line"])

    def add(self, s, line):
        s = norm(s)
        if s and wordy(s):
            self.out.append((s, line))

    def handle_starttag(self, tag, attrs):
        raw, at = self.get_starttag_text(), dict(attrs)
        if tag == "svg" and not self.skip and at.get("aria-label"):
            self.add(at["aria-label"], self.getpos()[0])
        if self.skip or tag in ("script", "style", "pre", "svg") or at.get("translate") == "no":
            if tag not in VOID and not raw.endswith("/>"):
                self.skip += 1
                self.stack.append({"tag": tag, "skip": True})
            return
        for a in ATTRS:
            if at.get(a):
                self.add(at[a], self.getpos()[0])
        up = self.stack[-1] if self.stack else None
        if up is not None and tag in INLINE and not {"id", "class", "hidden", "data-go", "style"} & set(at):
            up["parts"].append(("m", raw))
            up["inl"] = True
        elif up is not None:
            up["block"] = True
            up["parts"].append(("x", ""))
        if tag not in VOID:
            self.stack.append({"tag": tag, "parts": [], "inl": False, "block": False, "mixed": False, "line": self.getpos()[0],
                               "in": tag in INLINE and not {"id", "class", "hidden", "data-go", "style"} & set(at)})

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        while self.stack:
            el = self.stack.pop()
            if el.get("skip"):
                self.skip -= 1
                if el["tag"] == tag:
                    return
                continue
            text = any(k == "t" and v.strip() for k, v in el["parts"])
            el["mixed"] = el["inl"] and not el["block"] and text
            up = self.stack[-1] if self.stack else None
            if el["in"] and up is not None and not up.get("skip"):
                if el["block"]:                     # balise simple contenant un bloc : ses textes à part
                    up["block"] = True
                    self.flush(el)
                else:
                    up["parts"].append(("m", "".join(v for _, v in el["parts"]) + f"</{el['tag']}>"))
                    up.setdefault("kids", []).append(el)
            else:
                self.flush(el)
                if not el["mixed"]:
                    for k in el.get("kids", []):
                        self.walk(k)
            if el["tag"] == tag:
                return

    def walk(self, el):
        self.flush(el)
        if not el["mixed"]:
            for k in el.get("kids", []):
                self.walk(k)

    def handle_data(self, d):
        if self.stack and not self.skip:
            self.stack[-1]["parts"].append(("t", d))

    def handle_entityref(self, n):
        self.handle_data(f"&{n};")

    def handle_charref(self, n):
        self.handle_data(f"&#{n};")


# ---------------------------------------------------------------- JavaScript

REGEX_BEFORE = set("(,=:[!&|?{};+-*%<>~^\n") | {""}


def js_strings(src):
    """Chaînes et gabarits d'un programme JavaScript : (texte, ligne), ${…} remplacés par {n} ; les chaînes écrites dans
    un ${…} sont relevées aussi, à part."""
    out, n = [], len(src)
    last = [-1]                         # fin de la dernière chaîne : « "a" + "b" » n'est qu'un texte

    def add(s, start, end):
        if out and last[0] >= 0 and re.fullmatch(r"\s*\+\s*", src[last[0]:start]):
            out[-1] = (out[-1][0] + s, out[-1][1])
        else:
            out.append((s, line(start)))
        last[0] = end

    def line(i):
        return src.count("\n", 0, i) + 1

    def esc(s):
        s = re.sub(r"\\u\{?([0-9a-fA-F]{4,6})\}?", lambda m: chr(int(m.group(1), 16)), s)
        return s.replace("\\n", "\n").replace("\\t", " ").replace('\\"', '"').replace("\\'", "'").replace("\\`", "`")

    def code(i, end):
        """Lit du code jusqu'à end (« } » d'un gabarit) ; renvoie la position après."""
        depth, prev = 0, ""
        while i < n:
            c = src[i]
            if c == "/" and src[i + 1:i + 2] == "/":
                i = src.find("\n", i)
                if i < 0:
                    return n
                continue
            if c == "/" and src[i + 1:i + 2] == "*":
                i = src.find("*/", i) + 2
                continue
            if c == "/" and (prev in REGEX_BEFORE or re.search(r"(return|typeof|case)\s*$", src[max(0, i - 10):i])):
                j, cls = i + 1, False
                while src[j] != "/" or cls:
                    if src[j] == "\\":
                        j += 1
                    elif src[j] == "[":
                        cls = True
                    elif src[j] == "]":
                        cls = False
                    j += 1
                i, prev = j + 1, "x"
                continue
            if c in "\"'":
                j = i + 1
                while src[j] != c:
                    j += 2 if src[j] == "\\" else 1
                add(esc(src[i + 1:j]), i, j + 1)
                i, prev = j + 1, "x"
                continue
            if c == "`":
                i, prev = template(i + 1, i), "x"
                continue
            if c == "{":
                depth += 1
            elif c == "}":
                if not depth and end:
                    return i + 1
                depth -= 1
            if not c.isspace():
                prev = c
            i += 1
        return i

    def template(i, start):
        buf, k = "", 0
        while src[i] != "`":
            if src[i] == "\\":
                buf += src[i:i + 2]
                i += 2
            elif src.startswith("${", i):
                buf += "{%d}" % k
                k += 1
                i = code(i + 2, True)
            else:
                buf += src[i]
                i += 1
        out.append((esc(buf), line(start)))
        return i + 1

    code(0, False)
    return out


def renum(s):
    seen = {}
    return re.sub(r"\{(\d+)\}", lambda m: "{%d}" % seen.setdefault(m.group(1), len(seen)), s)


def pieces(s):
    """Morceau de HTML : textes entre les balises, attributs ; autre texte : lui-même."""
    if not re.search(r"</?[a-z][^>]*>|<[a-z]+ ", s):
        return [html.unescape(s)]
    out = [html.unescape(v) for a in ATTRS for v in re.findall(rf'\b{a}="([^"]*)"', s)]
    t = re.sub(r"<(svg|pre|style|script)\b.*?</\1>", "\0", s, flags=re.S)
    t = re.sub(r"^[^<>]*>", "\0", t) if re.match(r'^[^<]*"[^<]*>', t) else t   # fin d'une balise ouverte avant
    return out + [html.unescape(p) for p in re.sub(r"<[^>]*(>|$)", "\0", t).split("\0")]


def js_texts(src):
    out = []
    for s, ln in js_strings(src):
        out += [(p, ln) for p in pieces(s)]
    for s, ln in out:
        s = renum(norm(s))
        if wordy(s) and re.search(r"[ À-ÿœ]|^[A-ZÀÉ][a-zà-ÿ]+", s) and not re.search(r"^[.#\[][\w-]|^\w+[.\[][\w-]+(=|\]|$)|^M\d|^[a-z-]+:[^ ]|function|=>|\)\s*;|^[a-z]+ [.#\[]|^(\w+, )+\w+$|^calc\(|^translate\(", s):
            yield s, ln


# ---------------------------------------------------------------- Python : messages montrés par la page

LOGS = {"log", "print", "logmsg", "say", "debug", "info", "warning", "error", "exception", "step"}


def py_texts(path):
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    docs = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            docs.add(id(node.value))

    def text(v):
        if isinstance(v, ast.Constant) and isinstance(v.value, str):
            return v.value
        if isinstance(v, ast.JoinedStr):
            return "".join(p.value if isinstance(p, ast.Constant) else "\x01" for p in v.values)
        return None

    def visit(node, quiet):
        if id(node) in docs:
            return
        if isinstance(node, ast.Call):
            f = node.func
            name = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""
            quiet = quiet or name in LOGS or name in ("compile", "match", "search", "sub", "fullmatch", "findall", "getLogger", "startswith")
        s = text(node)
        if s is not None:
            if not quiet:
                k = [0]

                def num(_):
                    k[0] += 1
                    return "{%d}" % (k[0] - 1)
                s = norm(re.sub("\x01", num, s))
                if wordy(s) and re.search(r"[ À-ÿ]", s):
                    yield s, node.lineno
            if isinstance(node, ast.JoinedStr):
                for p in node.values:
                    if isinstance(p, ast.FormattedValue):
                        yield from visit(p.value, quiet)
            return
        for c in ast.iter_child_nodes(node):
            yield from visit(c, quiet)
    yield from visit(tree, False)


def json_texts(path):
    with open(path, encoding="utf-8") as f:
        man = json.load(f)

    def visit(v, key=""):
        if isinstance(v, dict):
            for k, x in v.items():
                yield from visit(x, k)
        elif isinstance(v, list):
            for x in v:
                yield from visit(x, key)
        elif isinstance(v, str) and key in ("name", "description", "label", "help", "confirm", "unit", "placeholder", "title", "options", "choices", "text"):
            if wordy(v):
                yield norm(v), 1
    yield from visit(man)


def collect():
    """{texte: première origine}, dans l'ordre des sources."""
    found = {}

    def put(items, path):
        for s, ln in items:
            found.setdefault(s, f"{path}:{ln}")
    rows = web_page.lines()                                 # la page rassemblée, et d'où vient chaque ligne
    page = "".join(r[0] for r in rows)

    def put_page(items):
        for s, ln in items:
            put([(s, rows[ln - 1][2])], "web/page/" + rows[ln - 1][1])
    a, b = page.index("<body"), page.rindex("<script>")
    p = Static()
    p.feed("\n" * page.count("\n", 0, a) + page[a:b])
    put_page(p.out)
    base = page.count("\n", 0, b)
    put_page((s, ln + base) for s, ln in js_texts(page[b + 8:page.rindex("</script>")]))
    for q in sorted(glob.glob(os.path.join(ROOT, "plugins", "*", "plugin.json"))):
        put(json_texts(q), os.path.relpath(q, ROOT).replace(os.sep, "/"))
    for q in sorted(glob.glob(os.path.join(ROOT, "web", "*.py"))) + sorted(glob.glob(os.path.join(ROOT, "plugins", "*", "main.py"))) \
            + glob.glob(os.path.join(ROOT, "plugins", "*", "kit.py")) + [os.path.join(ROOT, x) for x in ("plugins/sdk/audiopitx_plugin.py", "dlna/audiopitx_dlna.py", "snapcast/audiopitx_snapcast.py", "airplay/audiopitx_airplay.py",
                                                "sendspin/audiopitx_sendspin.py")]:
        put(py_texts(q), os.path.relpath(q, ROOT).replace(os.sep, "/"))
    return found


def plugin_pages():
    """Plugins fournis qui ont leur propre page (WEB_PORT)."""
    return [os.path.basename(os.path.dirname(p)) for p in sorted(glob.glob(os.path.join(ROOT, "plugins", "*", "main.py")))
            if "WEB_PORT" in read(p)]


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def plugin_page(d):
    """page.html d'un plugin, avec les morceaux de son dossier que son programme y met (« /* panneau.js */ »)."""
    def part(m):
        p = os.path.join(d, m[1])
        return read(p) if os.path.exists(p) else m[0]
    return re.sub(r"/\* ([\w-]+\.(?:js|css)) \*/", part, read(os.path.join(d, "page.html")))


def collect_plugin(pid):
    """{texte: première origine} de la page d'un plugin : page.html, puis tout ce que son programme peut y envoyer."""
    found, d = {}, os.path.join(ROOT, "plugins", pid)
    if os.path.exists(os.path.join(d, "page.html")):
        t = plugin_page(d)
        a, b = t.index("<body"), t.rindex("<script>")
        p, base = Static(), t.count("\n", 0, b)
        p.feed("\n" * t.count("\n", 0, a) + t[a:b])
        title = html.unescape(re.search(r"<title>(.*?)</title>", t)[1])
        for s, ln in [(title, 1), *p.out, *((s, n + base) for s, n in js_texts(t[b + 8:t.rindex("</script>")]))]:
            found.setdefault(s, f"plugins/{pid}/page.html:{ln}")
    usb = [os.path.join(ROOT, "web", "audiopitx_storage.py")] if pid == "recorder" else []     # état de la clé USB, écrit par la page web
    for q in sorted(glob.glob(os.path.join(d, "*.py"))) + usb:
        for s, ln in py_texts(q):
            for part in pieces(s):
                part = renum(norm(part))
                if wordy(part):
                    found.setdefault(part, f"{os.path.relpath(q, ROOT).replace(os.sep, '/')}:{ln}")
    if pid == "ir":                                         # bibliothèque de codes : appareils, modèles, touches
        lib = json.loads(read(os.path.join(d, "codes.json")))
        names = [*lib["types"].values(), *(k["label"] for k in lib["keys"].values()),
                 *(x for v in lib["devices"] for x in (v["name"].split(" · ", 1)[-1], v["models"], *(k["label"] for k in v["keys"])))]
        for s in names:
            if wordy(s):
                found.setdefault(norm(s), "plugins/ir/codes.json:1")
    return found


def plugin_source(pid):
    d = os.path.join(ROOT, "plugins", pid)
    paths = [p for x in ("*.py", "*.html", "*.js", "codes.json") for p in glob.glob(os.path.join(d, x))]
    return flat([read(p) for p in [*paths, os.path.join(ROOT, "plugins", "sdk", "audiopitx_plugin.py"), os.path.join(ROOT, "web", "audiopitx_storage.py")]])


def flat(texts):
    """Code, espaces réduits et chaînes recollées : là où chercher si un texte existe encore."""
    t = html.unescape("\n".join(texts)).replace("\\n", " ").replace('\\"', '"').replace("\\'", "'")
    t = re.sub(r"""["'`]\s*\+?\s*\n?\s*f?["'`]""", "", t)     # chaînes coupées d'une ligne à l'autre
    return norm(t) + " " + norm(t.replace("_", " "))     # état d'un plugin : Dernier_appel="…" s'affiche « Dernier appel »


def excluded(other):
    """Textes relevés à tort (programme, fichiers écrits, journaux) ou montrés ailleurs que sur la page : motifs, avec la
    raison pour chaque groupe ; other : début du nom des groupes qui ne concernent pas les pages contrôlées."""
    return re.compile("|".join(f"(?:{p})" for k, g in json.loads(read(EXCLUDED)).items() if not k.startswith(other) for p in g), re.S)


def source():
    """Tout le code d'où viennent les textes, espaces réduits : une traduction dont le texte n'y est plus est périmée."""
    paths = [os.path.join(ROOT, x) for x in ("plugins/sdk/audiopitx_plugin.py", "dlna/audiopitx_dlna.py", "snapcast/audiopitx_snapcast.py", "airplay/audiopitx_airplay.py",
                                                "sendspin/audiopitx_sendspin.py")]
    paths += glob.glob(os.path.join(ROOT, "web", "*.py")) + glob.glob(os.path.join(ROOT, "plugins", "*", "main.py")) + glob.glob(os.path.join(ROOT, "plugins", "*", "kit.py")) \
        + glob.glob(os.path.join(ROOT, "plugins", "*", "plugin.json"))
    return flat([web_page.build()] + [read(p) for p in paths])


def compare(folder, texts, code, skip, pages_only=()):
    """Un jeu de dictionnaires (dossier lang de la page web ou d'un plugin) comparé aux textes relevés : défauts, nombre."""
    dicts, bad, name = {}, [], os.path.relpath(folder, ROOT).replace(os.sep, "/")
    for lang in LANGS:
        path = os.path.join(folder, f"{lang}.json")
        dicts[lang] = json.loads(read(path)) if os.path.exists(path) else {}
    todo = {s: w for s, w in texts.items() if not w.startswith(tuple(pages_only)) and not skip.fullmatch(s)}
    for lang, d in dicts.items():
        for s, w in todo.items():
            if s not in d:
                bad.append(f"{lang} : pas de traduction, {w} : {s}")
        if "--manque" in sys.argv:
            continue
        for s, v in d.items():
            if s != norm(s) or v != norm(v) or not v:
                bad.append(f"{lang} : espaces en trop ou traduction vide : {s}")
            # {n} d'un pluriel (« lecteur{1} ») peut manquer dans la traduction, jamais y être en plus
            if set(re.findall(r"\{\d+\}", v)) - set(re.findall(r"\{\d+\}", s)):
                bad.append(f"{lang} : repère inconnu dans la traduction : {s} -> {v}")
            if "{0}" in s and "{0}" not in v:
                bad.append(f"{lang} : {{0}} perdu : {s} -> {v}")
            if sorted(re.findall(r"</?\w+", s)) != sorted(re.findall(r"</?\w+", v)):
                bad.append(f"{lang} : balises différentes : {s} -> {v}")
            if set(re.findall(r"<code>.*?</code>", s)) != set(re.findall(r"<code>.*?</code>", v)):
                bad.append(f"{lang} : commande ou nom de fichier changé : {s} -> {v}")
            if s not in texts and not skip.fullmatch(s) and any(p.strip(" ·:,.") and p.strip(" ·:,.") not in code for p in re.split(r"\{\d+\}", s)):
                bad.append(f"{lang} : traduction d'un texte disparu : {s}")
    if list(dicts["en"]) != list(dicts["de"]):
        bad.append(f"{name} : en.json et de.json n'ont pas les mêmes textes, dans le même ordre : "
                   + ", ".join(sorted(set(dicts["en"]) ^ set(dicts["de"])))[:300])
    return bad, len(dicts["en"])


def main():
    if "--plugin" in sys.argv:
        texts = collect_plugin(sys.argv[sys.argv.index("--plugin") + 1])
    else:
        texts = collect()
    if "--liste" in sys.argv:
        for s, w in texts.items():
            print(f"{w} | {s}")
        return 0
    skip = excluded("pages des plugins seulement")
    bad, n = compare(os.path.join(ROOT, "web", "lang"), texts if "--plugin" not in sys.argv else collect(), source(), skip, PAGES_ONLY)
    count = [f"{n} textes pour la page"]
    skip = excluded("page web seulement")
    for pid in plugin_pages():
        b, n = compare(os.path.join(ROOT, "plugins", pid, "lang"), collect_plugin(pid), plugin_source(pid), skip)
        bad += b
        count.append(f"{n} pour {pid}")
    print("\n".join(bad) if bad else f"Langues : {', '.join(count)}, en anglais et en allemand, tout est bon")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
