#!/usr/bin/env python3
"""Données abîmées : des milliers de requêtes tirées au hasard sur toutes les routes de la page web (mauvais types,
nombres hors bornes, textes énormes, retours à la ligne, sauvegardes malformées), sur la fausse arborescence de
tools/test_api.py. Attendu : toujours une réponse, jamais d'erreur interne (500), rien d'injecté dans les fichiers de
réglages, une page toujours en marche. Routes, actions et champs sont lus dans le code : une nouveauté est essayée
sans rien ajouter ici.

Usage : python3 tools/test_fuzz.py [SECONDES [GRAINE]]      (20 s, graine 1 : les mêmes tirages à chaque fois). Linux."""
import collections, json, os, random, re, shutil, sys, time, urllib.parse
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_api  # noqa: E402
import test_page  # noqa: E402

VALUES = [None, True, False, 0, -1, 1e308, float("inf"), float("nan"), 10 ** 400, "", " ", "a" * 5000, "\0", "é\ud800",
          "../../etc/passwd", "1\nINJECTE=2", "$(id)", [], [[]], {}, {"a": {}}, [1, None, {}], "0", "1", "9" * 20]
SECTIONS = ("emitter", "eq", "sendspin", "dlna", "snapcast", "airplay", "wifi", "plugins")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def main():
    if not sys.platform.startswith("linux") or os.geteuid() == 0:
        sys.exit("Linux, sans droits root : la page ne doit rien pouvoir changer au système")
    secs = float(sys.argv[1]) if len(sys.argv) > 1 else 20
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    src = read(test_api.WEB)
    routes = sorted(set(re.findall(r'self\.path == "(/api/[^"]+)"', src)) - {"/api/password"})   # couperait l'accès
    quoted = re.findall(r'action (?:==|in|not in) \(?((?:"[a-z_]+"(?:, )?)+)', src)
    actions = sorted({a for g in quoted for a in re.findall(r'"([a-z_]+)"', g)})
    fields = sorted(set(re.findall(r'body(?:\.get\(|\[)"(\w+)"', src)) - {"action"})
    keys = sorted(set(re.findall(r'"((?:VBAN|ADC|SENDSPIN|DLNA|SNAPCAST|AIRPLAY|WIFI|UPDATE)_[A-Z_]+)"',
                                 src + read(os.path.join(test_api.ROOT, "web", "audiopitx_wifi.py")))))
    gets = sorted(set(re.findall(r' path == "(/api/[^"]+)"', src)) - {"/api/level", "/api/listen"})   # en continu
    params = sorted(set(re.findall(r'query\.get\("(\w+)"', src)))
    if min(len(gets), len(routes), len(actions), len(fields), len(keys)) < 10:
        sys.exit(f"Routes mal lues dans la page : {len(routes)} routes, {len(actions)} actions, {len(fields)} champs, "
                 f"{len(keys)} réglages")
    T = test_api.make_tree()
    test_page.install_plugins(T)
    test_page.systemctl_stub(T)
    page = test_api.Page(T, extra_env={**test_page.fixture_env(os.path.join(T, "etats")), "PIP_NO_INDEX": "1"})
    ids = test_page.catalog_ids()

    def draw(rnd):
        if rnd.random() < 0.15:
            q = "&".join(f"{rnd.choice(params)}={urllib.parse.quote(str(rnd.choice(VALUES + ids)), errors='replace')[:3000]}"
                         for _ in range(rnd.randint(0, 3)))
            return rnd.choice(gets) + rnd.choice(("", "?", "?" + q, "?%ff=%", "/..", "?" + q + "&" + q)), None
        path, b = rnd.choice(routes), {}
        if path == "/api/backup/import":
            b = {"audiopitx": "configuration", "format": 1}
            for k in SECTIONS:
                b[k] = rnd.choice(VALUES + [{rnd.choice(keys + fields): rnd.choice(VALUES)},
                                            [{"id": rnd.choice(ids), "settings": rnd.choice(VALUES), "name": rnd.choice(VALUES)}],
                                            {"networks": rnd.choice(VALUES), "ap": rnd.choice(VALUES), "country": rnd.choice(VALUES)}])
            return path, b
        if rnd.random() < 0.9:
            b["action"] = rnd.choice(actions) if rnd.random() < 0.9 else rnd.choice(VALUES)
        if rnd.random() < 0.5:
            b["id"] = rnd.choice(ids)
        for k in rnd.sample(fields, rnd.randint(0, 4)) + rnd.sample(keys, rnd.randint(0, 3)):
            b[k] = rnd.choice(VALUES)
        return path, b

    codes, bad, slow, end = collections.Counter(), {}, [], time.monotonic() + secs

    def client(k):
        rnd = random.Random(seed * 100 + k)                     # chacun ses tirages, les mêmes à chaque lancement
        while time.monotonic() < end and page.alive():
            path, b = draw(rnd)
            t = time.monotonic()
            if b is None:
                st, _, _, raw = page.req("GET", path, timeout=60)
            else:
                st, _, _, raw = page.req("POST", path, raw=json.dumps(b).encode(), timeout=60)
            slow.append((time.monotonic() - t, path, json.dumps(b)[:200]))
            codes[st] += 1
            if st in (0, 500):
                bad.setdefault((st, path, raw[:120]), json.dumps(b)[:300])
    try:
        with ThreadPoolExecutor(6) as ex:
            list(ex.map(client, range(6)))
        alive = page.alive() and page.req("GET", "/api/status", timeout=20)[0] == 200
    finally:
        page.stop()
    fails = [f"{st} {path} {raw!r}\n    corps : {b}" for (st, path, raw), b in list(bad.items())[:20]]
    if not alive:
        fails.append("la page ne répond plus")
    log = page.output()
    if "Traceback" in log:
        fails.append("erreur Python au journal :\n" + log[log.index("Traceback"):][:2500])
    for top in ("etc/default", "etc/systemd/system"):
        for d, _, names in os.walk(os.path.join(T, top)):
            for name in names:
                with open(os.path.join(d, name), encoding="utf-8", errors="replace") as f:
                    lines = f.read().split("\n")
                if any(re.match(r"\s*INJECTE=", line) for line in lines):
                    fails.append(f"ligne injectée dans {top}/{name}")
                if top == "etc/default" and [x for x in lines if x.strip() and not re.match(r"#|[A-Z][A-Za-z0-9_]*=", x)]:
                    fails.append(f"{top}/{name} : ligne illisible")
    shutil.rmtree(T, ignore_errors=True)
    n = sum(codes.values())
    print("Réponses les plus lentes : " + " ; ".join(f"{t:.1f} s {p} {b}" for t, p, b in sorted(slow)[:-4:-1]))
    print(f"{n} requêtes sur {len(routes) + len(gets)} routes, réponses {dict(sorted(codes.items()))}")
    print("\n".join(fails) if fails else "Données abîmées : tout est bon")
    sys.exit(1 if fails or not n else 0)


if __name__ == "__main__":
    main()
