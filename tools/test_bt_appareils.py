#!/usr/bin/env python3
"""Appareils mémorisés du plugin Bluetooth et liste du réglage « Appareil », avec BlueZ simulé (Linux).
Usage : python3 tools/test_bt_appareils.py"""
import atexit, importlib.util, json, os, shutil, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
T = tempfile.mkdtemp(prefix="audiopitx-bt-")
atexit.register(shutil.rmtree, T, True)
SALON, BUREAU, CASQUE = "AA:00:00:00:00:01", "AA:00:00:00:00:02", "AA:00:00:00:00:03"
os.environ.update(STATE_DIRECTORY=T, RUNTIME_DIRECTORY=T, DEVICE=BUREAU)
sys.dont_write_bytecode = True
for d in ("plugins/sdk", "engine", "web"):
    sys.path.insert(0, os.path.join(ROOT, d))
spec = importlib.util.spec_from_file_location("bt", os.path.join(ROOT, "plugins", "bluetooth", "main.py"))
bt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bt)
BAD = 0


def check(name, ok, detail=""):
    global BAD
    BAD += not ok
    print(("OK     " if ok else "ÉCHEC  ") + name + ("" if ok else f" : {detail}"))


def st(*devs):
    return {"adapters": {}, "devices": {f"/dev_{a[-2:]}": {"path": f"/dev_{a[-2:]}", "Address": a, "Alias": n, "Paired": p,
                                                           "Connected": c, "UUIDs": [bt.A2DP_SINK]} for a, n, p, c in devs}}


ALL = st((SALON, "Salon", True, True), (BUREAU, "Bureau", False, False), (CASQUE, "Casque", False, False))
m = bt.Memory()
m.update(ALL, 1000)
check("liste : mémorisés d'abord, puis trouvés", m.choices(ALL) == [
    [SALON, "Salon · mémorisé, connecté"], [BUREAU, "Bureau · à appairer"], [CASQUE, "Casque · à appairer"]], m.choices(ALL))
only = st((SALON, "Salon", True, False))
m.update(only, 1100)
check("oublié par BlueZ au bout de 30 s : encore dans la liste", [c[0] for c in m.choices(only)] == [SALON, BUREAU, CASQUE])
again = bt.Memory()
check("plugin redémarré : liste reprise", again.seen.keys() == m.seen.keys(), again.seen)
m.update(only, 1000 + bt.SEEN_S + 1)
check("après 10 min : trouvé mais pas choisi, retiré ; mémorisé et choisi, gardés", set(m.seen) == {SALON, BUREAU}, m.seen)
check("nom affiché au lieu de l'adresse", m.label(BUREAU.lower()) == "Bureau" and m.label("Écrit à la main") == "Écrit à la main")
twins = st((SALON, "Enceinte", True, False), (BUREAU, "enceinte", True, False))
m.update(twins, 2000)
check("deux appareils du même nom : adresse montrée", all(c[0] in c[1] for c in m.choices(twins)), m.choices(twins))
before = os.stat(bt.MEMORY).st_mtime_ns
m.update(twins, 2005)
check("rien de changé : fichier pas réécrit", os.stat(bt.MEMORY).st_mtime_ns == before)
for bad in ("{", "[]", '{"seen": 5}', '{"last": 3, "seen": {"x": 1, "AA:00:00:00:00:01": [5, 5]}}'):
    with open(bt.MEMORY, "w", encoding="utf-8") as f:
        f.write(bad)
    x = bt.Memory()
    check(f"fichier abîmé ({bad[:12]}) : reparti de zéro", x.last is None and not x.seen, (x.last, x.seen))

# ---- connecté sans appairage enregistré (Paired sans Bonded) : pas mémorisé, appairé pour de bon à la demande
temp = st((SALON, "Salon", True, False), (BUREAU, "Bureau", True, True))
temp["devices"]["/dev_01"]["Bonded"], temp["devices"]["/dev_02"]["Bonded"] = True, False
m.update(temp, 2010)
check("clé provisoire : « à appairer », pas « mémorisé »", m.choices(temp) == [
    [SALON, "Salon · mémorisé"], [BUREAU, "Bureau · à appairer, connecté"]], m.choices(temp))


