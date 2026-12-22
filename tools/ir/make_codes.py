"""Bibliothèque de codes du plugin Télécommande infrarouge (plugins/ir/codes.json), tirée de deux bases publiques :
- IRDB (github.com/probonopd/irdb, codes/<marque>/<type>/<D>,<S>.csv) : notation IRP, protocole, D, S, F ;
- Flipper-IRDB (github.com/Lucaslhm/Flipper-IRDB) : relevés décodés par irproto (voir tools/ir/README.md).
Chaque touche ci-dessous a été relevée dans la source indiquée pour son appareil. Les codes d'une marque restent les
mêmes d'un modèle à l'autre pendant des années, mais pas toujours : « Tester » dans la page du plugin, et
l'apprentissage, restent la référence. « verify » : codes d'une source unique, non recoupés.

Lancer : python3 tools/ir/make_codes.py (écrit plugins/ir/codes.json, vérifie chaque code avec irproto)."""
import json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.join(HERE, "..", "..", "plugins", "ir")
sys.path.insert(0, PLUGIN)
import irproto as ir  # noqa: E402

# Touches connues : libellé, famille (power, volume, input, transport, other). Les entrées alimentent la liste
# « Entrée » de Home Assistant.
KEYS = {
    "power": ("Marche / veille", "power"), "power_on": ("Marche", "power"), "power_off": ("Veille", "power"),
    "vol_up": ("Volume +", "volume"), "vol_down": ("Volume −", "volume"), "mute": ("Sourdine", "volume"),
    "in_cd": ("CD", "input"), "in_phono": ("Phono", "input"), "in_tuner": ("Tuner", "input"),
    "in_aux": ("Aux", "input"), "in_line": ("Line", "input"), "in_line1": ("Line 1", "input"),
    "in_line2": ("Line 2", "input"), "in_tape": ("Tape", "input"), "in_cdr": ("CD-R", "input"),
    "in_tv": ("TV", "input"), "direct": ("Direct", "other"),
    "play": ("Lecture", "transport"), "pause": ("Pause", "transport"), "play_pause": ("Lecture / pause", "transport"),
    "stop": ("Stop", "transport"), "prev": ("Précédent", "transport"), "next": ("Suivant", "transport"),
    "open": ("Ouvrir / fermer", "transport"),
}

