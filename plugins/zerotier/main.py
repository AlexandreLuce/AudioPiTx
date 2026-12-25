"""Accès à distance ZeroTier : rejoint le réseau privé choisi et montre son état dans la carte du plugin.

Le démon zerotier-one (root) est installé, démarré et arrêté par la page web (« hardware » zerotier de plugin.json,
audiopitx_zerotier.py). Ce plugin, sans droits, le pilote par son API locale (http://127.0.0.1:9993), avec le jeton
que la page lui passe (AUDIOPITX_ZT_TOKEN, AUDIOPITX_ZT_PORT) :
- rejoint le réseau NETWORK_ID, route par défaut et adresses publiques refusées (seul le réseau privé passe par
  ZeroTier : les flux audio restent sur le réseau local) ;
- quitte les réseaux qu'il a lui-même rejoints quand l'identifiant change (jamais un réseau rejoint à la main) ;
- publie l'état : nœud à autoriser, adresse obtenue, liaison directe ou relayée, pairs joignables.
"""
import http.client, json, os, re, time, urllib.error, urllib.request

import audiopitx_plugin as ap

NETWORK = (ap.setting("NETWORK_ID", "") or "").strip().lower()
CHECK_S = max(2.0, ap.setting("CHECK_S", 5.0, float))
TOKEN = os.environ.get("AUDIOPITX_ZT_TOKEN", "")
PORT = ap.setting("AUDIOPITX_ZT_PORT", 9993, int)
NWID_RX = re.compile(r"^[0-9a-f]{16}$")
STATE = os.path.join(ap.STATE_DIR, "state.json")
# Réglages imposés au réseau rejoint : adresses attribuées par le contrôleur, ni route par défaut ni adresses
# publiques poussées par lui (le trafic du Pi, flux audio compris, ne part pas dans le tunnel)
JOIN = {"allowManaged": True, "allowGlobal": False, "allowDefault": False}
MSG = {
    "REQUESTING_CONFIGURATION": ("Connexion au réseau…", None),
    "ACCESS_DENIED": ("À autoriser : cochez ce nœud dans la liste des membres du réseau (my.zerotier.com, "
                      "« Auth? »)", False),
    "NOT_FOUND": ("Réseau introuvable : vérifiez l'identifiant", False),
    "PORT_ERROR": ("Interface réseau virtuelle impossible à créer (module tun ?)", False),
    "CLIENT_TOO_OLD": ("ZeroTier trop ancien pour ce réseau : mettre à jour le Pi (apt upgrade)", False),
    "AUTHENTICATION_REQUIRED": ("Le réseau demande une connexion par navigateur (SSO), impossible sur le Pi", False),
}


class ZtError(Exception):
    pass


def zt(method, path, body=None):
    """Appel de l'API locale du démon ZeroTier (JSON)."""
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", data, method=method,
                                 headers={"X-ZT1-Auth": TOKEN, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        raise ZtError("jeton refusé : redémarrer le plugin" if e.code == 401 else f"HTTP {e.code}") from None
    except (OSError, ValueError, http.client.HTTPException) as e:
        raise ZtError(str(getattr(e, "reason", e))) from None


def load_state():
    try:
        with open(STATE, encoding="utf-8") as f:
            st = json.load(f)
        if isinstance(st, dict):
            joined = st.get("joined") if isinstance(st.get("joined"), list) else []
            return {"joined": [n for n in joined if isinstance(n, str) and NWID_RX.match(n)],
                    "left": st.get("left") if isinstance(st.get("left"), str) else None}
    except (OSError, ValueError):
        pass
    return {"joined": [], "left": None}


def save_state(st):
    tmp = STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f)
    os.replace(tmp, STATE)


def has_path(p):
    return any(x.get("active") and not x.get("expired") for x in p.get("paths") or [])


def peers_text(peers):
    """« 2 en direct, 1 par relais » : appareils du réseau (rôle LEAF) que le Pi voit, et comment."""
    direct = relayed = 0
    for p in peers:
        if p.get("role") != "LEAF":
            continue
        if has_path(p):
            direct += 1
        else:
            relayed += 1
    if not direct and not relayed:
        return "aucun"
    return ", ".join(filter(None, [direct and f"{direct} en direct", relayed and f"{relayed} par relais"]))


def main():
    st = load_state()
    if NETWORK and st["left"] and st["left"] != NETWORK:    # autre réseau choisi : « quitter » ne vaut plus
        st["left"] = None
        save_state(st)
    if not TOKEN:
        ap.log("Jeton de ZeroTier absent : la page web le donne quand elle a démarré zerotier-one")
    if NETWORK and not NWID_RX.match(NETWORK):
        ap.log(f"Identifiant de réseau invalide : {NETWORK!r} (16 caractères 0-9, a-f)")
    last_txt = None
    next_check = 0.0
    while not ap.stopping.is_set():
        act = ap.command()
        if act == "leave" and NETWORK:
            st["left"] = NETWORK
            save_state(st)
        elif act == "join":
            st["left"] = None
            save_state(st)
        if not act and time.monotonic() < next_check:
            time.sleep(0.25)
            continue
        next_check = time.monotonic() + CHECK_S
        items, data = {}, {}
        if not TOKEN:
            text, ok = "En attente du service ZeroTier (démarré par la page web)", None
        elif NETWORK and not NWID_RX.match(NETWORK):
            text, ok = "Identifiant de réseau invalide : 16 caractères, chiffres et lettres a à f", False
        else:
            try:
                text, ok, items, data = check(st, act)
            except ZtError as e:
                text, ok = f"Service ZeroTier injoignable ({e})", False
        if text != last_txt:
            ap.log(text)
            last_txt = text
        ap.status(text, ok, data=data or None, **items)


