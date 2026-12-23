"""Essai hors banc du choix du codec et de sa fréquence selon l'appareil (plugin Bluetooth) : bluez-alsa simulé.
Usage : python tools/test_bt_codec.py [plugins/bluetooth/main.py]"""
import ast, json, sys, types

src = open(sys.argv[1] if len(sys.argv) > 1 else "plugins/bluetooth/main.py", encoding="utf-8").read()
tree = ast.parse(src)
keep = {"explain", "unv", "pcm_codecs", "pcm_rate", "best_rate", "wanted", "select_codec", "codec_label"}
code = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in keep]
consts = [n for n in tree.body if isinstance(n, ast.Assign) and any(
    getattr(t, "id", "") in ("ERRORS", "AUTO_ORDER") for t in n.targets)]
mod = compile(ast.Module(body=consts + code, type_ignores=[]), "main.py", "exec")


def caps(**codecs):
    """Réponse de GetCodecs (busctl --json=short) : codec=[fréquences]."""
    return json.dumps({"type": "a{sa{sv}}", "data": [{
        c.replace("_", "-"): {"Capabilities": {"type": "ay", "data": [0]},
                              "SupportedSampling": {"type": "au", "data": rs}} for c, rs in codecs.items()}]})


def load(codec="auto", replies=None):
    calls, logs = [], []
    replies = list(replies or [])

    def busctl(*args, timeout=10):
        calls.append(args)
        if "GetCodecs" in args:
            return replies.pop(0), ""
        r = replies.pop(0) if replies else ""
        return ("", "") if r == "" else (None, r)
    g = {"busctl": busctl, "json": json, "CODEC": codec, "ap": types.SimpleNamespace(log=logs.append)}
    exec(mod, g)
    return g, calls, logs


ok = True
def check(name, got, want):
    global ok
    good = got == want
    ok &= good
    print(("OK  " if good else "ÉCHEC ") + f"{name} : {got!r}" + ("" if good else f" (attendu {want!r})"))


# réponse réelle d'un PC Windows 11 (SBC seul, 44,1 et 48 kHz), relevée sur le Pi 3 le 2026-12-23
PC = ('{"type":"a{sa{sv}}","data":[{"SBC":{"Capabilities":{"type":"ay","data":[63,255,2,53]},'
      '"SupportedChannels":{"type":"ay","data":[1,2,2,2]},"SupportedSampling":{"type":"au","data":[44100,48000]}}}]}')
g, calls, _ = load(replies=[PC])
check("GetCodecs d'un PC Windows", g["pcm_codecs"]("/pcm"), {"SBC": [44100, 48000]})
g, _, _ = load(replies=["pas du json"])
check("réponse illisible", g["pcm_codecs"]("/pcm"), {})

g, _, _ = load()
br = g["best_rate"]
check("moteur 96 kHz, appareil 44,1/48", br([44100, 48000], 96000), 48000)
check("moteur 48 kHz", br([44100, 48000], 48000), 48000)
check("moteur 44,1 kHz", br([44100, 48000], 44100), 44100)
check("moteur 88,2 kHz", br([44100, 48000], 88200), 44100)
check("moteur 192 kHz, LDAC jusqu'à 96", br([44100, 48000, 88200, 96000], 192000), 96000)
check("moteur 96 kHz, appareil 44,1 seul : pas de préférence", br([44100], 96000), None)
check("moteur inconnu", br([44100, 48000], 0), None)
check("fréquences inconnues", br([], 96000), None)

pcm = {"codecs": {"SBC": [44100, 48000], "aptX": [44100, 48000], "aptX-HD": [44100, 48000], "LDAC": [96000]}}
check("auto : aptX HD d'abord", g["wanted"](pcm, 96000), ("aptX-HD", 48000))
check("auto : SBC seul (PC)", g["wanted"]({"codecs": {"SBC": [44100, 48000]}}, 44100), ("SBC", 44100))
check("auto : LDAC jamais choisi seul", g["wanted"]({"codecs": {"LDAC": [96000]}}, 96000), (None, None))
check("auto : appareil sans codec connu", g["wanted"]({"codecs": {}}, 96000), (None, None))
g, _, _ = load(codec="LDAC")
check("LDAC demandé, 96 kHz", g["wanted"](pcm, 96000), ("LDAC", 96000))
g, _, _ = load(codec="aptX")
check("aptX demandé, appareil sans aptX", g["wanted"]({"codecs": {"SBC": [48000]}}, 96000), (None, None))

g, calls, logs = load()
check("SelectCodec avec fréquence", (g["select_codec"]("/pcm", "SBC", 48000), calls[-1][-6:]),
      ("", ("sa{sv}", "SBC", "1", "Sampling", "u", "48000")))
g, calls, logs = load()
check("SelectCodec sans fréquence", (g["select_codec"]("/pcm", "aptX-HD"), calls[-1][-3:]), ("", ("sa{sv}", "aptX-HD", "0")))
g, calls, logs = load(replies=["Call failed: Not supported"])
r = g["select_codec"]("/pcm", "aptX-HD", 44100)
check("fréquence refusée : codec gardé à celle de l'appareil", (r, len(calls), calls[-1][-1], len(logs)),
      ("", 2, "0", 1))
g, calls, logs = load(replies=["Call failed: Not supported", "Call failed: Not supported"])
check("codec refusé : erreur rendue", g["select_codec"]("/pcm", "aptX-HD", 44100), "Call failed: Not supported")

g, _, _ = load()
check("fréquence lue (bluez-alsa 4.3 : Sampling)", g["pcm_rate"]({"Sampling": 48000}), 48000)
check("fréquence lue (avant : Rate)", g["pcm_rate"]({"Rate": 44100}), 44100)
print("TOUT EST BON" if ok else "DES ÉCHECS")
sys.exit(0 if ok else 1)
