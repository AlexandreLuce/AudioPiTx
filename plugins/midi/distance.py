"""Contrôleur MIDI branché sur un autre appareil (PC, tablette, téléphone) : la page du plugin, ouverte sur cet appareil, lit
son MIDI (Web MIDI) et l'envoie ici ; main.Midi le traite comme un contrôleur USB branché sur le Pi.

Un navigateur ne donne le MIDI qu'à une page sûre (HTTPS). Ce fichier apporte donc :
  certificate()  clé P-256 et certificat autosigné, fabriqués ici une fois pour toutes et gardés dans STATE_DIR (le
                 navigateur retient l'exception pour ce certificat : il ne change jamais) ;
  lan_name()     le nom du Pi sur le réseau, car Firefox refuse le MIDI à une page ouverte par une adresse IP ;
  secure()       un serveur HTTP existant passe en TLS, la négociation dans le fil de chaque connexion ;
  Link           la liaison WebSocket : messages MIDI dans les deux sens, en binaire, et surveillance de la liaison.
"""
import base64, collections, hashlib, json, os, secrets, select, socket, ssl, struct, threading, time

# ------------------------------------------------------------------ certificat (courbe P-256, FIPS 186-5 ; X.509, RFC 5280)
P = 2**256 - 2**224 + 2**192 + 2**96 - 1
N = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
G = (0x6B17D1F2E12C4247F8BCE6E563A440F277037D812DEB33A0F4A13945D898C296,
     0x4FE342E2FE1A7F9B8EE7EB4A7C0F9E162BCE33576B315ECECBB6406837BF51F5)


def _mul(k):
    """k fois G, en coordonnées jacobiennes : une seule division, à la fin (un Pi 2 y passe moins d'une seconde)."""
    x, y, z = 0, 1, 0                       # point à l'infini
    gx, gy = G
    for bit in bin(k)[2:]:
        if z:                               # doublement (a = -3)
            d, g = z * z % P, y * y % P
            b, a = x * g % P, 3 * (x - d) * (x + d) % P
            z = ((y + z) ** 2 - g - d) % P
            x = (a * a - 8 * b) % P
            y = (a * (4 * b - x) - 8 * g * g) % P
        if bit == "1":
            if not z:
                x, y, z = gx, gy, 1
                continue
            zz = z * z % P                  # addition de G ; k < N : jamais le même point ni son opposé
            h, r = (gx * zz - x) % P, (gy * z * zz - y) % P
            hh = h * h % P
            v, hhh = x * hh % P, h * hh % P
            x = (r * r - hhh - 2 * v) % P
            y, z = (r * (v - x) - y * hhh) % P, z * h % P
    i = pow(z, -1, P)
    return x * i * i % P, y * i * i * i % P


