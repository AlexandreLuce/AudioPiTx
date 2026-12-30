"""Client MQTT 3.1.1 minimal (bibliothèque standard) : connexion avec nom et mot de passe, message de départ
(« offline » si le Pi disparaît), publication et abonnement en QoS 0, reconnexion automatique.

Assez pour Home Assistant (intégration MQTT, broker Mosquitto) : découverte des entités et commandes.

Un seul fil fait toutes les entrées-sorties réseau : publish() ne fait que mettre le message dans une file, et ne
bloque donc jamais l'appelant (fil des envois infrarouges, page). Un broker qui ne lit plus (Wi-Fi coupé sans
fermeture de la connexion) fait échouer l'envoi au bout de SEND_TIMEOUT : connexion refaite, rien de figé."""
import collections, select, socket, struct, threading, time

SEND_TIMEOUT = 10.0                         # s : envoi ou fin d'un paquet commencé
QUEUE_MAX = 1000                            # messages en attente au plus (les plus anciens sont perdus)


def _str(s):
    b = s.encode() if isinstance(s, str) else bytes(s)
    return struct.pack("!H", len(b)) + b


def _packet(kind, body=b""):
    n, out = len(body), bytearray([kind])
    while True:
        byte, n = n % 128, n // 128
        out.append(byte | (0x80 if n else 0))
        if not n:
            break
    return bytes(out) + body


DISCONNECT = _packet(0xE0)


