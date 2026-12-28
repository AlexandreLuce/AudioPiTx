#!/usr/bin/env python3
"""Contrat de l'API avec l'appli Companion : chaque champ que l'appli lit dans une réponse de la page existe encore.

L'appli lit le JSON par optString("clé"), optInt("clé")… : un champ renommé ou retiré dans la page ne la fait pas
planter, il donne une valeur vide et l'écran ment sans bruit. Ce test relève les clés lues dans les sources Kotlin de
l'appli, puis les cherche dans les réponses de la page sur la fausse arborescence de tools/test_page.py (tous les
plugins installés et en marche, moteur audio et flux avec un lecteur connecté) : /api/status, /api/eq, /api/config, /api/console, /api/plugins, /api/update,
/api/siren, /api/auth et le premier message de /api/level. Une clé lue mais absente fait échouer le test, sauf si
tools/page/contrat_appli.json dit pourquoi elle manque ici (champ présent seulement avec un lecteur connecté…).

Usage : python3 tools/test_contrat.py [-v] [--appli DOSSIER] [--url http://127.0.0.1:8799/ --etats DOSSIER]
  --appli : dépôt de l'appli (sinon AUDIOPITX_APPLI, ou AudioPiTx-AndroidCompanion à côté de ce dépôt) ;
  --url   : page déjà lancée sur une fausse arborescence (sinon : lancée ici, Linux sans root) ; --etats : comme
            pour tools/test_page.py.
Sans le dépôt de l'appli : test sauté (message), sans échec."""
import json, os, re, shutil, socket, sys, time, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CONTRAT = os.path.join(HERE, "page", "contrat_appli.json")
ARGS = sys.argv[1:]
VERBOSE = "-v" in ARGS
ROUTES = ("/api/status?log=0", "/api/eq", "/api/config", "/api/console", "/api/plugins", "/api/update",
          "/api/siren", "/api/auth")
# Lectures de l'appli : méthodes de org.json et raccourcis de l'appli (obj, str, long, num : ui/StatusText.kt…)
READ = re.compile(r'\b(?:opt(?:String|Int|Double|Boolean|Long|JSONObject|JSONArray)?|get(?:String|Int|Double|Boolean|'
                  r'Long|JSONObject|JSONArray)?|has|isNull|obj|str|long|num)\(\s*"((?:[^"\\$]|\$\{[^}]*\}|\$\w+\b)*)"')


def arg(name):
    return ARGS[ARGS.index(name) + 1] if name in ARGS and ARGS.index(name) + 1 < len(ARGS) else None


def find_app():
    for d in (arg("--appli"), os.environ.get("AUDIOPITX_APPLI"),
              os.path.join(os.path.dirname(ROOT), "AudioPiTx-AndroidCompanion")):
        if d and os.path.isdir(os.path.join(d, "app", "src", "main", "java")):
            return os.path.join(d, "app", "src", "main", "java")
    return None


def app_keys(src):
    """{clé : [fichier:ligne, …]} ; une clé avec $i ou ${…} (p$i, p${i}d) est un motif."""
    out = {}
    for d, _, names in os.walk(src):
        for n in sorted(names):
            if not n.endswith(".kt"):
                continue
            with open(os.path.join(d, n), encoding="utf-8") as f:
                for i, line in enumerate(f, 1):
                    if line.lstrip().startswith("//"):
                        continue
                    for k in READ.findall(line):
                        if k and not k.startswith("/"):      # PiApi.get("/api/…") : une route, pas un champ
                            out.setdefault(k, []).append(f"{n}:{i}")
    return out


def pattern(k):
    return re.compile("^" + re.sub(r"\\\$\\\{[^}]*\\\}|\\\$\w+", ".+", re.escape(k)) + "$") if "$" in k else None


def collect(o, keys, values):
    if isinstance(o, dict):
        for k, v in o.items():
            keys.add(k)
            collect(v, keys, values)
    elif isinstance(o, list):
        for v in o:
            if isinstance(v, str):
                values.add(v)                   # identifiants d'actions, noms de champs : l'appli les cherche aussi
            collect(v, keys, values)