_pending = {}                               # réseau -> début de l'état « connexion en cours »
_offline = {}                               # début de l'état hors ligne (démon qui vient de démarrer, ou coupure)


def check(st, act):
    """Met les réseaux dans l'état voulu, puis renvoie (texte, ok, lignes de la carte, données)."""
    info = zt("GET", "/status") or {}
    node = info.get("address", "?")
    nets = {n.get("id"): n for n in zt("GET", "/network") or [] if isinstance(n, dict)}
    # Réseaux rejoints par le plugin et plus voulus (identifiant changé, ou « Quitter ») : quittés
    want = NETWORK if NETWORK and st["left"] != NETWORK else None
    for nwid in list(st["joined"]):
        if nwid != want and nwid in nets:
            zt("DELETE", f"/network/{nwid}")
            ap.log(f"Réseau {nwid} quitté")
            nets.pop(nwid)
        if nwid != want:
            st["joined"].remove(nwid)
            save_state(st)
    if want and (want not in nets or act == "join"
                 or any(nets[want].get(k, v) != v for k, v in JOIN.items())):
        nets[want] = zt("POST", f"/network/{want}", JOIN) or {"id": want, "status": "REQUESTING_CONFIGURATION"}
        if want not in st["joined"]:
            ap.log(f"Réseau {want} rejoint")
            st["joined"].append(want)
            save_state(st)
    try:
        peers = [p for p in zt("GET", "/peer") or [] if isinstance(p, dict)]
    except ZtError:
        peers = None
    items = {"Nœud": node, "Version": info.get("version", "?")}
    # tcpFallbackActive reste parfois vrai alors que les serveurs racine répondent en UDP (vu en 1.16.2) : relais
    # TCP annoncé seulement si aucun d'eux n'a de liaison UDP active
    if info.get("tcpFallbackActive") and peers is not None \
            and not any(has_path(p) for p in peers if p.get("role") in ("PLANET", "MOON")):
        items["Liaison"] = "par relais TCP (UDP bloqué : plus lent)"
    others = sorted(n for n in nets if n != want)
    if others:
        items["Autres réseaux"] = ", ".join(others)
    data = {"online": bool(info.get("online")), "node": node}
    if not NETWORK:
        return (f"Nœud {node} prêt : saisissez l'identifiant de votre réseau ZeroTier", None, items, data)
    if not want:
        return ("Réseau quitté : « Rejoindre le réseau » pour le retrouver", None, items, data)
    n = nets.get(want, {})
    status = n.get("status", "REQUESTING_CONFIGURATION")
    addrs = [a.split("/")[0] for a in n.get("assignedAddresses") or []]
    v4 = [a for a in addrs if ":" not in a]
    items["Réseau"] = f"{want} · {n['name']}" if n.get("name") else want
    if addrs:
        items["Adresses"] = ", ".join(addrs)
    if n.get("portDeviceName"):
        items["Interface"] = n["portDeviceName"]
    data.update(network=want, status=status, addresses=addrs)
    if status == "REQUESTING_CONFIGURATION":
        t0 = _pending.setdefault(want, time.monotonic())
        if time.monotonic() - t0 > 60:
            return ("Contrôleur du réseau injoignable depuis 1 min (identifiant juste ? accès internet ?)",
                    False, items, data)
    else:
        _pending.pop(want, None)
    if not info.get("online"):
        if time.monotonic() - _offline.setdefault("t", time.monotonic()) < 60:
            return "Connexion à ZeroTier…", None, items, data
        return ("Hors ligne depuis plus d'1 min : ZeroTier ne joint pas internet (UDP 9993 bloqué ?)",
                False, items, data)
    _offline.clear()
    if status in MSG:
        txt, ok = MSG[status]
        if status == "ACCESS_DENIED":
            txt = f"À autoriser : cochez le nœud {node} dans la liste des membres du réseau (my.zerotier.com)"
        return txt, ok, items, data
    if status != "OK":
        return f"Réseau : état {status}", False, items, data
    items["Pairs"] = "—" if peers is None else peers_text(peers)
    if not addrs:
        return ("Connecté, sans adresse : activez l'attribution automatique (IPv4 Auto-Assign) du réseau",
                False, items, data)
    items["Page web"] = f"http://{(v4 or addrs)[0]}/" if v4 else f"http://[{addrs[0]}]/"
    name = f"« {n['name']} »" if n.get("name") else want
    return f"Connecté à {name} : {(v4 or addrs)[0]}", True, items, data


if __name__ == "__main__":
    main()