# id, marque, type (amp : ampli, préampli, ampli-tuner ; cd : lecteur CD), modèles, source, touches
# touches : "clé": "protocole D.F" ou "protocole D.S.F" ; "clé=Libellé": … pour un libellé propre à l'appareil
DEVICES = [
    ("yamaha-amp", "Yamaha", "amp", "A-S…, R-S…, RX-V…, AX-… (code 7A)",
     "IRDB Yamaha/Amplifier/122,-1 ; Yamaha/Receiver/122,-1 ; Flipper-IRDB Yamaha_A-S201",
     {"power": "nec1 122.31", "power_on": "nec1 122.29", "power_off": "nec1 122.30",
      "vol_up": "nec1 122.26", "vol_down": "nec1 122.27", "mute": "nec1 122.28",
      "in_phono": "nec1 122.20", "in_cd": "nec1 122.21", "in_tuner": "nec1 122.22",
      "in_line1=Line 1 / DVD": "nec1 122.193", "in_line2=Line 2 / MD-Tape": "nec1 122.24"}),
    ("yamaha-cd", "Yamaha", "cd", "CD-S…, CDX-… (code 79)", "IRDB Yamaha/CD Player/121,-1",
     {"power": "nec1 121.96", "power_on": "nec1 121.126", "power_off": "nec1 121.127", "play": "nec1 121.2",
      "pause": "nec1 121.85", "stop": "nec1 121.86", "prev": "nec1 121.4", "next": "nec1 121.7",
      "open": "nec1 121.1"}),
    ("marantz-amp", "Marantz", "amp", "PM…, SR… (RC5, entrées par système)",
     "IRDB Marantz/Amplifier/16 à 26,-1 ; Marantz/Receiver/16,-1",
     {"power": "rc5 16.12", "vol_up": "rc5 16.16", "vol_down": "rc5 16.17", "mute": "rc5 16.13",
      "direct=Source Direct": "rc5 16.34", "in_cd": "rc5 20.63", "in_phono": "rc5 21.63", "in_tuner": "rc5 17.63",
      "in_tape=Recorder 2 / Tape": "rc5 18.63", "in_cdr=Recorder 1 / CD-R": "rc5 26.63"}),
    ("marantz-cd", "Marantz", "cd", "CD…, SA… (RC5, système 20)",
     "IRDB Marantz/CD Player/20,-1 ; Flipper-IRDB Marantz_CD5003",
     {"power": "rc5 20.12", "play": "rc5 20.53", "pause": "rc5 20.48", "stop": "rc5 20.54", "prev": "rc5 20.33",
      "next": "rc5 20.32", "open": "rc5 20.45"}),
    ("sony-amp", "Sony", "amp", "TA-F…, STR-D… (Sony 12 bits, appareil 16)", "IRDB Sony/Receiver/16,-1",
     {"power": "sony12 16.21", "power_on": "sony12 16.46", "power_off": "sony12 16.47", "vol_up": "sony12 16.18",
      "vol_down": "sony12 16.19", "mute": "sony12 16.20", "in_cd": "sony12 16.37", "in_phono": "sony12 16.32",
      "in_tuner": "sony12 16.33", "in_aux": "sony12 16.29", "in_tape": "sony12 16.35"}),
    ("sony-avr", "Sony", "amp", "STR-DH…, STR-DN… récents (Sony 15 bits, appareil 48)",
     "IRDB Sony/Receiver/48,-1 ; Flipper-IRDB Sony_STR-DH550",
     {"power": "sony15 48.21", "power_on": "sony15 48.46", "power_off": "sony15 48.47", "vol_up": "sony15 48.18",
      "vol_down": "sony15 48.19", "mute": "sony15 48.20", "in_cd=CD / SA-CD": "sony15 48.37",
      "in_phono": "sony15 48.32", "in_tuner": "sony15 48.33", "in_aux": "sony15 48.29",
      "in_tv=TV / Sat": "sony15 48.106"}),
    ("sony-cd", "Sony", "cd", "CDP-… (Sony 12 bits, appareil 17)", "IRDB Sony/CD Player/17,-1",
     {"power": "sony12 17.21", "play": "sony12 17.50", "pause": "sony12 17.57", "stop": "sony12 17.56",
      "prev": "sony12 17.48", "next": "sony12 17.49", "open": "sony12 17.22"}),
    ("pioneer-amp", "Pioneer", "amp", "A-…, VSX-…, SX-… (code A5)",
     "IRDB Pioneer/Receiver/165,-1 ; Pioneer/Amplifier/165,-1 ; Flipper-IRDB Pioneer_AXD7741",
     {"power": "pioneer 165.28", "power_on": "pioneer 165.26", "power_off": "pioneer 165.27",
      "vol_up": "pioneer 165.10", "vol_down": "pioneer 165.11", "mute": "pioneer 165.18",
      "in_cd": "pioneer 165.76", "in_phono": "pioneer 165.77", "in_tuner": "pioneer 165.71",
      "in_line": "pioneer 165.79", "in_tape=Tape 1": "pioneer 165.78"}),
    ("pioneer-cd", "Pioneer", "cd", "PD-… (code A2)", "IRDB Pioneer/CD Player/162,-1 ; Pioneer/Unknown_CD/162,-1",
     {"power": "pioneer 162.28", "play": "pioneer 162.23", "pause": "pioneer 162.24", "stop": "pioneer 162.22",
      "prev": "pioneer 162.17", "next": "pioneer 162.16", "open": "pioneer 162.81"}),
    ("denon-amp", "Denon", "amp", "PMA-…, DRA-…, AVR-… jusqu'aux années 2010 (protocole Denon, appareil 2)",
     "IRDB Denon/Receiver/2,-1 ; Denon/Amplifier/2,-1",
     {"power": "denon 2.80", "power_on": "denon 2.121", "power_off": "denon 2.122", "vol_up": "denon 2.77",
      "vol_down": "denon 2.76", "mute": "denon 2.75", "in_phono": "denon 2.65", "in_cd": "denon 2.66",
      "in_tuner": "denon 2.67", "in_aux=Aux / Video 1": "denon 2.68"}),
    ("denon-amp-k", "Denon", "amp", "PMA-…AE récents (Denon-Kaseikyo)", "Flipper-IRDB Denon_PMA-510AE",
     {"power": "denon-k 7.1.16", "vol_up": "denon-k 7.1.13", "vol_down": "denon-k 7.1.12", "mute": "denon-k 7.1.11"},
     True),
    ("denon-cd", "Denon", "cd", "DCD-… (protocole Denon, appareil 8)", "IRDB Denon/CD Player/8,-1",
     {"power_on": "denon 8.115", "power_off": "denon 8.125", "play": "denon 8.92", "pause": "denon 8.93",
      "stop": "denon 8.94", "prev": "denon 8.89", "next": "denon 8.88", "open": "denon 8.80"}),
    ("onkyo-amp", "Onkyo", "amp", "A-…, TX-… (code D2-6D)", "IRDB Onkyo/Amplifier/210,109 ; Onkyo/Receiver/210,109",
     {"power": "nec1 210.109.4", "vol_up": "nec2 210.109.2", "vol_down": "nec2 210.109.3", "mute": "nec1 210.109.5",
      "in_cd": "nec1 210.109.9", "in_phono": "nec1 210.109.10", "in_tuner": "nec1 210.109.11",
      "in_aux": "nec1 210.109.6", "in_tape=Tape 1": "nec1 210.109.8", "direct": "nec1 210.109.68"}),
    ("onkyo-cd", "Onkyo", "cd", "C-… (code D2-2C)", "IRDB Onkyo/CD Player/210,44",
     {"play": "nec1 210.44.27", "pause": "nec1 210.44.31", "stop": "nec1 210.44.28", "prev": "nec1 210.44.30",
      "next": "nec1 210.44.29", "open": "nec1 210.44.11"}),
    ("nad-amp", "NAD", "amp", "C 3…, C 5…, D 3020 (code 87-7C)",
     "IRDB NAD/Amplifier/135,124 ; NAD/Receiver/135,124 ; Flipper-IRDB NAD_Amp_1",
     {"power": "nec1 135.124.128", "power_on": "nec1 135.124.37", "power_off": "nec1 135.124.200",
      "vol_up": "nec1 135.124.136", "vol_down": "nec1 135.124.140", "mute": "nec1 135.124.148",
      "in_cd": "nec1 135.124.133", "in_phono=Phono / Disc": "nec1 135.124.137", "in_tuner": "nec1 135.124.221",
      "in_aux": "nec1 135.124.155", "in_tape=Tape 1": "nec1 135.124.141"}),
    ("nad-cd", "NAD", "cd", "C 5…, C 5x6 (code 87-7C)", "IRDB NAD/CD Player/135,124 ; Flipper-IRDB NAD_Amp_1",
     {"play": "nec1 135.124.1", "pause": "nec1 135.124.74", "stop": "nec1 135.124.2", "prev": "nec1 135.124.5",
      "next": "nec1 135.124.6", "open": "nec1 135.124.72"}),
    ("cambridge-amp", "Cambridge Audio", "amp", "Azur 340A à 851A (RC5, système 16)",
     "Flipper-IRDB CambridgeAudio_650A, CAMBRIDGE AUDIO 851A",
     {"power": "rc5 16.12", "power_on": "rc5 16.14", "power_off": "rc5 16.15", "vol_up": "rc5 16.16",
      "vol_down": "rc5 16.17", "mute": "rc5 16.13", "in_cd": "rc5 16.5", "in_tuner": "rc5 16.3",
      "in_aux": "rc5 16.4"}),
    ("cambridge-cd", "Cambridge Audio", "cd", "Azur 340C à 851C (RC5, système 20)",
     "Flipper-IRDB CambridgeAudio_650A ; même jeu que Marantz/CD Player/20",
     {"power": "rc5 20.12", "play": "rc5 20.53", "pause": "rc5 20.48", "stop": "rc5 20.54", "prev": "rc5 20.33",
      "next": "rc5 20.32", "open": "rc5 20.45"}),
    ("arcam-amp", "Arcam", "amp", "A…, FMJ, AV… (RC5, système 16)",
     "IRDB Arcam/Pre-Amplifier/16,-1 ; Arcam/Receiver/16,-1",
     {"power": "rc5 16.12", "power_on": "rc5 16.123", "power_off": "rc5 16.124", "vol_up": "rc5 16.16",
      "vol_down": "rc5 16.17", "mute": "rc5 16.13", "in_cd": "rc5 16.7", "in_tuner": "rc5 16.3",
      "in_aux": "rc5 16.8", "in_tape": "rc5 16.5", "direct": "rc5 16.10"}),
    ("arcam-cd", "Arcam", "cd", "CD… (RC5, système 20)", "IRDB Arcam/CD Player/20,-1",
     {"power_on": "rc5 20.123", "power_off": "rc5 20.124", "play": "rc5 20.53", "pause": "rc5 20.48",
      "stop": "rc5 20.54", "prev": "rc5 20.33", "next": "rc5 20.32", "open": "rc5 20.45"}),
    ("rotel-amp", "Rotel", "amp", "RA-… (code 83-11)", "Flipper-IRDB _Converted_/IR_Plus/ROTEL/RA-Series",
     {"power": "nec1 131.17.0", "power_on": "nec1 131.17.152", "power_off": "nec1 131.17.128",
      "vol_up": "nec1 131.17.22", "vol_down": "nec1 131.17.23", "in_cd": "nec1 131.17.1",
      "in_tuner": "nec1 131.17.2", "in_aux=Aux 1": "nec1 131.17.3", "in_phono": "nec1 131.17.10",
      "in_tape=Tape 1": "nec1 131.17.5"}, True),
    ("rotel-pre", "Rotel", "amp", "préamplis RC-… (code 88-C1)", "Flipper-IRDB _Converted_/IR_Plus/ROTEL/RC-Series",
     {"power_on": "nec1 136.193.230", "power_off": "nec1 136.193.254", "vol_up": "nec1 136.193.151",
      "vol_down": "nec1 136.193.23", "in_cd": "nec1 136.193.127", "in_phono": "nec1 136.193.175",
      "in_tuner": "nec1 136.193.191", "in_aux=Aux 1": "nec1 136.193.31", "in_tape=Tape 1": "nec1 136.193.95"}, True),
    ("rotel-cd", "Rotel", "cd", "RCD-… (code 83-12)", "Flipper-IRDB _Converted_/Pronto/Rotel/RCD-1072",
     {"play": "nec1 131.18.19", "pause": "nec1 131.18.11", "stop": "nec1 131.18.15", "prev": "nec1 131.18.14",
      "next": "nec1 131.18.26", "open": "nec1 131.18.16"}, True),
    ("technics-amp", "Technics", "amp", "SU-… (Panasonic-Kaseikyo, 160.0)",
     "Flipper-IRDB _Converted_/IR_Plus/TECHNICS/SUA700",
     {"power": "panasonic 160.0.61", "vol_up": "panasonic 160.0.32", "vol_down": "panasonic 160.0.33",
      "in_cd": "panasonic 160.0.148", "in_phono": "panasonic 160.0.144", "in_tuner": "panasonic 160.0.146",
      "in_aux": "panasonic 160.0.154", "in_tape=Tape 1": "panasonic 160.0.150"}, True),
    ("technics-cd", "Technics", "cd", "SL-P… (Panasonic-Kaseikyo, 160.10)",
     "Flipper-IRDB _Converted_/IR_Plus/TECHNICS/SL-PS700, SL-P-Series",
     {"power": "panasonic 160.10.61", "play": "panasonic 160.10.10", "pause": "panasonic 160.10.6",
      "stop": "panasonic 160.10.0", "prev": "panasonic 160.10.73", "next": "panasonic 160.10.74",
      "open": "panasonic 160.10.1"}),
    ("hk-amp", "Harman Kardon", "amp", "HK…, AVR… (code 80-70)", "IRDB Harman Kardon/Receiver/128,112",
     {"power": "nec1 128.112.192", "power_on": "nec1 128.112.156", "power_off": "nec1 128.112.159",
      "vol_up": "nec1 128.112.199", "vol_down": "nec1 128.112.200", "mute": "nec1 128.112.193",
      "in_cd": "nec1 128.112.196", "in_phono": "nec1 128.112.194", "in_tuner": "nec1 128.112.129",
      "in_aux": "nec1 128.112.180"}),
    ("hk-cd", "Harman Kardon", "cd", "HD… (code 80-70)", "IRDB Harman Kardon/CD Player/128,112",
     {"power_on": "nec1 128.112.86", "power_off": "nec1 128.112.87", "play": "nec1 128.112.2",
      "pause": "nec1 128.112.3", "stop": "nec1 128.112.1", "prev": "nec1 128.112.5", "next": "nec1 128.112.4",
      "open": "nec1 128.112.0"}),
    ("kenwood-amp", "Kenwood", "amp", "KA-…, KRF-… (code B8-00)", "IRDB Kenwood/Amplifier/184,0",
     {"power": "nec1 184.0.157", "vol_up": "nec1 184.0.155", "vol_down": "nec1 184.0.154", "mute": "nec1 184.0.156"}),
    ("kenwood-cd", "Kenwood", "cd", "DP-… (code B6)", "IRDB Kenwood/CD Player/182,-1",
     {"power": "nec1 182.145", "play_pause": "nec1 182.19", "stop": "nec1 182.17", "prev": "nec1 182.22",
      "next": "nec1 182.23", "open": "nec1 182.16"}),
    ("teac-cd", "TEAC", "cd", "CD-P…, PD-… (code 86-61, aussi anciens Rotel RCD)",
     "IRDB TEAC/Unknown_CD/134,97 ; Flipper-IRDB _Converted_/Pronto/Rotel/CD_PLAYER",
     {"play": "nec1 134.97.8", "pause": "nec1 134.97.5", "stop": "nec1 134.97.9", "prev": "nec1 134.97.4",
      "next": "nec1 134.97.0"}),
]
TYPES = {"amp": "Ampli, préampli ou ampli-tuner", "cd": "Lecteur CD"}
SHORT = {"amp": "ampli", "cd": "lecteur CD"}


