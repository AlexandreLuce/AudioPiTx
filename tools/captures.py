#!/usr/bin/env python3
"""Images de la page web pour le README et le wiki (docs/img/interface-*.png), sans Raspberry Pi, en trois langues.

La vraie page, dans un navigateur sans écran, avec des valeurs d'exemple : niveaux d'une musique inventée, réglages, noms et
adresses imaginaires (aucune donnée d'un vrai réseau). Ce sont des illustrations, pas des mesures.

Aussi : carte Sirène dub, pages des plugins MIDI, Télécommande et Analyse audio (numpy), vumètres animés (APNG), image d'en-tête
du README (ordinateur et téléphone) et image de partage du dépôt (à envoyer à la main : Settings, Social preview).

Usage : python3 tools/captures.py --url ADRESSE --etats DOSSIER --sortie DOSSIER [--langue fr|en|de]
  (page lancée sur la fausse arborescence de tools/test_api.py, états écrits dans DOSSIER : voir tools/test_page.py)"""
import importlib.util
import base64, json, math, os, random, shutil, struct, subprocess, sys, tempfile, threading, time, zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_page as tp  # noqa: E402

EQ = {"eq_on": 1, "bypass": 0, "gain": 0.0, "in_gain": 3.0, "b1_gain": 4.5, "b1_freq": 90.0, "b1_q": 0.71, "b2_gain": -2.0,
      "b2_freq": 350.0, "b2_q": 1.1, "b3_gain": 1.5, "b3_freq": 2600.0, "b3_q": 0.9, "b4_gain": 3.0, "b4_freq": 9000.0, "b4_q": 0.71,
      "geq_on": 1, "geq_bypass": 0, "flt_on": 1, "flt_bypass": 0, "flt_type": 0, "flt_slope": 1, "flt_freq": 6000.0,
      "flt_res": 45.0, "flt2_bypass": 0, "flt2_type": 1, "flt2_slope": 1, "flt2_freq": 45.0, "flt2_res": 30.0, "fx_on": 1, "fx_bypass": 0,
      **{f"geq_{i}": g for i, g in enumerate((3.0, 2.0, 0.5, -1.5, -2.5, -1.0, 1.0, 2.5, 3.5, 2.0), 1)}}
HOST = {"model": "Raspberry Pi 3 Model B Rev 1.2", "os": "Debian GNU/Linux 13 (trixie)", "kernel": "6.18.65+rpt-rpi-v8",
        "hostname": "audiopitx", "ip": "192.168.1.30", "uptime_s": 266400, "mem_total_mb": 904, "mem_avail_mb": 583,
        "disk_total_gb": 15.1, "disk_free_gb": 10.8, "throttled": 0, "load": ["0.42", "0.38", "0.35"], "temp_c": 52.1,
        "sd": {"boot_mb": 310.0, "day_mb": 96.0, "span_h": 24.0, "since_boot": False}, "usb": {"state": "none"}}
WIFI = {"available": True, "device": "wlan0", "state": "connected", "connection": "Maison", "hostname": "audiopitx", "ap_active": False,
        "radio": {"on": True, "wanted": True, "saved": True, "off_left_s": 0}, "ssid": "Maison", "signal": 72, "channel": "11", "freq": "2462",
        "ip": "192.168.1.30", "ethernet": False, "online": True, "country": "FR", "countries": {"FR": "France"}, "job": None, "watchdog": {},
        "known": [{"name": "Maison", "uuid": "1", "ssid": "Maison", "autoconnect": True, "priority": 0, "active": True, "hidden": False,
                   "powersave": ""}],
        "ap": {"enabled": True, "ssid": "AudioPiTx-1234", "password": "motdepasse", "delay": 120, "address": "10.42.0.1", "delays": [60, 120, 300]}}
CAPTURE = [{"card": "I2SADC", "hw_params": "access: RW_INTERLEAVED\nformat: S32_LE\nsubformat: STD\nchannels: 2\n"
            "rate: 96000 (96000/1)\nperiod_size: 256\nbuffer_size: 4096"}]
LOG = ("%(iso)s+01:00 audiopitx systemd[1]: Started audiopitx-engine.service.\n"
       "%(iso)s+01:00 audiopitx audiopitx-engine[812]: Carte ADC à quartz détectée : elle fournit ses horloges")
