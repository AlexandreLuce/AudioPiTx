"""Rapport anonyme de configuration (chantier 15, première étape : sans serveur).

La page le montre en entier ; l'utilisateur le copie ou ouvre une issue GitHub pré-remplie depuis son navigateur.
Le Pi n'envoie rien. Seuls les champs listés ici y entrent (liste blanche) : jamais de nom d'hôte, d'adresse, de nom
de réseau Wi-Fi, de nom de flux ou de lecteur, de mot de passe ni de réglage d'un plugin."""
import re
import time
import urllib.parse

FORMAT = 1
REPO = "AlexandreLuce/AudioPiTx"
ISSUE_TEMPLATE = "retour-essai.yml"
NAMES = {"vban": "flux VBAN", "sendspin": "Sendspin", "dlna": "DLNA", "snapcast": "Snapcast", "airplay": "AirPlay", "sdk": "SDK des plugins"}
# vcgencmd get_throttled : bits « en ce moment » (0-3) et « vu depuis le démarrage » (16-19)
THROTTLED = {0: "sous-tension", 1: "fréquence plafonnée", 2: "processeur bridé", 3: "limite de température"}


def _on(conf, key):
    return str((conf or {}).get(key, "0")) == "1"


def _cards(txt):
    """Cartes son ALSA : nom court et pilote, sans le chemin USB ni le numéro de série."""
    out = []
    for m in re.finditer(r"^\s*\d+ \[(\S+)\s*\]: (.+?) - (.+)$", txt or "", re.M):
        out.append({"id": m.group(1), "driver": m.group(2).strip(), "name": m.group(3).strip()})
    return out


def _cap_format(capture):
    for c in capture or []:
        hp = c.get("hw_params") or ""
        fm, rt = re.search(r"^format: (\S+)", hp, re.M), re.search(r"^rate: (\d+)", hp, re.M)
        return {"card": c.get("card"), "format": fm.group(1) if fm else None, "rate": int(rt.group(1)) if rt else None}
    return {}


def build(st, plugin_list, installed):
    """st : /api/status (sans journal) ; plugin_list : plugins.listing_for_plugins() ; installed : release.json local."""
    host, em, conf = st.get("host") or {}, st.get("emitter") or {}, st.get("conf") or {}
    comps = (installed or {}).get("components") or {}
    thr = host.get("throttled")
    cap = _cap_format(st.get("capture"))
    ss, dl, sc = (st.get("sendspin") or {}), (st.get("dlna") or {}), (st.get("snapcast") or {})
    mem = host.get("mem_total_mb") or 0
    return {
        "format": FORMAT,
        "date": time.strftime("%Y-%m-%d"),
        "audiopitx": {"release": st.get("release"), "page": st.get("version"), "engine": em.get("version"),
                      "components": {k: v for k, v in comps.items() if not k.startswith("plugin:")}},
        "pi": {"model": host.get("model"), "mem_gb": _mem_size(mem),
               "arch": host.get("machine"), "os": host.get("os"), "kernel": host.get("kernel")},
        "capture": {"card": cap.get("card"), "rate": cap.get("rate") or em.get("rate"), "format": cap.get("format"),
                    "quartz": {1: True, 2: False}.get(em.get("adc")),
                    "lr_fix_seen": bool(em.get("lr_switches"))},
        "cards": _cards(st.get("cards")),
        "flows": {"airplay": {"on": _on((st.get("airplay") or {}).get("conf"), "AIRPLAY_ENABLED")},
                  "vban": {"on": _on(conf, "VBAN_ENABLED"), "format": conf.get("VBAN_FORMAT")},
                  "sendspin": {"on": _on(ss.get("conf"), "SENDSPIN_ENABLED")},
                  "dlna": {"on": _on(dl.get("conf"), "DLNA_ENABLED"),
                           "profile": (dl.get("conf") or {}).get("DLNA_PROFILE")},
                  "snapcast": {"on": _on(sc.get("conf"), "SNAPCAST_ENABLED"),
                               "mode": (sc.get("conf") or {}).get("SNAPCAST_MODE"),
                               "codec": (sc.get("conf") or {}).get("SNAPCAST_CODEC")}},
        "plugins": [{"id": p["id"], "version": p.get("version"), "active": bool(p.get("active"))}
                    for p in (plugin_list or {}).get("plugins", [])],
        "network": (st.get("network") or {}).get("link"),
        "health": {"uptime_d": round((host.get("uptime_s") or 0) / 86400, 1),
                   "xruns": em.get("xrun"),
                   "engine_restarts": _int((st.get("service") or {}).get("NRestarts")),
                   "throttled_now": [t for b, t in THROTTLED.items() if thr is not None and thr >> b & 1],
                   "throttled_seen": [t for b, t in THROTTLED.items() if thr is not None and thr >> (b + 16) & 1],
                   "temp_c": round(host["temp_c"]) if host.get("temp_c") is not None else None},
    }


