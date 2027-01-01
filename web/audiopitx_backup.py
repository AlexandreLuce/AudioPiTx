"""Sauvegarde et restauration de la configuration d'AudioPiTx (onglet Système de la page web).

Le fichier exporté (JSON) contient les réglages de la source audio et du flux VBAN, de l'égaliseur, de Sendspin, du DLNA,
de Snapcast, d'AirPlay, du Wi-Fi (point d'accès de secours, pays, réseaux connus) et des plugins installés. Sans l'option « mots de passe »,
les mots de passe (réglages de type mot de passe des plugins, Wi-Fi) n'y figurent pas : à la restauration, les
valeurs déjà présentes sur le Pi sont alors gardées.

Ce qui est propre à un Pi n'est pas exporté : nom d'hôte, identité Sendspin (appairages Music Assistant),
identifiant DLNA, préférences par lecteur DLNA, volume et mot de passe des appareils AirPlay, lecteurs Snapcast (volume, retard : gardés par snapserver).

À la restauration, chaque valeur est vérifiée avec les mêmes règles que la page ; une valeur refusée est
signalée et ignorée, le reste est appliqué. Les plugins absents sont installés depuis le catalogue fourni
(en arrière-plan) ; ceux venus d'une autre source sont à réinstaller à la main.
"""
import os, re, threading, time

FORMAT = 1
_LOCK = threading.Lock()
JOB = {}                                    # restauration des plugins en cours


def _job(**kw):
    with _LOCK:
        JOB.update(kw, t=time.time())


def export(web, with_secrets=False):
    """web : module de la page (réglages et fonctions de lecture)."""
    plugins, wifi = web.plugins, web.wifi
    host = web.host_info()
    conf = web.read_conf()
    data = {
        "audiopitx": "configuration", "format": FORMAT, "version": web.VERSION,
        "exported": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "from": {"hostname": host.get("hostname"), "model": host.get("model")},
        "secrets": bool(with_secrets),
        "emitter": {k: conf[k] for k in list(web.FIELDS) + ["VBAN_ENABLED"] if k in conf},
        "eq": web.read_eq(),
        "sendspin": {k: v for k, v in web.read_kv(web.SS_CONF).items() if k in web.SS_FIELDS},
        "dlna": {k: v for k, v in web.read_kv(web.DL_CONF).items() if k in web.DL_FIELDS},
        "snapcast": {k: v for k, v in web.read_kv(web.SC_CONF).items() if k in web.SC_FIELDS},
        "airplay": {k: v for k, v in web.read_kv(web.AP_CONF).items() if k in web.AP_FIELDS},
        "plugins": [],
    }
    lst = plugins.listing(secret=True)
    catalog_ids = {c["id"] for c in lst["catalog"]}
    for p in lst["plugins"]:
        if p.get("error"):
            continue
        conf = p.get("conf") or {}
        secret = {s["key"] for s in p.get("settings", []) if s["type"] == "password"      # et adresses à jeton (webhook)
                  or plugins.masked(s, conf.get(s["key"], "")) != conf.get(s["key"], "")}
        data["plugins"].append({
            "id": p["id"], "name": p.get("name"), "version": p.get("version"),
            "source": "catalog" if p["id"] in catalog_ids else "external",
            "enabled": p.get("service", {}).get("UnitFileState") == "enabled",
            "settings": {k: v for k, v in conf.items() if with_secrets or k not in secret},
        })
    if wifi.wifi_device():
        c = wifi.read_conf()
        w = {"ap": {"enabled": c["WIFI_AP_ENABLED"] == "1", "ssid": c["WIFI_AP_SSID"],
                    "delay": int(c["WIFI_AP_DELAY"])},
             "country": wifi.country()}
        if with_secrets:
            w["ap"]["password"] = c["WIFI_AP_PASSWORD"]
            w["networks"] = wifi.network_secrets()
        else:
            w["networks"] = [{"ssid": n["ssid"], "hidden": n["hidden"]} for n in wifi.known_networks()]
        data["wifi"] = w
    return data


def _valid(rx, v):
    return isinstance(v, (str, int, float)) and not isinstance(v, bool) and re.match(rx, str(v).strip()) \
        and len(str(v).encode()) <= 100


def _list(v):
    """v si c'est une liste, sinon une liste vide : fichier modifié à la main ou abîmé."""
    return v if isinstance(v, list) else []