# Réponses de la page complétées avant affichage (le reste vient du vrai serveur)
WRAP = """(() => {
  const D = %s, real = window.fetch.bind(window);
  const rows = ["engine", "vban", "dlna"].map(id => ({id, name: {engine: "Moteur audio", vban: "VBAN", dlna: "DLNA"}[id], state: "ok", issues: []}));
  window.fetch = async (u, o) => {
    const path = String(u).split("?")[0], r = await real(u, o);
    if (!["/api/status", "/api/wifi", "/api/config", "/api/events", "/api/update"].includes(path) || (o && o.method === "POST")) return r;
    let j = await r.json();
    if (path === "/api/wifi") j = D.wifi;
    if (path === "/api/update") Object.assign(j, {latest: {...j.latest, tag: "v" + j.installed.release, release: j.installed.release,
      name: "AudioPiTx " + j.installed.release}, changes: [], available: false, job: null});
    if (path === "/api/events") j = {events: D.events};
    if (path === "/api/config") Object.assign(j, D.conf);
    if (path === "/api/status") {
      Object.assign(j.conf, D.conf);
      Object.assign(j, {host: D.host, pps: 401.6, pps_span_s: 5, cpu: 9.4, cpu_detail: {engine: 7.9, vban: 1.5}, since_s: 265800,
        udp_sndbuf_errors: 0, capture: D.capture, log: D.log, update: {available: false}, auth: {mode: "password", min: 8, max: 128},
        network: {interface: "wlan0", gateway: "192.168.1.1", link: "wifi", signal: 72, level_dbm: -54, state: "ok",
          ping: {count: 60, loss_pct: 0, avg_ms: 3.1, max_ms: 7.8}},
        health: {state: "ok", window_s: 60, flows: rows}, events: {rev: "demo", count: 1}});
      Object.assign(j.service, {ActiveEnterTimestamp: D.started, MainPID: "812"});
      j.dlna.installed = j.sendspin.installed = j.snapcast.installed = j.airplay.installed = true;
      j.dlna.conf.DLNA_ENABLED = "1";
      j.sendspin.status = j.snapcast.status = j.airplay.status = null;
      j.sendspin.service = j.snapcast.service = j.airplay.service = "inactive";
    }
    return new Response(JSON.stringify(j), {status: 200, headers: {"Content-Type": "application/json"}});
  };
})()"""
CONF = {"VBAN_IP": "192.168.1.50", "VBAN_STREAM": "Stream1", "VBAN_FORMAT": "24I", "VBAN_BUFSIZE": "4096"}


NAMES = {"en": {"Lecteur de la cuisine": "Kitchen player", "Téléviseur du salon": "Living room TV", "Enceinte du salon": "Living room speaker",
                "Diffusion dans le salon": "Streaming to the living room"},
         "de": {"Lecteur de la cuisine": "Player in der Küche", "Téléviseur du salon": "Fernseher im Wohnzimmer", "Enceinte du salon": "Lautsprecher im Wohnzimmer",
                "Diffusion dans le salon": "Übertragung ins Wohnzimmer"}}


def real_names(s, lang="fr"):
    """Adresses d'exemple des états d'essai (192.0.2.x) : écrites comme celles d'un réseau de maison ; appareils nommés dans la langue."""
    s = json.dumps(s, ensure_ascii=False).replace("192.0.2.", "192.168.1.")
    for a, b in NAMES.get(lang, {}).items():
        s = s.replace(a, b)
    return json.loads(s)


class Demo(tp.Statuses):
    """États des services ; le lecteur DLNA reçoit du son : 96 kHz, 24 bits, stéréo."""

    def write(self):
        if self.svc["dlna"]["clients"]:
            self.svc["dlna"]["clients"][0].update(bytes=int((time.time() % 1e6) * 576000), since=time.time() - 5400)
        super().write()