def _der(tag, *parts):
    body = b"".join(parts)
    n = len(body)
    size = bytes([n]) if n < 128 else (lambda b: bytes([0x80 | len(b)]) + b)(n.to_bytes((n.bit_length() + 7) // 8, "big"))
    return bytes([tag]) + size + body


def _int(v):
    return _der(2, v.to_bytes(v.bit_length() // 8 + 1, "big"))


def _oid(txt):
    a, b, *rest = map(int, txt.split("."))
    out = bytes([40 * a + b])
    for v in rest:
        part = [v & 0x7F]
        while v := v >> 7:
            part.append(0x80 | v & 0x7F)
        out += bytes(reversed(part))
    return _der(6, out)


def _pem(name, der):
    b = base64.b64encode(der)
    return b"-----BEGIN %b-----\n%b\n-----END %b-----\n" % (name, b"\n".join(b[i:i + 64] for i in range(0, len(b), 64)), name)


def make_certificate(names):
    """(clé, certificat) en PEM. names : noms du Pi sur le réseau."""
    d = secrets.randbelow(N - 1) + 1
    q = _mul(d)
    point = b"\x04" + q[0].to_bytes(32, "big") + q[1].to_bytes(32, "big")
    curve, algo = _oid("1.2.840.10045.3.1.7"), _der(0x30, _oid("1.2.840.10045.4.3.2"))
    who = _der(0x30, _der(0x31, _der(0x30, _oid("2.5.4.3"), _der(0x0C, "AudioPiTx MIDI".encode()))))
    # dates fixes : l'heure d'un Pi qui démarre sans réseau est fausse
    dates = _der(0x30, _der(0x17, b"200101000000Z"), _der(0x17, b"491231235959Z"))
    ext = _der(0x30, _der(0x30, _oid("2.5.29.17"), _der(4, _der(0x30, *(_der(0x82, n.encode()) for n in names)))),
               _der(0x30, _oid("2.5.29.37"), _der(4, _der(0x30, _oid("1.3.6.1.5.5.7.3.1")))))
    body = _der(0x30, _der(0xA0, _int(2)), _int(secrets.randbits(120) | 1 << 119), algo, who, dates, who,
                _der(0x30, _der(0x30, _oid("1.2.840.10045.2.1"), curve), _der(3, b"\0", point)), _der(0xA3, ext))
    e = int.from_bytes(hashlib.sha256(body).digest(), "big")
    r = s = 0
    while not r or not s:
        k = secrets.randbelow(N - 1) + 1
        r = _mul(k)[0] % N
        s = pow(k, -1, N) * (e + r * d) % N
    cert = _der(0x30, body, algo, _der(3, b"\0", _der(0x30, _int(r), _int(s))))
    key = _der(0x30, _int(1), _der(4, d.to_bytes(32, "big")), _der(0xA0, curve), _der(0xA1, _der(3, b"\0", point)))
    return _pem(b"EC PRIVATE KEY", key), _pem(b"CERTIFICATE", cert)


def context(folder):
    """Contexte TLS du plugin ; le certificat est fabriqué la première fois, ou s'il est illisible."""
    path = os.path.join(folder, "distance.pem")
    for _ in range(2):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        try:
            ctx.load_cert_chain(path)
            return ctx
        except (OSError, ssl.SSLError):
            pass
        host = "".join(c for c in socket.gethostname() if c.isascii() and (c.isalnum() or c == "-")) or "audiopitx"
        tmp = path + ".tmp"
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:       # clé privée : au plugin seul
            f.write(b"".join(make_certificate([host, host + ".local"])))
        os.replace(tmp, path)
    raise OSError("certificat illisible")


def lan_name():
    """Nom du Pi sur le réseau (mDNS), s'il mène bien à ce Pi ; "" sinon : inconnu, ou pris par un autre appareil."""
    name = socket.gethostname().lower() + ".local"
    try:
        ip = socket.getaddrinfo(name, None, socket.AF_INET, socket.SOCK_DGRAM)[0][4][0]
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.bind((ip, 0))                 # refusé si l'adresse n'est pas à cette machine
    except (OSError, UnicodeError):
        return ""
    return "" if ip.startswith("127.") else name


def secure(srv, folder):
    """Le serveur srv parle TLS. La négociation se fait à la première lecture, dans le fil de la connexion et sous son
    délai : un visiteur muet ne bloque pas les autres."""
    srv.socket = context(folder).wrap_socket(srv.socket, server_side=True, do_handshake_on_connect=False)
    return srv


# ------------------------------------------------------------------ liaison WebSocket (RFC 6455)
class Link:
    """Un contrôleur à distance. Côté plugin (main.Midi) : fileno() pour select, recv(), send(), close(). Côté réseau : run(),
    dans le fil de la requête, seul à toucher la connexion TLS (deux fils à la fois sur une même connexion : interdit)."""
    MAX = 8192                              # octets par message : un SysEx de programme en fait une centaine
    RATE = 4000                             # messages, ou dizaines d'octets, par seconde : bien plus qu'un câble MIDI
    HELD = 1 << 18                          # octets en attente d'envoi : un client qui ne lit pas ce qu'on lui répond est fermé
    PING, LOST = 2.0, 7.0                   # s : la page répond d'elle-même ; muette, elle est perdue (Wi-Fi coupé, veille)

    def __init__(self, sock, name, where):
        self.sock, self.name, self.where = sock, name, where
        self.inner, self.outer = socket.socketpair()              # outer : octets MIDI reçus, pour le fil du plugin
        self.wake_r, self.wake_w = socket.socketpair()
        for s in (self.inner, self.outer, self.wake_r, self.wake_w):
            s.setblocking(False)
        self.out, self.why, self.dead = collections.deque(), "", threading.Event()

    # -------- côté plugin
    def fileno(self):
        return self.outer.fileno()

    def recv(self, n):
        return self.outer.recv(n)

    def _push(self, op, data):
        if self.dead.is_set():
            raise OSError("contrôleur à distance déconnecté")
        if len(self.out) > 500:
            raise OSError("liaison à distance trop lente")
        self.out.append(self.frame(op, data))
        try:
            self.wake_w.send(b"x")
        except OSError:                     # déjà réveillé
            pass

    def send(self, data):
        """Un message MIDI complet, vers le contrôleur."""
        self._push(2, bytes(data))

    def tell(self, **d):
        self._push(1, json.dumps(d, ensure_ascii=False).encode())

    def close(self, why=""):
        """Fin demandée ; run() ferme la connexion."""
        self.why = self.why or why
        self.dead.set()
        try:
            self.wake_w.send(b"x")
        except OSError:
            pass

    # -------- côté réseau
    @staticmethod
    def frame(op, data):
        n = len(data)
        return bytes([0x80 | op]) + (bytes([n]) if n < 126 else b"\x7e" + struct.pack(">H", n)) + data

    @classmethod
    def parse(cls, buf):
        """Prochaine trame entière de buf (bytearray, consommé) : (code, données) ; None s'il en manque."""
        if len(buf) < 2:
            return None
        op, n, at = buf[0], buf[1] & 0x7F, 2
        if op & 0x70 or not op & 0x80 or not buf[1] & 0x80:     # extension, message coupé ou non masqué : jamais d'un navigateur
            raise ValueError("trame refusée")
        if n == 126:
            if len(buf) < 4:
                return None
            n, at = struct.unpack(">H", buf[2:4])[0], 4
        if n == 127 or n > cls.MAX:                              # 127 : longueur sur 64 bits
            raise ValueError("message trop long")
        if len(buf) < at + 4 + n:
            return None
        mask, data = buf[at:at + 4], buf[at + 4:at + 4 + n]
        del buf[:at + 4 + n]
        return op & 0x0F, bytes(b ^ mask[i & 3] for i, b in enumerate(data))

    def run(self):
        """Fait vivre la liaison jusqu'à sa fin."""
        s, buf, send = self.sock, bytearray(), bytearray()
        s.setblocking(False)
        heard = ping = time.monotonic()
        closing, count, since = 0.0, 0, heard
        try:
            while True:
                now = time.monotonic()
                if self.dead.is_set() and not closing:
                    closing = now + 1.0
                    self.out.append(self.frame(1, json.dumps({"bye": self.why}, ensure_ascii=False).encode()))
                    self.out.append(self.frame(8, b"\x03\xe8"))
                if closing and (now > closing or not self.out and not send):
                    return
                if now - heard > self.LOST:
                    self.why = self.why or "liaison perdue"
                    return
                if now - ping >= self.PING:
                    ping = now
                    self.out.append(self.frame(9, b""))
                while self.out:
                    send += self.out.popleft()
                if send:
                    try:
                        del send[:s.send(send)]
                    except (ssl.SSLWantReadError, ssl.SSLWantWriteError, BlockingIOError):
                        pass
                    if len(send) > self.HELD:
                        raise ValueError("liaison à distance trop lente")
                if not s.pending():
                    r, _, _ = select.select([s, self.wake_r], [s] if send else [], [], 0.5)
                    if self.wake_r in r:
                        self.wake_r.recv(4096)
                try:
                    data = s.recv(4096)
                    if not data:
                        return
                    buf += data
                except (ssl.SSLWantReadError, ssl.SSLWantWriteError, BlockingIOError):
                    continue
                while (m := self.parse(buf)) is not None:
                    heard = time.monotonic()
                    if heard - since >= 1:
                        count, since = 0, heard
                    count += 1 + len(m[1]) // 10
                    if count > self.RATE:
                        raise ValueError("débit trop élevé")
                    if m[0] == 8:
                        return
                    if m[0] == 9:
                        self.out.append(self.frame(10, m[1][:125]))
                    if m[0] == 2 and not self.dead.is_set():
                        try:
                            self.inner.send(m[1])
                        except BlockingIOError:                  # le plugin ne lit plus : rien ne s'accumule
                            pass
        except (OSError, ValueError) as e:
            self.why = self.why or str(e)
        finally:
            self.dead.set()
            self.inner.close()                                   # le fil du plugin lit la fin, relâche les notes et ferme outer
            self.wake_r.close()

    def free(self, why=""):
        """Par le fil du plugin, quand il a fini."""
        self.close(why)
        self.outer.close()


def accept_key(key):
    return base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