class FakeCtl:
    def send(self, line):
        SENT.append(line)

    def expect(self, ok, fail, timeout):
        if SENT[-1].startswith("pair"):
            temp["devices"]["/dev_02"]["Bonded"] = BONDS
        return True

    def close(self):
        pass


keep = bt.Ctl, bt.call, bt.bluez, bt.ap.stopping.wait
bt.Ctl, bt.bluez, bt.ap.stopping.wait = FakeCtl, lambda: (temp, ""), lambda t=None: False
bt.call = lambda path, iface, method, *a, **k: SENT.append(method) or ""
for BONDS in (True, False):
    SENT = []
    temp["devices"]["/dev_02"]["Bonded"] = False
    r = bt.pair()
    check("clé provisoire : coupée, puis appairée" + ("" if BONDS else ", refus de l'appareil dit"),
          SENT == ["Disconnect", f"pair {BUREAU}", f"trust {BUREAU}", f"connect {BUREAU}"] and bool(r) != BONDS, (SENT, r))
SENT = []
temp["devices"]["/dev_02"]["Bonded"] = True
check("déjà appairé pour de bon : ni coupé ni réappairé", bt.pair() == "" and SENT == [f"trust {BUREAU}", f"connect {BUREAU}"], SENT)
bt.Ctl, bt.call, bt.bluez, bt.ap.stopping.wait = keep
m.update(twins, 2020)

# ---- questions de bluetoothctl : oui pour l'appareil que l'on appaire, non à un autre
def answers(line, *prompts):
    """Réponses de l'agent aux questions, après la commande line."""
    c, (rd, wr) = bt.Ctl.__new__(bt.Ctl), os.pipe()
    sent = []
    c.buf, c.p = "", type("P", (), {"stdout": os.fdopen(rd, "rb"), "stdin": type("I", (), {"write": sent.append, "flush": lambda s: None})()})
    c.send(line)
    for q in prompts:
        os.write(wr, q.encode())
        c.expect([], [], 0.1)
    os.close(wr)
    c.p.stdout.close()
    return [x.decode().strip() for x in sent[1:]]


ACCEPT, SERVICE, PASSKEY = "[agent] Accept pairing (yes/no): ", "[agent] Authorize service 0000110b (yes/no): ", "[agent] Confirm passkey 123456 (yes/no): "
got = answers("scan bredr", ACCEPT, PASSKEY)
check("recherche en cours : un inconnu qui demande à s'appairer est refusé", got == ["no", "no"], got)
got = answers("scan bredr", "Enter PIN code: ")
check("recherche en cours : code PIN d'un inconnu : jamais le bon", len(got) == 1 and got != ["0000"], got)
got = answers(f"pair {BUREAU}", PASSKEY, SERVICE, "Enter PIN code: ")
check("appairage demandé : questions acceptées", got == ["yes", "yes", "0000"], got)
got = answers(f"pair {BUREAU}", ACCEPT)
check("appairage demandé : celui d'un autre appareil refusé", got == ["no"], got)