class Music(threading.Thread):
    """Relevé du moteur 20 fois par seconde : niveaux qui bougent comme une musique, réglages d'exemple."""

    def __init__(self, env, level):
        super().__init__(daemon=True)
        self.path, self.lv, self.rnd, self.stop = env["AUDIOPITX_LEVEL"], level, random.Random(4), threading.Event()
        self.lv["eq"] = {**level["eq"], **EQ}
        self.lv.update(bitperfect=0, mix=1.0, gmix=1.0, fmix=1.0, fmix2=1.0, version=engine_version())

    def run(self):
        while not self.stop.wait(0.05):
            t = time.time()
            beat = 5 * math.exp(-((t * 2) % 1) * 4)
            v = lambda base: round(base + beat + self.rnd.uniform(-1.2, 1.2), 1)  # noqa: E731
            pair = lambda base: [[v(base), round(base - 9 + beat / 3, 1), 0], [v(base - 0.7), round(base - 9.4 + beat / 3, 1), 0]]  # noqa: E731
            self.lv.update({"in": pair(-15), "out": pair(-13), "pbands": [v(b) for b in (-20, -25, -27, -34)],
                            "bands": [v(b) for b in (-26, -23, -25, -29, -30, -31, -31, -32, -35, -40)], "fx": [1, 1]})
            tp.Statuses.put(self.path, dict({"t": t}, **{k: x for k, x in self.lv.items() if k != "t"}))


def engine_version():
    with open(os.path.join(tp.ROOT, "release.json"), encoding="utf-8") as f:
        return json.load(f)["components"]["engine"]


def shot(dt, path, w, h=None, max_h=12000):
    dt.call("Emulation.setDeviceMetricsOverride", width=w, deviceScaleFactor=1, mobile=False,
            height=h or min(int(dt.js("document.documentElement.scrollHeight")), max_h))
    dt.js("document.activeElement.blur(); window.scrollTo(0, 0)")
    dt.pump(1.2)
    with open(path, "wb") as f:
        f.write(base64.b64decode(dt.call("Page.captureScreenshot", format="png")["data"]))
    dt.call("Emulation.setDeviceMetricsOverride", width=w, height=900, deviceScaleFactor=1, mobile=False)


def clip(dt, path, sel, pad=0):
    """Une carte seule."""
    b = dt.js(f"(() => {{ const r = document.querySelector({json.dumps(sel)}).getBoundingClientRect(); return [r.x, r.y + scrollY, r.width, r.height]; }})()")
    box = {"x": b[0] - pad, "y": b[1] - pad, "width": b[2] + 2 * pad, "height": b[3] + 2 * pad, "scale": 1}
    png = base64.b64decode(dt.call("Page.captureScreenshot", format="png", captureBeyondViewport=True, clip=box)["data"])
    if path:
        with open(path, "wb") as f:
            f.write(png)
    return png


def apng(path, frames, delay_ms):
    """Images PNG de même taille réunies en une animation, sans rien recalculer (APNG : lu par tous les navigateurs)."""
    def chunks(png):
        i = 8
        while i < len(png):
            n = struct.unpack(">I", png[i:i + 4])[0]
            yield png[i + 4:i + 8], png[i + 8:i + 8 + n]
            i += 12 + n

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    head = next(d for k, d in chunks(frames[0]) if k == b"IHDR")
    if any(next(d for k, d in chunks(f) if k == b"IHDR") != head for f in frames):
        raise ValueError("images de tailles différentes")
    out, seq = [b"\x89PNG\r\n\x1a\n", chunk(b"IHDR", head), chunk(b"acTL", struct.pack(">II", len(frames), 0))], 0
    for n, f in enumerate(frames):
        out.append(chunk(b"fcTL", struct.pack(">IIIIIHHBB", seq, *struct.unpack(">II", head[:8]), 0, 0, delay_ms, 1000, 0, 0)))
        seq += 1
        for k, d in chunks(f):
            if k == b"IDAT" and n == 0:
                out.append(chunk(b"IDAT", d))
            elif k == b"IDAT":
                out.append(chunk(b"fdAT", struct.pack(">I", seq) + d))
                seq += 1
    with open(path, "wb") as f:
        f.write(b"".join(out) + chunk(b"IEND", b""))


# ---------------------------------------------------------------- pages des plugins : une situation d'exemple, sans panne