class Client:
    def __init__(self, host, port=1883, client_id="audiopitx", user="", password="", will=None, keepalive=60,
                 on_message=None, on_connect=None, log=print):
        self.host, self.port, self.client_id = host, int(port), client_id
        self.user, self.password, self.will, self.keepalive = user, password, will, keepalive
        self.on_message, self.on_connect, self.log = on_message, on_connect, log
        self.sock = None
        self.out = collections.deque(maxlen=QUEUE_MAX)
        self.connected = threading.Event()
        self.stopped = threading.Event()
        self.closing = threading.Event()        # stop() : file vidée, puis DISCONNECT
        self.done = threading.Event()
        self.error = ""
        self.subs = []
        self.mid = 0

    # -------------------------------------------------------------- appels des autres fils
    def publish(self, topic, payload, retain=False):
        """Met le message dans la file (QoS 0) ; False si la connexion est coupée (message perdu, comme en QoS 0 :
        à la reconnexion, on_connect republie l'état)."""
        if not self.connected.is_set() or self.closing.is_set():
            return False
        if isinstance(payload, str):
            payload = payload.encode()
        self.out.append(_packet(0x30 | (1 if retain else 0), _str(topic) + payload))
        return True

    def subscribe(self, *topics):
        for t in topics:
            if t not in self.subs:
                self.subs.append(t)
        if self.connected.is_set():
            self._subscribe(topics)

    def stop(self, timeout=2.0):
        """Envoie ce qui reste dans la file (le « offline » publié juste avant), puis se déconnecte proprement (le
        message de départ n'est alors pas publié par le broker)."""
        self.closing.set()
        if self.connected.is_set():
            self.done.wait(timeout)
        self.stopped.set()
        self._close()

    # -------------------------------------------------------------- fil réseau
    def _subscribe(self, topics):
        if not topics:
            return
        self.mid = self.mid % 65535 + 1
        body = struct.pack("!H", self.mid) + b"".join(_str(t) + b"\x00" for t in topics)
        self.out.append(_packet(0x82, body))

    def _recv(self, n):
        buf = b""
        while len(buf) < n:
            chunk = self.sock.recv(n - len(buf))
            if not chunk:
                raise OSError("connexion fermée par le broker")
            buf += chunk
        return buf

    def _read_packet(self):
        """(en-tête, corps) d'un paquet ; appelé quand le socket a des données (paquet lu jusqu'au bout)."""
        try:
            head = self._recv(1)[0]
            n, mult = 0, 1
            for _ in range(4):
                b = self._recv(1)[0]
                n += (b & 0x7F) * mult
                if not b & 0x80:
                    break
                mult *= 128
            if n > 1 << 20:
                raise OSError("message MQTT trop grand")
            return head, self._recv(n) if n else b""
        except socket.timeout:
            raise OSError("message MQTT incomplet") from None

    def _connect(self):
        s = socket.create_connection((self.host, self.port), timeout=SEND_TIMEOUT)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        flags, payload = 0x02, _str(self.client_id)           # session propre
        if self.will:
            topic, msg, retain = self.will
            flags |= 0x04 | (0x20 if retain else 0)
            payload += _str(topic) + _str(msg)
        if self.user:
            flags |= 0x80
            payload += _str(self.user)
            if self.password:
                flags |= 0x40
                payload += _str(self.password)
        self.sock = s
        s.sendall(_packet(0x10, _str("MQTT") + bytes([4, flags]) + struct.pack("!H", self.keepalive) + payload))
        head, body = self._read_packet()
        if head >> 4 != 2 or len(body) < 2:
            raise OSError("réponse inattendue du broker")
        if body[1]:
            raise PermissionError({1: "version de protocole refusée", 2: "identifiant refusé",
                                   3: "broker indisponible", 4: "nom ou mot de passe refusé",
                                   5: "accès refusé (nom et mot de passe ?)"}.get(body[1], f"refus {body[1]}"))

    def _flush(self):
        while self.out:
            pkt = self.out.popleft()
            self.sock.sendall(pkt)                            # SEND_TIMEOUT : socket.timeout -> reconnexion
            if pkt is DISCONNECT:
                return True
        return False

    def _handle(self, head, body):
        if head >> 4 != 3:                                    # seuls les PUBLISH reçus intéressent le plugin
            return
        qos = head >> 1 & 3
        tl = struct.unpack("!H", body[:2])[0]
        topic = body[2:2 + tl].decode("utf-8", "replace")
        rest = body[2 + tl:]
        if qos:
            pid, rest = rest[:2], rest[2:]
            if qos == 1:
                self.out.append(_packet(0x40, pid))           # PUBACK
        # Message gardé par le broker (« retain »), renvoyé à chaque abonnement : une vieille commande serait rejouée à
        # chaque reconnexion (ampli rallumé la nuit). Rien n'est perdu : on_connect publie déjà tout l'état
        if self.on_message and not head & 1:
            try:
                self.on_message(topic, rest)
            except Exception as e:
                self.log(f"MQTT, message {topic} : {e!r}")

    def run(self):
        """Boucle de connexion, d'envoi et de lecture (à lancer dans un fil) ; reconnecte avec une attente croissante."""
        delay = 2
        while not self.stopped.is_set() and not self.closing.is_set():
            try:
                self._connect()
            except Exception as e:
                self.error = str(e) or e.__class__.__name__
                self._close()
                self.stopped.wait(delay)
                delay = min(delay * 2, 60)
                continue
            delay, self.error = 2, ""
            self.out.clear()                                  # restes d'une connexion précédente
            self._subscribe(list(self.subs))
            self.connected.set()
            if self.on_connect:
                try:
                    self.on_connect()
                except Exception as e:
                    self.log(f"MQTT, à la connexion : {e!r}")
            last_out = last_in = time.monotonic()
            try:
                while not self.stopped.is_set():
                    if self.closing.is_set() and not self.out:
                        self.out.append(DISCONNECT)
                    if self.out:
                        if self._flush():
                            self.done.set()
                            break
                        last_out = time.monotonic()
                    r, _, _ = select.select([self.sock], [], [], 0.1)
                    now = time.monotonic()
                    if r:
                        head, body = self._read_packet()
                        last_in = now
                        self._handle(head, body)
                    if now - last_out > self.keepalive / 2:
                        self.out.append(_packet(0xC0))         # PINGREQ
                    if now - last_in > self.keepalive * 1.5:
                        raise OSError("le broker ne répond plus")
            except Exception as e:                            # coupure, envoi bloqué, ou paquet mal formé
                self.error = str(e) or "connexion perdue"
            finally:
                self.connected.clear()
                self._close()
            if not self.closing.is_set():
                self.stopped.wait(2)
        self.done.set()

    def _close(self):
        s, self.sock = self.sock, None
        if s:
            try:
                s.close()
            except OSError:
                pass
