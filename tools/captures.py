#!/usr/bin/env python3
"""Images de la page web pour le README et le wiki (docs/img/interface-*.png), sans Raspberry Pi.

La vraie page, dans un navigateur sans écran, avec des valeurs d'exemple : niveaux d'une musique inventée, réglages, noms et
adresses imaginaires (aucune donnée d'un vrai réseau). Ce sont des illustrations, pas des mesures.

Usage : python3 tools/captures.py --url ADRESSE --etats DOSSIER --sortie DOSSIER
  (page lancée sur la fausse arborescence de tools/test_api.py, états écrits dans DOSSIER : voir tools/test_page.py)"""
import base64, json, math, os, random, shutil, sys, tempfile, threading, time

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


def real_names(s):
    """Adresses d'exemple des états d'essai (192.0.2.x) : écrites comme celles d'un réseau de maison."""
    return json.loads(json.dumps(s).replace("192.0.2.", "192.168.1."))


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


def main():
    out, pub = tp.arg("--sortie"), Demo(tp.arg("--etats"))
    pub.svc, pub.st = real_names(pub.svc), real_names(pub.st)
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
    data = {"started": time.strftime("%a %Y-%m-%d %H:%M:%S CET", up), "host": HOST, "wifi": WIFI, "capture": CAPTURE, "log": LOG % {"iso": time.strftime("%Y-%m-%dT%H:%M:%S", up)}, "conf": CONF, "events": [
        {"kind": "boot", "t": now - 266400}, {"kind": "service", "unit": "audiopitx-dlna", "name": "DLNA", "n": 1, "why": "watchdog", "t": now - 401000},
        {"kind": "cut", "last": now - 905000, "t": now - 902000}]}
    profile = tempfile.mkdtemp(prefix="audiopitx-captures-")
    proc, ws = tp.launch_browser(profile)
    try:
        dt = tp.DevTools(ws)
        dt.call("Page.enable")
        dt.call("Emulation.setScrollbarsHidden", hidden=True)
        dt.call("Page.addScriptToEvaluateOnNewDocument", source=WRAP % json.dumps(data))
        dt.call("Network.setCookie", name="apx_lang", value="fr", url=tp.arg("--url"))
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
    finally:
        proc.terminate()
        proc.wait(10)
        shutil.rmtree(profile, ignore_errors=True)


if __name__ == "__main__":
    main()