def parse(txt):
    p, nums = txt.split()
    v = [int(x) for x in nums.split(".")]
    d, s, f = (v[0], -1, v[1]) if len(v) == 2 else v
    return ir.check({"p": p, "d": d, "s": s, "f": f})


def main():
    out, seen = [], set()
    for row in DEVICES:
        did, brand, kind, models, source, keys = row[:6]
        verify = len(row) > 6 and row[6]
        assert did not in seen, did
        seen.add(did)
        items = []
        for k, code in keys.items():
            kid, _, label = k.partition("=")
            assert kid in KEYS, (did, kid)
            c = parse(code)
            ir.encode(c)                        # codable
            items.append({"id": kid, "label": label or KEYS[kid][0], "kind": KEYS[kid][1], "code": c})
        out.append({"id": did, "brand": brand, "type": kind, "name": f"{brand} · {SHORT[kind]}",
                    "models": models, "source": source, "verify": bool(verify), "keys": items})
    data = {"version": 1,
            "about": "Codes relevés dans IRDB (github.com/probonopd/irdb) et Flipper-IRDB "
                     "(github.com/Lucaslhm/Flipper-IRDB) ; généré par tools/ir/make_codes.py",
            "types": TYPES, "keys": {k: {"label": v[0], "kind": v[1]} for k, v in KEYS.items()}, "devices": out}
    path = os.path.join(PLUGIN, "codes.json")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
        f.write("\n")
    brands = sorted({d["brand"] for d in out})
    print(f"{path} : {len(out)} appareils, {sum(len(d['keys']) for d in out)} touches, {len(brands)} marques "
          f"({', '.join(brands)})")


if __name__ == "__main__":
    main()
