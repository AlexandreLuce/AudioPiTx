#!/usr/bin/env python3
"""Passerelle VBAN -> Sendspin : AudioPiTx devient une entrée ligne de Music Assistant.

Le service joue le rôle Sendspin « source » (source@v1) avec aiosendspin, la bibliothèque de
Music Assistant :
- il s'annonce en mDNS (_sendspin._tcp, port 8928) ; Music Assistant s'y connecte et liste
  l'entrée parmi ses sources (« Live Input ») ;
- quand Music Assistant demande le flux (commande « start »), il réclame à audiopitx-emitter une copie
  des paquets VBAN déjà égalisés (fichier /dev/shm/audiopitx-monitor-sendspin) et les retransmet sans
  conversion : le PCM VBAN (petit-boutiste, entrelacé, 16 ou 24 bits) est celui de Sendspin ;
- il signale la présence d'un signal d'après les vumètres de audiopitx-emitter (démarrage automatique
  possible dans Music Assistant) ;
- il publie son état dans /dev/shm/audiopitx-sendspin.json et lit les demandes d'appairage de la
  page web dans /run/audiopitx/sendspin-cmd (écrit par root, lu sans être effacé).
"""
import asyncio
import json
import logging
import os
import re
import signal
import socket
import time
from pathlib import Path

from aiohttp import web
from aiosendspin.client import ClientListener, PairingSupport, SendspinClient
from aiosendspin.models.core import DeviceInfo
from aiosendspin.models.player import SupportedAudioFormat
from aiosendspin.models.types import AudioCodec, Roles, SignalState
from aiosendspin.noise import FileClientPairingStore, Identity, b64url_decode, b64url_encode

VERSION = "1.1.0"
CONF = os.environ.get("AUDIOPITX_SENDSPIN_CONF", "/etc/default/audiopitx-sendspin")
EMITTER_CONF = os.environ.get("AUDIOPITX_CONF", "/etc/default/audiopitx-emitter")
STATE_DIR = Path(os.environ.get("STATE_DIRECTORY", "/var/lib/audiopitx-sendspin"))
MONITOR = "/dev/shm/audiopitx-monitor-sendspin"     # port local où audiopitx-emitter envoie la copie du flux
LEVEL = "/dev/shm/audiopitx-level"                   # niveaux et format publiés par audiopitx-emitter
STATUS = "/dev/shm/audiopitx-sendspin.json"          # état, lu par la page web
# Demandes de la page web (appairage) : fichier écrit par root dans /run/audiopitx ; le service, sans droits, le
# lit sans pouvoir l'effacer : une demande est un fichier nouveau (autre inode ou autre date)
CMD = os.path.join(os.environ.get("AUDIOPITX_RUN", "/run/audiopitx"), "sendspin-cmd")


def cmd_sig():
    try:
        st = os.stat(CMD)
        return st.st_ino, st.st_mtime_ns
    except OSError:
        return None

SR_LIST = [6000, 12000, 24000, 48000, 96000, 192000, 384000, 8000, 16000, 32000, 64000, 128000,
           256000, 512000, 11025, 22050, 44100, 88200, 176400, 352800, 705600]
CHUNK_MS = 20                   # durée des blocs envoyés (spécification : 5 à 150 ms)
DSP_LATENCY_US = 1_000          # traitement, réveil et envoi local d'un paquet par audiopitx-emitter
SIGNAL_ATTACK_S = 0.5           # signal au-dessus du seuil pendant 0,5 s : « présent »
SIGNAL_RELEASE_S = 5.0          # sous le seuil pendant 5 s : « absent »

log = logging.getLogger("audiopitx-sendspin")


def read_kv(path):
    kv = {}
    try:
        with open(path) as f:
            for line in f:
                m = re.match(r"^\s*([A-Z][A-Z0-9_]*)=(.*)$", line)
                if m:
                    kv[m.group(1)] = m.group(2).strip().strip('"')
    except OSError:
        pass
    return kv


def write_atomic(path, txt):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        f.write(txt)
    os.replace(tmp, path)


def unlink(path):
    try:
        os.unlink(path)
    except OSError:
        pass


def read_level():
    try:
        with open(LEVEL) as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) and time.time() - d.get("t", 0) < 2.5 else None


def load_identity(path):
    """Identité Noise persistante : sa clé publique est l'identifiant Sendspin de l'appareil."""
    try:
        return Identity.from_private_bytes(b64url_decode(json.loads(path.read_text())["private_key"]))
    except (OSError, ValueError, KeyError):
        identity = Identity.generate()
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"private_key": b64url_encode(identity.private_bytes)}, f)
        log.info("Nouvelle identité Sendspin : %s", identity.peer_id)
        return identity


