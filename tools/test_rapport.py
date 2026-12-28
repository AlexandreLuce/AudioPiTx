"""Le rapport anonyme (web/audiopitx_report.py) ne laisse passer aucune donnée personnelle.
Un faux état de Pi, rempli de noms, d'adresses et de mots de passe, est donné au rapport : aucun ne doit ressortir,
ni dans le texte, ni dans le lien GitHub, ni dans les données. Usage : python tools/test_rapport.py"""
import json, os, sys, urllib.parse

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "web"))
import audiopitx_report as report                                   # noqa: E402

SECRETS = ["monpi-salon", "192.168.7.42", "10.0.0.9", "MaBox_5G", "Salon du bas", "Ampli-Cuisine", "s3cr3t-mdp",
           "AA:BB:CC:11:22:33", "usb-3f980000.usb-1.3", "jean.dupont", "token-abc123", "MonFlux"]
st = {
    "version": "2.30.0", "release": "0.9.2",
    "host": {"model": "Raspberry Pi 4 Model B Rev 1.5", "os": "Debian GNU/Linux 13 (trixie)", "kernel": "6.18.65+rpt-rpi-v8",
             "machine": "aarch64", "hostname": "monpi-salon", "ip": "192.168.7.42", "mem_total_mb": 3796,
             "uptime_s": 200000, "throttled": 0x50005, "temp_c": 51.4},
    "emitter": {"version": "2.5.0", "rate": 96000, "adc": 2, "lr_switches": 0, "xrun": 3},
    "service": {"NRestarts": "1"},
    "conf": {"VBAN_ENABLED": "1", "VBAN_FORMAT": "24I", "VBAN_IP": "10.0.0.9", "VBAN_STREAM": "MonFlux"},
    "sendspin": {"conf": {"SENDSPIN_ENABLED": "1", "SENDSPIN_NAME": "Salon du bas"}},
    "dlna": {"conf": {"DLNA_ENABLED": "1", "DLNA_NAME": "Ampli-Cuisine", "DLNA_PROFILE": "flac"}},
    "airplay": {"conf": {"AIRPLAY_ENABLED": "1", "AIRPLAY_NAME": "Ampli-Salon"},
                "status": {"devices": [{"name": "Enceinte de Paul", "ip": "192.168.7.43"}]}},
    "snapcast": {"conf": {"SNAPCAST_ENABLED": "1", "SNAPCAST_MODE": "remote", "SNAPCAST_CODEC": "flac",
                          "SNAPCAST_HOST": "192.168.7.42"}},
    "network": {"link": "ethernet", "interface": "eth0", "gateway": "192.168.7.42", "ssid": "MaBox_5G"},
    "capture": [{"card": "I2SADC", "hw_params": "format: S32_LE\nrate: 96000 (96000/1)"}],
    "cards": " 0 [Device         ]: USB-Audio - USB Audio Device\n                      Generic USB Audio at "
             "usb-3f980000.usb-1.3, full speed\n 1 [I2SADC         ]: simple-card - I2S-ADC\n                      I2S-ADC\n",
    "log": "jean.dupont s3cr3t-mdp",
}
plugins = {"plugins": [{"id": "discord", "version": "1.0.1", "active": True, "conf": {"TOKEN": "token-abc123"}},
                       {"id": "bluetooth", "version": "0.1.1", "active": False, "conf": {"DEVICE": "AA:BB:CC:11:22:33"}}]}
installed = {"release": "0.9.2", "components": {"page": "2.30.0", "engine": "2.5.0", "vban": "1.0", "plugin:discord": "1.0.1"}}

r = report.build(st, plugins, installed)
txt = report.text(r)
url = report.issue_url(r, txt)
everything = txt + "\n" + urllib.parse.unquote(url) + "\n" + json.dumps(r, ensure_ascii=False)
ok = True
for n, s in enumerate(SECRETS, 1):
    if s.lower() in everything.lower():
        ok = False
        print(f"FUITE : n° {n} de SECRETS")

want = ["Raspberry Pi 4 Model B Rev 1.5", "4 Go", "aarch64", "carte sans quartz", "96 kHz", "VBAN en marche (24I)",
        "Sendspin en marche", "DLNA en marche (flac)", "Snapcast en marche (remote, flac)", "AirPlay en marche", "discord 1.0.1",
        "bluetooth 0.1.1 (arrêté)", "Réseau : Ethernet", "3 débordement(s)", "redémarré 1 fois",
        "sous-tension, processeur bridé en ce moment; sous-tension, processeur bridé vu(s)", "51 °C", "USB Audio Device (USB-Audio)", "2,3 j"]
for w in want:
    if w not in txt:
        ok = False
        print("MANQUE :", w)
if len(url) > 8000:
    ok = False
    print("LIEN TROP LONG :", len(url))
print(txt)
print("\nTOUT EST BON" if ok else "\nDES ÉCHECS")
sys.exit(0 if ok else 1)