def _mem_size(mb):
    """Mémoire vue par Linux (une part est gardée par le système) → taille du Pi : 0,5, 1, 2, 4, 8 ou 16 Go."""
    if not mb:
        return None
    return next((s for s in (0.5, 1, 2, 4, 8, 16) if mb / 1024 <= s), round(mb / 1024))


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _gb(v):
    return None if not v else (f"{_num(v)} Go" if v < 1 else f"{v} Go")


def _yes(b):
    return "en marche" if b else "arrêté"


def _num(v, d=1):
    return f"{v:.{d}f}".replace(".", ",")


def text(r):
    """Rapport lisible, tel qu'il sera copié ou collé dans l'issue."""
    a, pi, cap, fl, h = r["audiopitx"], r["pi"], r["capture"], r["flows"], r["health"]
    comps = ", ".join(f"{NAMES.get(k, k)} {v}" for k, v in sorted(a["components"].items()) if k not in ("page", "engine"))
    quartz = {True: "carte à quartz", False: "carte sans quartz (horloge du Pi)"}.get(cap["quartz"], "horloge inconnue")
    rate = f"{_num(cap['rate'] / 1000, 1).replace(',0', '')} kHz" if cap.get("rate") else "?"
    flows = [f"VBAN {_yes(fl['vban']['on'])}" + (f" ({fl['vban']['format']})" if fl["vban"].get("format") else ""),
             f"Sendspin {_yes(fl['sendspin']['on'])}",
             f"DLNA {_yes(fl['dlna']['on'])}" + (f" ({fl['dlna']['profile']})" if fl["dlna"]["on"] and fl["dlna"].get("profile") else ""),
             f"Snapcast {_yes(fl['snapcast']['on'])}" + (f" ({fl['snapcast']['mode']}, {fl['snapcast']['codec']})"
                                                          if fl["snapcast"]["on"] else ""),
             f"AirPlay {_yes(fl['airplay']['on'])}"]
    plugins = ", ".join(f"{p['id']} {p['version']}{'' if p['active'] else ' (arrêté)'}" for p in r["plugins"]) or "aucun"
    cards = ", ".join(c["name"] if c["name"] == c["driver"] else f"{c['name']} ({c['driver']})" for c in r["cards"]) or "?"
    lines = [
        f"Rapport anonyme AudioPiTx (format {r['format']}, {r['date']})",
        f"AudioPiTx : {a['release']} · page {a['page']} · moteur {a['engine']}",
        f"Autres composants : {comps}" if comps else None,
        "Pi : " + " · ".join(x for x in (pi["model"], _gb(pi["mem_gb"]), pi["arch"], pi["os"],
                                          pi["kernel"] and "noyau " + pi["kernel"]) if x),
        f"Capture : {cap.get('card') or '?'} · {quartz} · {rate} · {cap.get('format') or '?'}"
        + (" · trame I2S décalée corrigée" if cap.get("lr_fix_seen") else ""),
        f"Cartes son : {cards}",
        "Flux : " + " · ".join(flows),
        f"Plugins : {plugins}",
        f"Réseau : {({'wifi': 'Wi-Fi', 'ethernet': 'Ethernet'}).get(r['network'], r['network'] or '?')}",
        "Santé : " + " · ".join([
            f"allumé depuis {_num(h['uptime_d'])} j",
            f"{h['xruns'] if h['xruns'] is not None else '?'} débordement(s) de la capture",
            f"moteur redémarré {h['engine_restarts'] if h['engine_restarts'] is not None else '?'} fois",
            "alimentation : " + ("; ".join(x for x in (
                ", ".join(h["throttled_now"]) + " en ce moment" if h["throttled_now"] else "",
                ", ".join(h["throttled_seen"]) + " vu(s) depuis le démarrage" if h["throttled_seen"] else "") if x)
                                 or "rien à signaler"),
            f"{h['temp_c']} °C" if h["temp_c"] is not None else "température ?"]),
    ]
    return "\n".join(l for l in lines if l)


def issue_url(r, txt):
    """Issue « Retour d'essai » pré-remplie : version, Pi, carte, et le rapport entier."""
    a, pi, cap = r["audiopitx"], r["pi"], r["capture"]
    quartz = {True: "à quartz", False: "sans quartz"}.get(cap["quartz"], "")
    rate = f"{cap['rate'] // 1000} kHz" if cap.get("rate") else ""
    q = {
        "template": ISSUE_TEMPLATE,
        "title": f"[Essai] {pi.get('model') or 'Pi'} · carte …",
        "version": f"AudioPiTx {a['release']} · page {a['page']}",
        "pi": ", ".join(x for x in (pi.get("model"), _gb(pi.get("mem_gb")), pi.get("os"), pi.get("arch")) if x),
        "adc": " ".join(x for x in (f"{cap.get('card') or ''}", quartz, rate) if x) + " (précisez le modèle)",
        "rapport": txt,
    }
    return f"https://github.com/{REPO}/issues/new?" + urllib.parse.urlencode(q, quote_via=urllib.parse.quote)