class Bridge:
    def __init__(self, conf):
        self.name = conf.get("SENDSPIN_NAME") or "AudioPiTx"
        self.port = int(conf.get("SENDSPIN_PORT") or 8928)
        self.signal_db = float(conf.get("SENDSPIN_SIGNAL_DB") or -50)
        self.unpaired = conf.get("SENDSPIN_UNPAIRED", "1") != "0"
        self.client = None
        self.capture = None
        self.fmt = None                  # (fréquence, bits, canaux) du flux ouvert
        self.lock = asyncio.Lock()
        self.queue = asyncio.Queue(maxsize=50)
        self.buf = bytearray()
        self.buf_frames = 0
        self.buf_ts = 0
        self.next_ts = None              # horodatage (horloge client, µs) du prochain échantillon
        self.period_us = 2_700           # période ALSA de l'émetteur (paquets envoyés par lots)
        self.signal = SignalState.ABSENT
        self.above = self.below = 0.0
        self.pair_code = None
        self.stats = {"chunks": 0, "dropped": 0, "resyncs": 0, "mismatch": 0, "starts": 0}
        self.last_error = ""
        self.stream_since = None
        self.udp_port = 0

    # ------------------------------------------------------------ démarrage

    async def run(self):
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        identity = load_identity(STATE_DIR / "identity.json")
        store = await FileClientPairingStore.open(STATE_DIR / "pairing.json")
        self.client = SendspinClient(
            identity=identity,
            client_name=self.name,
            roles=[Roles.SOURCE],
            pairing_store=store,
            device_info=DeviceInfo(product_name="AudioPiTx (Raspberry Pi + ADC I2S)",
                                   software_version=f"audiopitx-sendspin {VERSION}"),
            source_name="Entrée ligne",
            pairing_support=PairingSupport(pairing_code_display=self._show_code,
                                           offer_static_pairing_code=False),
        )
        await self.client.set_unpaired_access(enabled=self.unpaired)
        self.client.add_server_command_listener(self._on_command)
        self.client.add_disconnect_listener(lambda: asyncio.ensure_future(self.end_stream("déconnexion")))

        loop = asyncio.get_running_loop()
        transport, _ = await loop.create_datagram_endpoint(
            lambda: _Udp(self), local_addr=("127.0.0.1", 0))
        transport.get_extra_info("socket").setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 18)
        self.udp_port = transport.get_extra_info("sockname")[1]

        listener = ClientListener(client_id=identity.peer_id, on_connection=self._on_connection,
                                  port=self.port, client_name=self.name)
        await listener.start()
        log.info("Passerelle Sendspin %s : « %s », identifiant %s, port %d, accès sans appairage %s",
                 VERSION, self.name, identity.peer_id, self.port, "autorisé" if self.unpaired else "refusé")
        tasks = [asyncio.create_task(t) for t in (self._feeder(), self._announce(), self._watch_signal(),
                                                   self._status())]
        try:
            await asyncio.gather(*tasks)
        finally:
            unlink(MONITOR)
            unlink(STATUS)
            await self.client.disconnect()
            await listener.stop()
            transport.close()

    async def _on_connection(self, ws: web.WebSocketResponse):
        log.info("Connexion entrante d'un serveur Sendspin")
        try:
            await self.client.attach_websocket(ws)
        except Exception as err:      # handshake refusé, appairage manquant…
            log.warning("Connexion Sendspin terminée : %s", err)
            self.last_error = str(err)

    async def _show_code(self, code, *, grouped):
        self.pair_code = grouped
        if grouped:
            log.info("Appairage : saisir le code %s dans Music Assistant", grouped)

    # ------------------------------------------------------------ flux

    def _on_command(self, payload):
        src = getattr(payload, "source", None)
        if src is None:
            return
        log.info("Commande source de Music Assistant : %s", src.command)
        if src.command == "start":
            asyncio.ensure_future(self.begin_stream())
        elif src.command == "stop":
            asyncio.ensure_future(self.end_stream("demandé par le serveur"))

    def _current_format(self):
        """Format du flux VBAN : celui annoncé par audiopitx-emitter, sinon sa configuration."""
        lv = read_level()
        if lv and lv.get("rate"):
            return int(lv["rate"]), int(lv["bits"]), int(lv["ch"])
        c = read_kv(EMITTER_CONF)
        return int(c.get("VBAN_RATE", 48000)), 24 if c.get("VBAN_FORMAT") == "24I" else 16, int(c.get("VBAN_CHANNELS", 2))

    async def begin_stream(self):
        """Ouvre un flux pour chaque « start » du serveur.

        aiosendspin ne transmet un « start » que si aucun flux n'est ouvert : le précédent a été
        fermé de son côté (arrêt demandé, activité « playback » retirée, reconnexion…), parfois
        sans « stop » visible ici. Une nouvelle capture est donc créée à chaque fois, liée à la
        connexion en cours.
        """
        async with self.lock:
            old, self.capture = self.capture, None
            if old is not None:
                try:
                    await old.stop()
                except Exception as err:
                    log.debug("Fin du flux précédent : %s", err)
            rate, bits, ch = self._current_format()
            try:
                capture = self.client.create_source_capture(
                    SupportedAudioFormat(codec=AudioCodec.PCM, sample_rate=rate, bit_depth=bits, channels=ch))
                await capture.start()
            except Exception as err:
                unlink(MONITOR)
                self.stream_since = None
                log.warning("Flux Sendspin non démarré : %s", err)
                self.last_error = f"démarrage refusé : {err}"
                return
            self.capture, self.fmt = capture, (rate, bits, ch)
            lv = read_level()
            self.period_us = (lv["period"] / rate * 1e6) if lv and lv.get("period") else 2_700
            self.buf.clear()
            self.buf_frames = 0
            self.next_ts = None
            while not self.queue.empty():       # blocs de l'ancien flux
                self.queue.get_nowait()
            self.stream_since = time.time()
            self.stats["starts"] += 1
            self.last_error = ""
            write_atomic(MONITOR, f"{self.udp_port}\n")      # audiopitx-emitter commence la copie (< 100 ms)
            log.info("Flux Sendspin ouvert : PCM %d Hz, %d bits, %d canal(aux)", rate, bits, ch)

    @staticmethod
    def _stream_open(capture):
        """Le flux de cette capture est-il toujours ouvert côté aiosendspin ?"""
        conn = getattr(capture, "_connection", None)
        try:
            return conn is None or (conn.connected and conn.is_source_stream_active())
        except Exception:
            return True

    async def _check_stream(self):
        """Libère la capture dont aiosendspin a fermé le flux (la copie VBAN s'arrête)."""
        async with self.lock:
            if self.capture is not None and not self._stream_open(self.capture):
                self.capture = None
                self.stream_since = None
                unlink(MONITOR)
                log.info("Flux Sendspin fermé par le serveur")

    async def end_stream(self, why):
        async with self.lock:
            unlink(MONITOR)
            capture, self.capture = self.capture, None
            self.stream_since = None
            if capture is None:
                return
            try:
                await capture.stop()
            except Exception as err:
                log.debug("Fin de flux : %s", err)
            log.info("Flux Sendspin fermé (%s)", why)

    def on_packet(self, data):
        """Paquet VBAN reçu de audiopitx-emitter : regroupé en blocs de 20 ms horodatés."""
        if self.capture is None or len(data) < 28 or data[:4] != b"VBAN" or data[4] & 0xE0:
            return
        bps = {1: 2, 2: 3}.get(data[7] & 7)
        if not bps:
            return
        rate, ns, nc = SR_LIST[data[4] & 0x1F], data[5] + 1, data[6] + 1
        if (rate, bps * 8, nc) != self.fmt:
            self.stats["mismatch"] += 1
            if self.stats["mismatch"] % 400 == 1:
                log.warning("Format VBAN %d Hz/%d bits/%d can. différent du flux ouvert %s : paquets ignorés",
                            rate, bps * 8, nc, self.fmt)
            return
        dur = ns * 1_000_000 / rate
        # Horloge d'échantillons continue, recalée en douceur sur l'heure d'arrivée des paquets :
        # gigue de réception lissée, dérive entre le quartz de l'ADC et l'horloge du Pi suivie.
        # Les paquets d'une période ALSA partent ensemble à sa fin : en moyenne, le début d'un paquet a
        # été capturé (période + paquet) / 2 avant son arrivée, plus le temps de traitement.
        est = self.client.now_us() - (self.period_us + dur) / 2 - DSP_LATENCY_US
        if self.next_ts is None or abs(est - self.next_ts) > 100_000:
            if self.next_ts is not None:
                self.stats["resyncs"] += 1
            self.next_ts = est
        else:
            self.next_ts += (est - self.next_ts) * 0.005
        if not self.buf_frames:
            self.buf_ts = int(self.next_ts)
        self.buf += data[28:28 + ns * nc * bps]
        self.buf_frames += ns
        self.next_ts += dur
        if self.buf_frames >= rate * CHUNK_MS // 1000:
            try:
                self.queue.put_nowait((bytes(self.buf), self.buf_ts))
            except asyncio.QueueFull:
                pass
            self.buf.clear()
            self.buf_frames = 0

    async def _feeder(self):
        while True:
            pcm, ts = await self.queue.get()
            async with self.lock:
                if self.capture is None:
                    continue
                try:
                    await self.capture.feed(pcm, ts)
                    self.stats["chunks"] += 1
                except (RuntimeError, ConnectionError) as err:   # flux fermé par le serveur entre-temps
                    self.stats["dropped"] += 1
                    log.debug("Bloc abandonné : %s", err)
                    if not self._stream_open(self.capture):
                        self.capture = None
                        self.stream_since = None
                        unlink(MONITOR)
                        log.info("Flux Sendspin fermé par le serveur")

    async def _announce(self):
        """Rafraîchit la demande de copie tant que le flux est ouvert (audiopitx-emitter l'oublie après 3 s)."""
        while True:
            await asyncio.sleep(1.0)
            await self._check_stream()
            if self.capture is not None:
                write_atomic(MONITOR, f"{self.udp_port}\n")

    # ------------------------------------------------------------ signal, état, commandes

    async def _watch_signal(self):
        thr = 10 ** (self.signal_db / 20)
        while True:
            await asyncio.sleep(0.1)
            lv = read_level()
            peak = 0.0
            if lv and not lv.get("stall"):
                peak = max(10 ** (lv["out"][0][0] / 20), 10 ** (lv["out"][1][0] / 20))
            if peak >= thr:
                self.above += 0.1
                self.below = 0.0
                new = SignalState.PRESENT if self.above >= SIGNAL_ATTACK_S else self.signal
            else:
                self.below += 0.1
                self.above = 0.0
                new = SignalState.ABSENT if self.below >= SIGNAL_RELEASE_S else self.signal
            if new != self.signal:
                self.signal = new
                log.info("Signal %s", "présent" if new == SignalState.PRESENT else "absent")
                try:
                    await self.client.set_source_signal(new)
                except Exception as err:
                    log.debug("Signal non transmis : %s", err)

    async def _status(self):
        seen = cmd_sig()                    # demande antérieure au démarrage : ignorée
        while True:
            try:
                sig = cmd_sig()
                if sig == seen or sig is None:
                    raise FileNotFoundError
                seen = sig
                with open(CMD) as f:
                    cmd = f.read().strip()
                if cmd == "pair":
                    self.client.open_pairing_window()
                    log.info("Fenêtre d'appairage ouverte : lancer l'appairage depuis Music Assistant")
                elif cmd == "cancel":
                    self.client.close_pairing_window()
                    await self.client.cancel_pairing()
                    self.pair_code = None
            except OSError:
                pass
            c = self.client
            info = c.server_info
            st = {
                "t": time.time(), "version": VERSION, "name": self.name, "client_id": c.identity.peer_id,
                "port": self.port, "unpaired": self.unpaired,
                "connected": bool(c.connected), "server": info.name if info and c.connected else None,
                "activities": [a.value for a in c.activities] if c.connected else [],
                "synced": bool(c.connected and c.is_time_synchronized()),
                "streaming": self.capture is not None, "since": self.stream_since,
                "format": list(self.fmt) if self.capture is not None else None,
                "signal": self.signal.value, "signal_db": self.signal_db,
                "pairing_window": c.pairing_window_open, "pairing_code": self.pair_code,
                "error": self.last_error, **self.stats,
            }
            try:
                write_atomic(STATUS, json.dumps(st))
            except OSError:
                pass
            await asyncio.sleep(1.0)


class _Udp(asyncio.DatagramProtocol):
    def __init__(self, bridge):
        self.bridge = bridge

    def datagram_received(self, data, addr):
        self.bridge.on_packet(data)


async def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("aiosendspin").setLevel(logging.INFO)
    bridge = Bridge(read_kv(CONF))
    task = asyncio.ensure_future(bridge.run())
    loop = asyncio.get_running_loop()
    for s in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(s, task.cancel)
    try:
        await task
    except asyncio.CancelledError:
        pass
    log.info("Arrêt de la passerelle Sendspin")


if __name__ == "__main__":
    asyncio.run(main())