def demo_scene(m, pid):
    import test_pages_plugins as tpp
    if pid == "midi":
        tpp.scenes_midi(m)[0]()
        m.S["learn"] = None
        m.rebuild()
    elif pid == "ir":
        m.load_library()
        m.save_conf = m.HA.publish_discovery = m.HA.publish_states = lambda *a, **k: None
        now = time.time()
        m.do_config({"action": "add_device", "lib": "denon-amp", "name": "Denon"})
        m.do_config({"action": "add_device", "lib": "marantz-cd", "name": "Marantz CD"})
        m.do_config({"action": "set_auto", "on": [{"device": "denon", "key": "power_on"}, {"wait": 3}, {"device": "denon", "key": "in_cd"}],
                     "off": [{"device": "denon", "key": "power_off"}]})
        m.TX.fd, m.TX.path, m.TX.driver = 99, "/dev/lirc0", "pwm-ir-tx"
        m.RX.update(path="/dev/lirc1", driver="gpio_ir_recv", pin=27)
        m.AUTO.update(present=True, lv=True, db=-21.0, last="automatique : son présent")
        m.SEND.update(count=2, errors=0)
        m.HISTORY[:] = [{"t": now - 60, "text": "Denon : CD", "origin": "automatique : son présent", "ok": True, "err": ""}]
    else:                                   # Analyse audio : un silence, puis des accords inventés
        np, rate = m.np, 96000
        m.EMIT["lv"] = {"in": [[-9, -21, 0], [-10, -22, 0]], "eq": {"in_gain": 0.0, "bypass": 1}, "lr_fix": 0}
        rnd, t = np.random.default_rng(3), np.arange(rate * 14) / rate
        pink = np.fft.irfft(np.fft.rfft(rnd.standard_normal((2, t.size))) / np.sqrt(np.maximum(1, np.arange(t.size // 2 + 1) / 60)) * (np.fft.rfftfreq(t.size, 1 / rate) > 25), t.size)
        beat, music = np.exp(-((t * 2) % 1) * 4), np.zeros(t.size)
        for f, g in ((55, .30), (110, .16), (165, .10), (220, .10), (277, .07), (330, .07), (440, .05), (880, .025), (1760, .012), (3520, .005)):
            music += g * np.sin(2 * np.pi * f * t + f)
        left, right = ((music + 0.6 * pink[i] / pink[i].std() * 0.08) * (0.35 + 0.65 * beat) * 0.5 * (t > 4) + 2e-5 * rnd.standard_normal(t.size) for i in (0, 1))
        a = (np.clip(np.stack([left, right * 0.95], 1), -1, 1 - 2 ** -23) * 2 ** 31).astype("<i4")
        raw, an = a.view(np.uint8).reshape(-1, 4)[:, 1:].tobytes(), m.Analyzer(rate, 24, 2)
        for i in range(0, len(raw), 9600 * 6):
            an.feed(raw[i:i + 9600 * 6])
            if i % (9600 * 60) == 0:
                an.summary(False)
        m.STATE["snap"] = m.to_json(m.snapshot(an))


def plugin_page(dt, pid, path, lang, bottom):
    """Page d'un plugin servie par un programme à part ; image jusqu'au bas de l'élément bottom."""
    d = tempfile.mkdtemp(prefix="audiopitx-page-")
    env = {**os.environ, "AUDIOPITX_PLUGIN_ID": pid, "AUDIOPITX_PLUGIN_DIR": os.path.join(tp.ROOT, "plugins", pid), "PYTHONUTF8": "1",
           "STATE_DIRECTORY": os.path.join(d, "state"), "RUNTIME_DIRECTORY": os.path.join(d, "run"), "MQTT_HOST": ""}
    p = subprocess.Popen([sys.executable, os.path.abspath(__file__), "--demo", pid], env=env, cwd=d, stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, text=True, encoding="utf-8")
    try:
        info = {}
        while "port" not in info:
            line = p.stdout.readline()
            if not line:
                raise RuntimeError(f"plugin {pid} arrêté au démarrage")
            info = json.loads(line) if line.startswith('{"port"') else {}
        url = f"http://127.0.0.1:{info['port']}/"
        dt.call("Network.setCookie", name="apx_lang", value=lang, url=url)
        dt.call("Emulation.setDeviceMetricsOverride", width=1240, height=900, deviceScaleFactor=1, mobile=False)
        dt.call("Page.navigate", url=url)
        dt.pump(2.5)
        dt.js("""setInterval(() => { const s = document.getElementById('sub'), a = s.textContent;
          const b = a.replace('127.0.0.1', '192.168.1.30').replace(/ · plugin \\?/i, ''); if (a !== b) s.textContent = b; }, 20); 0""")
        h = dt.js(f"Math.ceil(document.querySelector({json.dumps(bottom)}).getBoundingClientRect().bottom + scrollY) + 16")
        shot(dt, path, 1240, h=int(h))
    finally:
        p.kill()
        p.wait()
        shutil.rmtree(d, ignore_errors=True)


# ---------------------------------------------------------------- images composées : en-tête du README, partage du dépôt

TEXTS = {"en": ("Turntable, CD player, TV… heard on every player in the house", "Raspberry Pi network line input · 96 kHz / 24-bit", "10-band EQ", "Multiroom"),
         "fr": ("Platine vinyle, lecteur CD, TV… écoutés sur tous les lecteurs de la maison", "Entrée ligne réseau pour Raspberry Pi · 96 kHz / 24 bits", "Égaliseurs", "Multipièce"),
         "de": ("Plattenspieler, CD-Player, TV… auf jedem Player im Haus hören", "Netzwerk-Line-Eingang für Raspberry Pi · 96 kHz / 24 Bit", "Equalizer", "Multiroom")}
STYLE = """<style>*{box-sizing:border-box;margin:0}body{font-family:'Segoe UI',Helvetica,Arial,sans-serif;color:#e8ebf4;overflow:hidden;
background:radial-gradient(900px 520px at 0 0,#123a40,transparent 70%),radial-gradient(800px 520px at 100% 100%,#12283a,transparent 70%),#090d17}
.pc{position:absolute;border-radius:14px;overflow:hidden;border:1px solid #2b3347;box-shadow:0 30px 80px #000a;background:#0b101c}
.bar{height:34px;background:#161c2b;display:flex;align-items:center;gap:8px;padding:0 14px;font-size:13px;color:#8b95ab}
.bar i{width:11px;height:11px;border-radius:50%;background:#fb7185}.bar i+i{background:#fcd34d}.bar i+i+i{background:#22c55e;margin-right:14px}
.pc img,.tel img{display:block;width:100%}.tel{position:absolute;border:9px solid #1b2232;border-radius:38px;overflow:hidden;box-shadow:0 24px 70px #000d,0 0 0 1px #3a445c}
h1{font-size:76px;letter-spacing:-2px}h1 b{background:linear-gradient(90deg,#2dd4bf,#38bdf8);-webkit-background-clip:text;color:transparent}
.logo{width:76px;height:76px;border-radius:18px;background:linear-gradient(135deg,#2dd4bf,#38bdf8);display:grid;place-items:center}
.p{display:inline-block;border:1px solid #353f56;background:#1a2132;border-radius:99px;padding:7px 15px;margin:0 6px 10px 0;font-size:19px;font-weight:600}</style>"""


def composed(dt, path, body, w, h):
    f = os.path.join(tempfile.gettempdir(), f"audiopitx-image-{os.getpid()}.html")
    with open(f, "w", encoding="utf-8") as x:
        x.write("<!doctype html><meta charset=utf-8>" + STYLE + body)
    try:
        dt.call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=1, mobile=False)
        dt.call("Page.navigate", url="file:///" + f.replace("\\", "/").lstrip("/"))
        dt.pump(1.5)
        shot(dt, path, w, h=h)
    finally:
        os.unlink(f)


def data_uri(path):
    with open(path, "rb") as f:
        return "data:image/png;base64," + base64.b64encode(f.read()).decode()


def montage(dt, out, lang, phone):
    pc, (title, sub, eq, multi) = data_uri(os.path.join(out, "interface-console.png")), TEXTS[lang]
    bar = "<div class=bar><i></i><i></i><i></i>http://audiopitx.local</div>"
    composed(dt, os.path.join(out, "en-situation.png"), f"""<div class=pc style="left:40px;top:40px;width:1190px;height:820px">{bar}<img src="{pc}"></div>
      <div class=tel style="right:44px;top:120px;width:360px;height:760px"><img src="{phone}"></div>""", 1440, 920)
    if lang != "en":                        # le dépôt est présenté en anglais : une seule image de partage
        return
    composed(dt, os.path.join(out, "social-preview.png"), f"""<div style="position:absolute;left:60px;top:96px;width:590px">
      <div style="display:flex;gap:20px;align-items:center"><div class=logo><svg width="46" height="46" viewBox="0 0 24 24" fill="none" stroke="#062a2e" stroke-width="2.4"
      stroke-linecap="round" stroke-linejoin="round"><path d="M2 12h4l3-8 5 16 3-8h5"/></svg></div><h1>AudioPi<b>Tx</b></h1></div>
      <p style="font-size:32px;line-height:1.28;margin:26px 0 12px">{title}</p><p style="font-size:21px;color:#94a3b8;margin-bottom:26px">{sub}</p>
      <span class=p style="color:#22d3ee">Music Assistant</span><span class=p style="color:#f472b6">DLNA</span><span class=p style="color:#fb923c">Snapcast</span>
      <span class=p style="color:#a3e635">AirPlay</span><span class=p style="color:#2dd4bf">VBAN</span><span class=p style="color:#a78bfa">Sendspin</span>
      <span class=p>{eq}</span><span class=p>{multi}</span></div>
      <div class=pc style="left:690px;top:44px;width:900px;height:640px">{bar}<img src="{pc}"></div>""", 1280, 640)


def main():
    out, pub = tp.arg("--sortie"), Demo(tp.arg("--etats"))
    lang = tp.arg("--langue") or "fr"
    os.makedirs(out, exist_ok=True)
    home = {"fr": "Maison", "en": "Home", "de": "Zuhause"}[lang]
    pub.svc, pub.st = real_names(pub.svc, lang), real_names(pub.st, lang)
    with open(os.path.join(tp.ROOT, "release.json"), encoding="utf-8") as f:
        comp = json.load(f)["components"]
    for k in ("vban", "dlna"):
        pub.svc[k]["version"] = comp[k]
    pub.st["echo"]["text"], pub.st["echo"]["data"]["bypass"] = "En service", False
    pub.st["recorder"] = json.loads(json.dumps(pub.st["recorder"]).replace("2026-12-24_14-05-12", "rec-20261224-140512"))
    music = Music(pub.env, pub.svc["level"])
    env_level = pub.env["AUDIOPITX_LEVEL"]
    pub.env = dict(pub.env, AUDIOPITX_LEVEL=env_level + ".inutile")    # le relevé du moteur : music seul
    pub.start()
    music.start()
    now = time.time()
    up = time.localtime(now - 265800)
    data = {"started": time.strftime("%a %Y-%m-%d %H:%M:%S CET", up), "host": HOST, "wifi": json.loads(json.dumps(WIFI).replace("Maison", home)), "capture": CAPTURE, "log": LOG % {"iso": time.strftime("%Y-%m-%dT%H:%M:%S", up)}, "conf": CONF, "events": [
        {"kind": "boot", "t": now - 266400}, {"kind": "service", "unit": "audiopitx-dlna", "name": "DLNA", "n": 1, "why": "watchdog", "t": now - 401000},
        {"kind": "cut", "last": now - 905000, "t": now - 902000}]}
    profile = tempfile.mkdtemp(prefix="audiopitx-captures-")
    proc, ws = tp.launch_browser(profile)
    try:
        dt = tp.DevTools(ws)
        dt.call("Page.enable")
        dt.call("Emulation.setScrollbarsHidden", hidden=True)
        dt.call("Page.addScriptToEvaluateOnNewDocument", source=WRAP % json.dumps(data))
        dt.call("Network.setCookie", name="apx_lang", value=lang, url=tp.arg("--url"))
        dt.call("Emulation.setDeviceMetricsOverride", width=1156, height=900, deviceScaleFactor=1, mobile=False)
        dt.call("Page.navigate", url=tp.arg("--url"))
        dt.pump(4)
        dt.js("document.querySelectorAll('dialog[open]').forEach(d => d.close())")

        def tab(t):
            dt.js(f"document.querySelector('.tabs button[data-t=\"{t}\"]').click()")
            dt.pump(2.5)

        def fold(sel, wanted):              # cartes : dépliées si leur identifiant est voulu
            dt.js(f"""document.querySelectorAll({json.dumps(sel)}).forEach(c => {{
              if (c.classList.contains("folded") === {json.dumps(wanted)}.includes(c.id))
                (c.querySelector("h2.ctog .cfold") || c.querySelector(".zhead")).click(); }})""")
            dt.pump(2.5)
        tab("console")
        cards = dt.js("CON_IDS.filter(i => CON_FOLD.includes(i))")
        fold(",".join("#" + c for c in cards), tp.arg("--console").split(",") if tp.arg("--console") else cards[:2])
        print("cartes de la console :", ", ".join(cards))
        dt.pump(3)
        shot(dt, os.path.join(out, "interface-console.png"), 1300)
        frames = []
        for _ in range(24):
            frames.append(clip(dt, None, "#lvCard"))
            dt.pump(0.03)
        apng(os.path.join(out, "vumetres.png"), frames, 90)
        dt.js("document.querySelectorAll('#sirEdit, #chipEdit').forEach(b => b.click())")
        fold(",".join("#" + c for c in cards), ["sirCard"])
        clip(dt, os.path.join(out, "plugin-sirene.png"), "#sirCard", 12)
        fold(",".join("#" + c for c in cards), ["mixCard"])
        clip(dt, os.path.join(out, "plugin-mixage.png"), "#mixCard", 12)
        dt.js("document.querySelectorAll('#sirEdit, #chipEdit').forEach(b => b.click())")
        fold(",".join("#" + c for c in cards), ["eqCard"])
        dt.call("Emulation.setDeviceMetricsOverride", width=390, height=823, deviceScaleFactor=2, mobile=True)
        dt.js("window.scrollTo(0, 0)")
        dt.pump(1.5)
        phone = "data:image/png;base64," + dt.call("Page.captureScreenshot", format="png")["data"]
        dt.call("Emulation.setDeviceMetricsOverride", width=1156, height=900, deviceScaleFactor=1, mobile=False)
        tab("status")
        shot(dt, os.path.join(out, "interface-statut.png"), 1156)
        tab("config")
        fold("#t-config .zone", ["zSrc", "zVban", "zSs", "zDl", "zSc"])
        shot(dt, os.path.join(out, "interface-flux.png"), 1156)
        shot(dt, os.path.join(out, "apercu-flux.png"), 1156, h=1905)
        tab("plugins")
        fold("#plList > .zone", ["pl-echo"])
        end = dt.js("Math.ceil(document.getElementById('pl-echo').getBoundingClientRect().bottom + scrollY) + 8")   # jusqu'à la carte dépliée
        shot(dt, os.path.join(out, "interface-plugins.png"), 1156, max_h=int(end))
        tab("system")
        fold("#t-system .zone", ["zWifi", "zPw", "zUpd", "zBackup"])
        shot(dt, os.path.join(out, "interface-systeme.png"), 1156)
        plugin_page(dt, "midi", os.path.join(out, "plugin-midi.png"), lang, ".card:has(#surface)")
        plugin_page(dt, "ir", os.path.join(out, "plugin-ir.png"), lang, ".card:has(#hist)")
        if importlib.util.find_spec("numpy"):
            plugin_page(dt, "analyzer", os.path.join(out, "plugin-analyse.png"), lang, ".card:has(#cSpec)")
        else:
            print("Analyse audio : sautée (module numpy absent)")
        montage(dt, out, lang, phone)
    finally:
        proc.terminate()
        proc.wait(10)
        shutil.rmtree(profile, ignore_errors=True)


if __name__ == "__main__":
    if "--demo" in sys.argv:                # programme à part : sert la page d'un plugin
        import test_pages_plugins as tpp
        name = sys.argv[sys.argv.index("--demo") + 1]
        tpp.SCENES[name] = lambda m: [lambda: demo_scene(m, name)]
        tpp.child(name)
        os._exit(0)
    main()
