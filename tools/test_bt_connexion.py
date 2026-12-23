"""Essai hors banc de connect_audio() du plugin Bluetooth : BlueZ et bluez-alsa simulés.
Usage : python tools/test_bt_connexion.py [plugins/bluetooth/main.py]"""
import ast, sys, threading, types

src = open(sys.argv[1] if len(sys.argv) > 1 else "plugins/bluetooth/main.py", encoding="utf-8").read()
tree = ast.parse(src)
keep = {"explain", "audio_up", "connect_audio"}
code = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in keep]
consts = [n for n in tree.body if isinstance(n, ast.Assign) and any(
    getattr(t, "id", "") in ("ERRORS", "A2DP_SINK", "CONNECT_TIMEOUT_S") for t in n.targets)]
mod = ast.Module(body=consts + code, type_ignores=[])


class FakeBluez:
    """Scénario : liste des réponses à ConnectProfile/Connect ; état connecté et PCM."""
    def __init__(self, replies, connected=False, pcm=False, connect_after_polls=None):
        self.replies, self.connected, self.pcm = list(replies), connected, pcm
        self.calls, self.polls, self.after = [], 0, connect_after_polls

    def busctl(self, *args, timeout=10):
        if args[0] == "get-property":
            self.polls += 1
            if self.after is not None and self.polls >= self.after:
                self.connected = self.pcm = True
            return ("b " + ("true" if self.connected else "false") + "\n"), ""
        self.calls.append((args[4], timeout))
        r = self.replies.pop(0) if self.replies else ""
        if r == "":
            self.connected = self.pcm = True
            return "", ""
        return None, r


class Stop:
    def wait(self, s):
        return False                                   # pas de vraie attente dans l'essai


def run(fb, uuids=("0000110b-0000-1000-8000-00805f9b34fb",)):
    g = {"busctl": fb.busctl, "bluealsa_pcm": lambda mac: {"path": "/pcm"} if fb.pcm else None,
         "ap": types.SimpleNamespace(stopping=Stop())}
    exec(compile(mod, "main.py", "exec"), g)
    return g["connect_audio"]({"path": "/org/bluez/hci0/dev_X", "Address": "AA:BB:CC:DD:EE:FF", "UUIDs": list(uuids)})


ok = True
def check(name, got, want, fb, ncalls, method=None):
    global ok
    good = got == want and len(fb.calls) == ncalls and (method is None or all(c[0] == method for c in fb.calls))
    ok &= good
    print(("OK  " if good else "ÉCHEC ") + f"{name} : renvoie {got!r}, appels {fb.calls}")

fb = FakeBluez([""]); check("connexion simple, profil A2DP seul", run(fb), "", fb, 1, "ConnectProfile")
fb = FakeBluez([]); fb.connected = fb.pcm = True; check("liaison son déjà ouverte : aucun appel", run(fb), "", fb, 0)
fb = FakeBluez([""], connected=True, pcm=False); check("connecté sans son : ConnectProfile quand même", run(fb), "", fb, 1)
fb = FakeBluez(["Call failed: In Progress"], connect_after_polls=4)
check("In Progress puis la connexion en cours aboutit", run(fb), "", fb, 1)
fb = FakeBluez(["Call failed: In Progress", ""]); check("In Progress, 20 s sans résultat, 2e essai réussi", run(fb), "", fb, 2)
fb = FakeBluez(["Call failed: In Progress", "Call failed: In Progress"])
check("In Progress deux fois : message traduit", run(fb), "opération déjà en cours", fb, 2)
fb = FakeBluez(["Call failed: Already Connected"]); check("Already Connected = réussite", run(fb), "", fb, 1)
fb = FakeBluez(["Call failed: page-timeout"])
check("appareil éteint : un seul essai, message traduit", run(fb), "appareil injoignable (éteint, hors de portée ou déjà connecté ailleurs)", fb, 1)
fb = FakeBluez([""]); check("appareil sans UUID A2DP annoncé : Connect", run(fb, uuids=()), "", fb, 1, "Connect")
fb = FakeBluez([""]); run(fb); t = fb.calls[0][1]
ok &= t >= 45; print(("OK  " if t >= 45 else "ÉCHEC ") + f"délai de busctl {t} s")
print("TOUT EST BON" if ok else "DES ÉCHECS")
sys.exit(0 if ok else 1)