def get(base, path):
    u = urllib.parse.urlparse(base)
    req = urllib.request.Request(base.rstrip("/") + path, headers={"Host": u.netloc})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def first_level(base):
    """Premier message des vumètres (Server-Sent Events) : « data: {…} »."""
    u = urllib.parse.urlparse(base)
    s = socket.create_connection((u.hostname, u.port or 80), timeout=8)
    try:
        s.sendall(f"GET /api/level?bands=1 HTTP/1.1\r\nHost: {u.netloc}\r\n\r\n".encode())
        buf, end = b"", time.monotonic() + 8
        while time.monotonic() < end:
            got = s.recv(65536)
            if not got:
                break
            buf += got
            m = re.search(rb"\ndata: (\{.*?\})\r?\n", buf)
            if m:
                return json.loads(m.group(1))
    finally:
        s.close()
    return {}


def responses(base):
    keys, values, fails = set(), set(), []
    for path in ROUTES:
        try:
            collect(get(base, path), keys, values)
        except (OSError, ValueError) as e:
            fails.append(f"GET {path} : {e}")
    try:
        collect(first_level(base), keys, values)
    except (OSError, ValueError) as e:
        fails.append(f"GET /api/level : {e}")
    return keys, values, fails


def compare(app, keys, values, contract):
    allowed = {}
    for section in ("hors_api", "selon_l_etat"):
        allowed.update(contract.get(section, {}))
    found = keys | values
    missing, explained, fails = [], [], 0
    for k, where in sorted(app.items()):
        p = pattern(k)
        ok = any(p.match(x) for x in found) if p else k in found
        if ok:
            if VERBOSE:
                print(f"  {k:<24} OK")
            continue
        if k in allowed:
            explained.append(k)
            if VERBOSE:
                print(f"  {k:<24} absente ici : {allowed[k]}")
            continue
        missing.append(k)
        print(f"ÉCHEC : l'appli lit « {k} » ({', '.join(where[:3])}), absente des réponses de la page")
        fails += 1
    stale = sorted(k for k in allowed if k not in app)
    for k in stale:
        print(f"(à retirer de {os.path.relpath(CONTRAT, ROOT)} : « {k} » n'est plus lue par l'appli)")
    now_found = sorted(k for k in allowed if k in app and k in found)
    for k in now_found:
        print(f"(à retirer de {os.path.relpath(CONTRAT, ROOT)} : « {k} » est maintenant dans les réponses)")
    return fails, len(app), len(explained)


def main():
    src = find_app()
    if not src:
        print("Dépôt de l'appli Companion introuvable (--appli, AUDIOPITX_APPLI) : contrat de l'API non contrôlé")
        return 0
    with open(CONTRAT, encoding="utf-8") as f:
        contract = json.load(f)
    app = app_keys(src)
    url = arg("--url")
    if url:
        sys.path.insert(0, HERE)
        import test_page
        if arg("--etats"):
            test_page.Statuses(arg("--etats")).start()
            time.sleep(1.5)
        keys, values, errs = responses(url)
    else:
        if not sys.platform.startswith("linux"):
            sys.exit("Sans --url : Linux seulement (GitHub Actions, un Pi ou un PC Linux)")
        if os.geteuid() == 0:
            sys.exit("À lancer sans droits root : la page ne doit rien pouvoir changer au système")
        sys.path.insert(0, HERE)
        import test_api, test_page
        T = test_api.make_tree()
        test_page.install_plugins(T)
        test_page.systemctl_stub(T)
        pub = test_page.Statuses(os.path.join(T, "etats"))
        pub.start()
        p = test_api.Page(T, extra_env=test_page.fixture_env(os.path.join(T, "etats")))
        try:
            keys, values, errs = responses(f"http://127.0.0.1:{p.port}/")
        finally:
            p.stop()
            shutil.rmtree(T, ignore_errors=True)
    for e in errs:
        print("ÉCHEC :", e)
    fails, n, expl = compare(app, keys, values, contract)
    fails += len(errs)
    print(f"Contrat de l'API avec l'appli : {n} champs lus par l'appli, {n - expl - fails} trouvés, "
          f"{expl} expliqués ({os.path.relpath(CONTRAT, ROOT)}) :", "tout est bon" if not fails else f"{fails} échec(s)")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