def restore(web, d):
    """Applique un fichier exporté. Retourne la liste des messages [(niveau, texte)]."""
    if not isinstance(d, dict) or d.get("audiopitx") != "configuration":
        raise ValueError("ce fichier n'est pas une sauvegarde de configuration AudioPiTx")
    if d.get("format") != FORMAT:
        raise ValueError(f"format de sauvegarde {d.get('format')!r} inconnu (attendu : {FORMAT})")
    plugins, wifi = web.plugins, web.wifi
    rep = []

    # Source audio (moteur) et flux VBAN
    em, new, bad = d.get("emitter") or {}, {}, []
    if isinstance(em, dict):
        for k, rx in list(web.FIELDS.items()) + [("VBAN_ENABLED", r"^(0|1)$")]:
            if k in em:
                (new.__setitem__(k, str(em[k]).strip()) if _valid(rx, em[k]) else bad.append(k))
        if "VBAN_PORT" in new and not 1 <= int(new["VBAN_PORT"]) <= 65535:
            bad.append(new.pop("VBAN_PORT") and "VBAN_PORT")
        if new.get("ADC_MCLK") == "1" and not web.mclk_supported():     # PCM1802 sans quartz : pas sur Pi 5
            bad.append(new.pop("ADC_MCLK") and "ADC_MCLK")
    if new:
        web.write_conf(new)
        on = web.vban_apply(restart=True)            # flux VBAN en marche ou arrêté, nouveaux réglages lus
        rep.append(("ok", f"Source audio et flux VBAN : {len(new)} réglage(s) appliqué(s), moteur audio redémarré, "
                          f"flux VBAN {'en marche' if on else 'arrêté'}"))
    if bad:
        rep.append(("warn", "Source audio et flux VBAN : valeurs refusées, ignorées : " + ", ".join(bad)))

    # Égaliseur
    eq = d.get("eq")
    if isinstance(eq, dict) and eq:
        with web.EQ_LOCK:                    # un réglage venu de la page au même moment n'est pas perdu
            cur = web.read_eq()
            cur.update({k: v for k, v in eq.items() if k in web.EQ and k not in web.EQ_SERVER})
            web.EQSTORE.set(web.eq_clean(cur))
        web.EQSTORE.flush()
        rep.append(("ok", "Égaliseur appliqué"))

    # Sendspin, DLNA, AirPlay et Snapcast : réglages, puis service en marche ou arrêté
    for name, key, fields, conf, svc, script in (
            ("Sendspin", "sendspin", web.SS_FIELDS, web.SS_CONF, web.SS_SERVICE, web.SS_PYTHON),
            ("DLNA", "dlna", web.DL_FIELDS, web.DL_CONF, web.DL_SERVICE, web.DL_SCRIPT),
            ("AirPlay", "airplay", web.AP_FIELDS, web.AP_CONF, web.AP_SERVICE, web.AP_SCRIPT),
            ("Snapcast", "snapcast", web.SC_FIELDS, web.SC_CONF, web.SC_SERVICE, web.SC_SCRIPT)):
        sec = d.get(key)
        if not isinstance(sec, dict) or not sec:
            continue
        new, bad = {}, []
        for k, rx in fields.items():
            if k in sec:
                (new.__setitem__(k, str(sec[k]).strip()) if _valid(rx, sec[k]) else bad.append(k))
        if "SENDSPIN_SIGNAL_DB" in new and not -90 <= int(new["SENDSPIN_SIGNAL_DB"]) <= -10:
            bad.append(new.pop("SENDSPIN_SIGNAL_DB") and "SENDSPIN_SIGNAL_DB")
        if key == "snapcast":
            _, refused = web.sc_fields({**web.read_kv(conf), **new})      # bornes (retard, port) vérifiées
            bad += [k for k in refused if k in new]
            new = {k: v for k, v in new.items() if k not in refused}
        en = key.upper() + "_ENABLED"
        if new.get(en) == "1" and not os.path.exists(script):
            new[en] = "0"
            rep.append(("warn", f"{name} : non installé sur ce Pi (relancer install.sh), laissé arrêté"))
        if key == "snapcast" and new.get(en) == "1":
            cur = {**web.read_kv(conf), **new}
            if cur.get("SNAPCAST_MODE") != "remote" and not os.path.exists(web.SC_SERVER):
                new[en] = "0"
                rep.append(("warn", "Snapcast : snapserver non installé sur ce Pi (relancer install.sh), laissé arrêté"))
            elif cur.get("SNAPCAST_MODE") == "remote" and not cur.get("SNAPCAST_HOST"):
                new[en] = "0"
                rep.append(("warn", "Snapcast : adresse du serveur absente, laissé arrêté"))
        if new:
            web.write_conf(new, conf)
            on = web.read_kv(conf).get(en) == "1"
            if on:
                web.run("systemctl", "enable", svc)
                web.run("systemctl", "restart", svc)
            else:
                web.run("systemctl", "disable", "--now", svc)
            rep.append(("ok", f"{name} : réglages appliqués, {'en marche' if on else 'arrêté'}"))
        if bad:
            rep.append(("warn", f"{name} : valeurs refusées, ignorées : " + ", ".join(bad)))
    web.run("systemctl", "restart", web.SERVICE)

    # Wi-Fi
    w = d.get("wifi")
    if isinstance(w, dict):
        if not wifi.wifi_device():
            rep.append(("info", "Wi-Fi : ce Pi n'a pas de Wi-Fi, réglages Wi-Fi ignorés"))
        else:
            ap = w.get("ap") if isinstance(w.get("ap"), dict) else {}
            ap = dict(ap)
            if re.match(r"^AudioPiTx-[0-9A-F]{4}$", str(ap.get("ssid", ""))):
                ap.pop("ssid")                              # nom propre à l'autre Pi : ce Pi garde le sien
            try:
                wifi.save_ap(ap)
                rep.append(("ok", "Point d'accès de secours : réglages appliqués"))
            except ValueError as e:
                rep.append(("warn", f"Point d'accès de secours : {e}"))
            if w.get("country") and w["country"] != wifi.country():
                try:
                    wifi.set_country(w["country"])
                    rep.append(("ok", f"Pays Wi-Fi : {w['country']}"))
                except (ValueError, RuntimeError) as e:
                    rep.append(("warn", f"Pays Wi-Fi : {e}"))
            known = {n["ssid"] for n in wifi.known_networks()}
            added, skipped = [], []
            for n in _list(w.get("networks")):
                if not isinstance(n, dict) or not isinstance(n.get("ssid"), str) or not n["ssid"]:
                    continue
                if n.get("psk"):
                    try:
                        wifi.save_network(n["ssid"], n["psk"], bool(n.get("hidden")))
                        added.append(n["ssid"])
                    except (ValueError, RuntimeError) as e:
                        rep.append(("warn", f"Réseau « {n['ssid']} » : {e}"))
                elif n["ssid"] not in known:
                    skipped.append(n["ssid"])
            if added:
                rep.append(("ok", "Réseaux Wi-Fi enregistrés : " + ", ".join(added)))
            if skipped:
                rep.append(("info", "Réseaux sans mot de passe dans la sauvegarde, à ajouter à la main : "
                            + ", ".join(skipped)))

    # Plugins
    items = [dict(p, id=plugins.RENAMED.get(p["id"], p["id"])) for p in _list(d.get("plugins"))
             if isinstance(p, dict) and isinstance(p.get("id"), str) and plugins.ID_RX.match(p["id"]) and p["id"] not in plugins.RETIRED]
    if items:
        installed = set(plugins.installed_ids())
        catalog_ids = {c["id"] for c in plugins.catalog()}
        todo = [p for p in items if p["id"] in installed or p["id"] in catalog_ids]
        missing = [str(p.get("name") or p["id"]) for p in items if p not in todo]
        if missing:
            rep.append(("warn", "Plugins à réinstaller à la main (ni installés, ni fournis) : " + ", ".join(missing)))
        if todo:
            with _LOCK:
                if JOB.get("state") == "running":
                    rep.append(("warn", "Plugins : une restauration est déjà en cours"))
                    return rep
                JOB.clear()
                JOB.update(state="running", msg="Plugins : restauration…", t=time.time(), log=[])
            threading.Thread(target=_plugins, args=(plugins, todo), daemon=True).start()
            rep.append(("info", f"Plugins : {len(todo)} en cours de restauration (installation éventuelle "
                                "depuis le catalogue, réglages, marche / arrêt), voir l'onglet Plugins"))
    return rep


