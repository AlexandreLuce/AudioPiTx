"""AudioPiTx : état des services, demandé directement à systemd (sans lancer systemctl).

`systemctl show` coûte cher sur un Raspberry Pi 2 : ~60 ms de processeur pour lancer systemctl, et surtout ~40 ms
pour systemd lui-même par service arrêté, qu'il relit depuis la carte SD à chaque demande (un service arrêté n'est
pas gardé en mémoire). La page interroge l'état toutes les 2 s : une page ouverte coûtait ainsi 13 % d'un cœur.

Ici, une connexion gardée ouverte sur le bus privé de systemd (/run/systemd/private, root seulement), protocole
D-Bus écrit à la main (bibliothèque standard seule) :
  - ListUnitsByPatterns : les services demandés qui sont chargés (ne charge rien) ;
  - GetUnitFileState : activé au démarrage ou non (lit les liens, ne charge rien) ;
  - propriétés lues sur les seuls services chargés. Un service non chargé est arrêté (inactive, dead).
Toutes les demandes partent ensemble, les réponses sont lues ensuite. Résultat au format de `systemctl show`
(textes) ; en cas d'erreur, `systemctl show` comme avant, puis nouvel essai du bus une minute plus tard.
"""

import functools, os, socket, struct, subprocess, threading, time

SOCKET = "/run/systemd/private"
DEST, OBJ, MGR = "org.freedesktop.systemd1", "/org/freedesktop/systemd1", "org.freedesktop.systemd1.Manager"
UNIT_IF, SVC_IF, PROPS_IF = "org.freedesktop.systemd1.Unit", "org.freedesktop.systemd1.Service", "org.freedesktop.DBus.Properties"

# Propriété -> (interface, mise en texte comme systemctl show, valeur d'un service non chargé)
def _ts(us):
    return time.strftime("%a %Y-%m-%d %H:%M:%S %Z", time.localtime(us / 1e6)) if us else ""


PROPS = {
    "MainPID": (SVC_IF, str, "0"),
    "NRestarts": (SVC_IF, str, "0"),
    "Result": (SVC_IF, str, "success"),
    "ActiveEnterTimestamp": (UNIT_IF, _ts, ""),
    "ActiveEnterTimestampMonotonic": (UNIT_IF, str, "0"),
    "ActiveExitTimestamp": (UNIT_IF, _ts, ""),
}
ALIGN = {"y": 1, "g": 1, "v": 1, "n": 2, "q": 2, "b": 4, "i": 4, "u": 4, "h": 4, "s": 4, "o": 4, "a": 4,
         "x": 8, "t": 8, "d": 8, "(": 8, "{": 8}


@functools.lru_cache(maxsize=64)
def _types(sig):
    """Types complets d'une signature : "asas" -> ("as", "as")."""
    out, i = [], 0
    while i < len(sig):
        j = i
        while sig[j] == "a":
            j += 1
        if sig[j] in "({":
            depth, k = 0, j
            while True:
                depth += sig[k] in "({"
                depth -= sig[k] in ")}"
                k += 1
                if not depth:
                    break
            j = k
        else:
            j += 1
        out.append(sig[i:j])
        i = j
    return tuple(out)


class _W:
    def __init__(self):
        self.b = bytearray()

    def pad(self, n):
        self.b += b"\0" * (-len(self.b) % n)

    def u(self, v):
        self.pad(4)
        self.b += struct.pack("<I", v)

    def s(self, v):
        e = v.encode()
        self.u(len(e))
        self.b += e + b"\0"

    def g(self, v):
        e = v.encode()
        self.b.append(len(e))
        self.b += e + b"\0"

    def value(self, t, v):
        if t in "so":
            self.s(v)
        elif t == "as":
            self.u(0)
            at, start = len(self.b) - 4, len(self.b)
            for x in v:
                self.s(x)
            struct.pack_into("<I", self.b, at, len(self.b) - start)
        else:
            raise ValueError("type non prévu : " + t)


NUM = {"u": (struct.Struct("<I"), 4), "h": (struct.Struct("<I"), 4), "i": (struct.Struct("<i"), 4),
       "n": (struct.Struct("<h"), 2), "q": (struct.Struct("<H"), 2), "x": (struct.Struct("<q"), 8),
       "t": (struct.Struct("<Q"), 8), "d": (struct.Struct("<d"), 8)}
U32 = NUM["u"][0]