# ---- busctl échoue sur la liste entière à cause d'un appareil du voisinage
def fake_busctl(*args, timeout=10):
    dev = {"Address": SALON, "Alias": "Salon", "Paired": True, "Connected": True, "Class": 0x240414, "UUIDs": [bt.A2DP_SINK]}
    if "GetManagedObjects" in args:
        return None, "Failed to create new json object: Invalid argument"
    if "tree" in args:
        return "/\n/org\n/org/bluez\n/org/bluez/hci0\n/org/bluez/hci0/dev_AA_00_00_00_00_01\n/org/bluez/hci0/dev_AA_00_00_00_00_09\n" \
               "/org/bluez/hci0/dev_AA_00_00_00_00_01/player0\n", ""
    if "GetAll" in args:
        if args[3].endswith("_09"):
            return None, "Failed to create new json object: Invalid argument"
        props = dev if "dev_" in args[3] else {"Address": "B8:00:00:00:00:01", "Powered": True}
        return json.dumps({"data": [{k: {"data": v} for k, v in props.items()}]}), ""
    if "get-property" in args and args[-1] in ("Address", "Alias", "Paired"):
        return json.dumps({"data": {"Address": "AA:00:00:00:00:09", "Alias": "Voisin", "Paired": False}[args[-1]]}), ""
    return None, "Unknown property"


real, bt.busctl = bt.busctl, fake_busctl
s, e = bt.bluez()
check("liste refusée par busctl : appareils lus un par un", s and {d["Alias"] for d in s["devices"].values()} == {"Salon", "Voisin"}
      and bt.find_target(s, SALON)["Connected"] and bt.adapter(s)["Powered"], (s, e))
bt.busctl = real
check("BlueZ injoignable : liste gardée, sans état inventé", m.choices(None) == [[SALON, "Enceinte"], [BUREAU, "enceinte"]], m.choices(None))

# ---- appareil changé dans les réglages
LOG = []
bt.call = lambda path, iface, method, *a, **k: LOG.append((method, path)) or ""
bt.connect_audio = lambda d: LOG.append(("connecte", d["path"])) or ""
bt.pair = lambda: LOG.append(("appaire", bt.DEVICE)) or ""
for what, state, prev, want in (
        ("mémorisé : l'ancien déconnecté, le nouveau connecté", st((SALON, "Salon", True, True), (BUREAU, "Bureau", True, False)),
         SALON, [("Disconnect", "/dev_01"), ("connecte", "/dev_02")]),
        ("jamais appairé : appairé", ALL, SALON, [("Disconnect", "/dev_01"), ("appaire", BUREAU)]),
        ("ancien déjà parti : rien à déconnecter", st((BUREAU, "Bureau", True, False)), SALON, [("connecte", "/dev_02")]),
        ("premier choix", only, None, [("appaire", BUREAU)])):
    LOG.clear()
    bt.bluez = lambda s=state: (s, "")
    bt.switch_to(prev)
    check(f"choix d'un appareil {what}", LOG == want, LOG)
bt.DEVICE = ""
LOG.clear()
bt.bluez = lambda: (ALL, "")
bt.switch_to(SALON)
check("« Aucun » : l'ancien déconnecté, rien d'autre", LOG == [("Disconnect", "/dev_01")], LOG)

# ---- jusqu'à la page : état publié par le plugin, lu et vérifié par la page
import audiopitx_plugins as pl  # noqa: E402
pl.RUN_ROOT = T
d = os.path.join(T, pl.PREFIX + "essai")
os.makedirs(d)
bt.ap.STATUS = os.path.join(d, "status.json")
bt.ap.status("x", choices={"DEVICE": m.choices(twins)})
check("choix publiés, lus par la page", pl.read_status("essai")["choices"] == {"DEVICE": m.choices(twins)})
with open(bt.ap.STATUS, "w", encoding="utf-8") as f:
    json.dump({"t": 0, "choices": {"DEVICE": [["a", "b"], ["a\n", "b"], ["", "b"], [1, 2], "x", ["c"]] + [["z", "z"]] * 90,
                                   "x y": [["a", "b"]], "AUTRE": 5}}, f)
got = pl.read_status("essai")["choices"]
check("choix abîmés d'un plugin écartés", list(got) == ["DEVICE"] and got["DEVICE"][0] == ["a", "b"]
      and all(c == ["z", "z"] for c in got["DEVICE"][1:]) and len(got["DEVICE"]) <= 50, got)
print("Appareils Bluetooth : " + (f"{BAD} échec(s)" if BAD else "tout est bon"))
sys.exit(bool(BAD))