def _wait_install(plugins, timeout=1800):
    t0 = time.time()
    while time.time() - t0 < timeout:
        with plugins.LOCK:
            st = plugins.JOB.get("state")
            msg = plugins.JOB.get("msg", "")
        if st != "running":
            return st, msg
        time.sleep(1)
    return "error", "installation trop longue"


def _plugins(plugins, items):
    notes = []
    for p in items:
        pid, name = p["id"], str(p.get("name") or p["id"])
        try:
            if pid not in plugins.installed_ids():
                _job(msg=f"Plugins : installation de {name}…")
                _wait_install(plugins)                      # une installation à la fois
                plugins.start_install("catalog", pid)
                st, msg = _wait_install(plugins)
                if st != "ok":
                    notes.append(f"{name} : {msg}")
                    continue
            values = p.get("settings") if isinstance(p.get("settings"), dict) else {}
            if values:
                plugins.save_settings(pid, values)
            plugins.set_enabled(pid, bool(p.get("enabled")))
            notes.append(f"{name} : restauré, {'en marche' if p.get('enabled') else 'arrêté'}")
        except Exception as e:                              # un plugin en échec n'arrête pas la suite
            notes.append(f"{name} : {e}")
    _job(state="ok", msg="Plugins : " + " ; ".join(notes), log=notes)