class _R:
    def __init__(self, b):
        self.b, self.o = b, 0

    def al(self, n):
        self.o += -self.o % n

    def read(self, t):
        c = t[0]
        if c in "so":                               # le plus fréquent : chaînes et chemins
            o = self.o + (-self.o % 4)
            n = U32.unpack_from(self.b, o)[0]
            self.o = o + 5 + n
            return self.b[o + 4:o + 4 + n].decode("utf-8", "replace")
        if c in NUM:
            st, n = NUM[c]
            o = self.o + (-self.o % n)
            self.o = o + n
            return st.unpack_from(self.b, o)[0]
        if c == "b":
            o = self.o + (-self.o % 4)
            self.o = o + 4
            return bool(U32.unpack_from(self.b, o)[0])
        if c == "y":
            self.o += 1
            return self.b[self.o - 1]
        if c == "g":
            n = self.b[self.o]
            v = self.b[self.o + 1:self.o + 1 + n].decode()
            self.o += n + 2
            return v
        if c == "v":
            return self.read(self.read("g"))
        if c == "a":
            o = self.o + (-self.o % 4)
            n = U32.unpack_from(self.b, o)[0]
            self.o = o + 4
            el = t[1:]
            self.al(ALIGN[el[0]])
            end, out = self.o + n, []
            while self.o < end:
                out.append(self.read(el))
            return dict(out) if el[0] == "{" else out
        if c in "({":
            self.al(8)
            return tuple(self.read(x) for x in _types(t[1:-1]))
        raise ValueError("type D-Bus inconnu : " + t)


class Bus:
    """Connexion au bus privé de systemd ; une demande à la fois (verrou)."""
    def __init__(self, path=SOCKET):
        self.path, self.sock, self.serial, self.buf = path, None, 0, b""

    def close(self):
        if self.sock:
            try:
                self.sock.close()
            except OSError:
                pass
        self.sock, self.buf = None, b""

    def _line(self):
        while b"\r\n" not in self.buf:
            d = self.sock.recv(4096)
            if not d:
                raise OSError("bus fermé")
            self.buf += d
        line, self.buf = self.buf.split(b"\r\n", 1)
        return line

    def connect(self):
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(3)
        s.connect(self.path)
        self.sock = s
        s.sendall(b"\0AUTH EXTERNAL " + str(os.getuid()).encode().hex().encode() + b"\r\n")
        if not self._line().startswith(b"OK "):
            raise OSError("authentification refusée par systemd")
        s.sendall(b"BEGIN\r\n")

    def _recv(self, n):
        while len(self.buf) < n:
            d = self.sock.recv(65536)
            if not d:
                raise OSError("bus fermé")
            self.buf += d
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def _message(self, path, iface, member, sig, args):
        body = _W()
        for t, v in zip(_types(sig), args):
            body.value(t, v)
        self.serial += 1
        w = _W()
        w.b += b"l\x01\x00\x01" + struct.pack("<II", len(body.b), self.serial)
        w.u(0)
        at, start = len(w.b) - 4, len(w.b)
        fields = [(1, "o", path), (2, "s", iface), (3, "s", member), (6, "s", DEST)] + ([(8, "g", sig)] if sig else [])
        for code, t, v in fields:
            w.pad(8)
            w.b.append(code)
            w.g(t)
            (w.g if t == "g" else w.s)(v)
        struct.pack_into("<I", w.b, at, len(w.b) - start)
        w.pad(8)
        return self.serial, bytes(w.b + body.b)

    def _reply(self):
        """(numéro de la demande, erreur ou None, valeurs)."""
        head = self._recv(16)
        if head[:1] != b"l":
            raise OSError("ordre des octets non prévu")
        mtype = head[1]
        blen, _, flen = struct.unpack_from("<III", head, 4)
        rest = self._recv(flen + (-(16 + flen) % 8) + blen)
        r = _R(head + rest)
        r.o = 12
        fields = dict(r.read("a(yv)"))
        r.al(8)
        body = _R(r.b[r.o:r.o + blen])
        vals = [body.read(t) for t in _types(fields.get(8, ""))]
        if mtype == 3:
            return fields.get(5), fields.get(4, "erreur"), vals
        if mtype == 2:
            return fields.get(5), None, vals
        return None, None, vals                   # signal : sans rapport avec nos demandes

    def calls(self, reqs):
        """Demandes (chemin, interface, méthode, signature, arguments) envoyées ensemble ; réponses dans l'ordre :
        (erreur ou None, valeurs)."""
        if not self.sock:
            self.connect()
        serials, data = [], b""
        for r in reqs:
            n, m = self._message(*r)
            serials.append(n)
            data += m
        self.sock.sendall(data)
        got = {}
        while len(got) < len(serials):
            n, err, vals = self._reply()
            if n in serials:
                got[n] = (err, vals)
        return [got[n] for n in serials]


_BUS = Bus()
_LOCK = threading.Lock()
_FAIL = {"t": 0.0, "why": None}
# Activation au démarrage d'un service non chargé : GetUnitFileState coûte ~11 ms de processeur à systemd par
# service sur un Pi 2 (il parcourt tous les dossiers de services) ; gardée 30 s, oubliée dès que la page lance
# systemctl (invalidate). Un service chargé la donne comme propriété, gardée en mémoire par systemd.
FILE_TTL = 30
_FILES = {}


def invalidate():
    """À appeler après systemctl enable, disable… : activations relues à la demande suivante."""
    _FILES.clear()


def _show_bus(units, props):
    pats = [u if "." in u else u + ".service" for u in units]
    first = _BUS.calls([(OBJ, MGR, "ListUnitsByPatterns", "asas", ([], pats))])
    if first[0][0]:
        raise OSError(first[0][0])
    loaded = {row[0]: row for row in first[0][1][0]}      # (nom, description, chargement, état, sous-état, …, chemin, …)
    wanted = [p for p in props if p in PROPS]
    now = time.monotonic()
    files = dict(_FILES)                    # copie : un autre fil peut vider _FILES (invalidate) entre-temps
    reqs, keys = [], []
    for u in pats:
        row = loaded.get(u)
        if row:
            for iface, p in [(UNIT_IF, "UnitFileState")] + [(PROPS[p][0], p) for p in wanted]:
                reqs.append((row[6], PROPS_IF, "Get", "ss", (iface, p)))
                keys.append((u, p))
        elif "UnitFileState" in props and not (u in files and now - files[u][0] < FILE_TTL):
            reqs.append((OBJ, MGR, "GetUnitFileState", "s", (u,)))
            keys.append((u, "file"))
    vals = dict(zip(keys, _BUS.calls(reqs))) if reqs else {}
    out = {}
    for unit, u in zip(units, pats):
        row = loaded.get(u)
        d = {"Id": u, "LoadState": row[2] if row else "not-loaded", "ActiveState": row[3] if row else "inactive",
             "SubState": row[4] if row else "dead"}
        if row:
            err, v = vals.get((u, "UnitFileState"), ("absent", None))
            d["UnitFileState"] = "" if err or not v else v[0]
        elif "UnitFileState" in props:
            if (u, "file") in vals:
                err, v = vals[(u, "file")]
                files[u] = _FILES[u] = (now, "" if err or not v else v[0])     # erreur : pas de fichier de service
            d["UnitFileState"] = files[u][1]
        for p in wanted:
            err, v = vals.get((u, p), ("absent", None))
            d[p] = PROPS[p][2] if err or not v else PROPS[p][1](v[0])
        out[unit] = {k: d[k] for k in ["Id"] + list(props) if k in d}
    return out


def _show_cmd(units, props):
    try:
        txt = subprocess.run(["systemctl", "show", *units, "--property=" + ",".join(props)], capture_output=True,
                             text=True, timeout=10).stdout
    except Exception:
        txt = ""
    blocks = txt.strip().split("\n\n")
    return {u: dict(l.split("=", 1) for l in b.splitlines() if "=" in l)
            for u, b in zip(units, blocks + [""] * len(units))}


def show(units, props):
    """État de chaque service, comme `systemctl show UNITÉS --property=PROPS` : {unité: {propriété: texte}}."""
    units = list(units)
    if not units:
        return {}
    if not _FAIL["why"] or time.monotonic() - _FAIL["t"] > 60:
        with _LOCK:
            try:
                res = _show_bus(units, props)
                if _FAIL["why"]:
                    print("systemd : bus de nouveau joignable", flush=True)
                _FAIL["why"] = None
                return res
            except Exception as e:                    # bus fermé (systemd relancé), droits, protocole…
                _BUS.close()
                if not _FAIL["why"]:
                    print(f"systemd : bus injoignable ({e}) : systemctl show à la place", flush=True)
                _FAIL.update(t=time.monotonic(), why=str(e) or type(e).__name__)
    return _show_cmd(units, props)


if __name__ == "__main__":                          # essai : python3 audiopitx_systemd.py UNITÉ…
    import sys
    u = sys.argv[1:] or ["audiopitx-engine", "audiopitx-web", "audiopitx-dlna"]
    p = ["ActiveState", "SubState", "UnitFileState", "MainPID", "NRestarts", "Result", "ActiveEnterTimestamp",
         "ActiveEnterTimestampMonotonic"]
    t = time.process_time()
    a = show(u, p)
    print("bus :", f"{(time.process_time() - t) * 1000:.1f} ms", "(repli systemctl)" if _FAIL["why"] else "")
    t = time.process_time()
    b = _show_cmd(u, p)
    print("systemctl :", f"{(time.process_time() - t) * 1000:.1f} ms (sans compter systemctl ni systemd)")
    for x in u:
        same = {k: (a[x].get(k), b[x].get(k)) for k in p if a[x].get(k) != b[x].get(k)}
        print(x, "identique" if not same else same)
