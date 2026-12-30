#!/usr/bin/env python3
"""Passerelle Sendspin : AudioPiTx devient une entrée ligne de Music Assistant.

Le service joue le rôle Sendspin « source » (source@v1) avec aiosendspin, la bibliothèque de
Music Assistant :
- il s'annonce en mDNS (_sendspin._tcp, port 8928) ; Music Assistant s'y connecte et liste
  l'entrée parmi ses sources (« Live Input ») ;
- quand Music Assistant demande le flux (commande « start »), il lit le flux audio commun du moteur
  (/run/audiopitx/audio, après le gain et les égaliseurs), à son rythme comme les autres protocoles, et
  l'envoie en PCM 24 bits stéréo, par blocs de 20 ms horodatés à l'heure de leur capture ;
- il signale la présence d'un signal d'après les vumètres du moteur (démarrage automatique possible dans
  Music Assistant) ;
- il publie son état dans /dev/shm/audiopitx-sendspin.json et lit les demandes d'appairage de la
  page web dans /run/audiopitx/sendspin-cmd (écrit par root, lu sans être effacé).
"""
import asyncio
import json
import logging
import os
import re
import signal
import time
from pathlib import Path

from aiohttp import web
from aiosendspin.client import ClientListener, PairingSupport, SendspinClient
from aiosendspin.models.core import DeviceInfo
from aiosendspin.models.player import SupportedAudioFormat
from aiosendspin.models.types import AudioCodec, Roles, SignalState
from aiosendspin.noise import FileClientPairingStore, Identity, b64url_decode, b64url_encode

import audiopitx_bus as apbus
import audiopitx_watchdog as watchdog

VERSION = "1.2.4"
CONF = os.environ.get("AUDIOPITX_SENDSPIN_CONF", "/etc/default/audiopitx-sendspin")
EMITTER_CONF = os.environ.get("AUDIOPITX_CONF", "/etc/default/audiopitx-emitter")
STATE_DIR = Path(os.environ.get("STATE_DIRECTORY", "/var/lib/audiopitx-sendspin"))
BUS_PATH = os.environ.get("AUDIOPITX_BUS", apbus.PATH)   # flux audio commun écrit par le moteur audio
SHM = os.environ.get("AUDIOPITX_SHM", "/dev/shm")
LEVEL = os.path.join(SHM, "audiopitx-level")         # niveaux et format publiés par le moteur audio
STATUS = os.path.join(SHM, "audiopitx-sendspin.json")   # état, lu par la page web
# Demandes de la page web (appairage) : fichier écrit par root dans /run/audiopitx ; le service, sans droits, le
# lit sans pouvoir l'effacer : une demande est un fichier nouveau (autre inode ou autre date)
CMD = os.path.join(os.environ.get("AUDIOPITX_RUN", "/run/audiopitx"), "sendspin-cmd")


def cmd_sig():
    try:
        st = os.stat(CMD)
        return st.st_ino, st.st_mtime_ns
    except OSError:
        return None

CHUNK_MS = 20                   # durée des blocs envoyés (spécification : 5 à 150 ms)
WRONG_MAX = 50                  # flux commun dans un autre format pendant 50 blocs (1 s) : flux Sendspin fermé
SEND_S = 5                      # échange avec le serveur bloqué plus longtemps : abandonné, verrou du flux rendu
SIGNAL_ATTACK_S = 0.5           # signal au-dessus du seuil pendant 0,5 s : « présent »
SIGNAL_RELEASE_S = 5.0          # sous le seuil pendant 5 s : « absent »

log = logging.getLogger("audiopitx-sendspin")


def read_kv(path):
    kv = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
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
        return d if time.time() - d["t"] < 2.5 else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


async def in_time(coro):
    """Échange avec le serveur, SEND_S au plus : une connexion qui n'avance plus (Wi-Fi coupé, serveur figé) garderait
    sinon le verrou du flux, et ni « stop » ni « start » ne passeraient plus."""
    try:
        return await asyncio.wait_for(coro, SEND_S)
    except TimeoutError:
        raise TimeoutError("pas de réponse") from None


def load_identity(path):
    """Identité Noise persistante : sa clé publique est l'identifiant Sendspin de l'appareil."""
    try:
        return Identity.from_private_bytes(b64url_decode(json.loads(path.read_text())["private_key"]))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        identity = Identity.generate()
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"private_key": b64url_encode(identity.private_bytes)}, f)
        log.info("Nouvelle identité Sendspin : %s", identity.peer_id)
        return identity


async def load_pairings(path):
    """Appairages gardés. Fichier abîmé (coupure de courant, carte SD) : mis de côté ; sans cela, la passerelle ne
    démarrait plus jamais. Il faut alors refaire l'appairage."""
    try:
        return await FileClientPairingStore.open(path)
    except (ValueError, KeyError, TypeError, AttributeError) as err:
        log.warning("Appairages illisibles, mis de côté (%s) : à refaire dans Music Assistant", err)
        os.replace(path, f"{path}.abime")
        return await FileClientPairingStore.open(path)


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
        self.wrong = 0                   # blocs de suite dans un autre format que celui du flux ouvert
        self.next_ts = None              # horodatage (horloge client, µs) du prochain échantillon
        self.reader = None               # lecteur du flux commun, ouvert tant que le flux Sendspin l'est
        self.signal = SignalState.ABSENT
        self.above = self.below = 0.0
        self.pair_code = None
        self.stats = {"chunks": 0, "dropped": 0, "resyncs": 0, "mismatch": 0, "starts": 0}
        self.last_error = ""
        self.stream_since = None
        self.jobs = set()                # tâches lancées par _later, gardées jusqu'à leur fin

    # ------------------------------------------------------------ démarrage

    async def run(self):
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        identity = load_identity(STATE_DIR / "identity.json")
        store = await load_pairings(STATE_DIR / "pairing.json")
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
        self.client.add_disconnect_listener(lambda: self._later(self.end_stream("déconnexion")))

        listener = ClientListener(client_id=identity.peer_id, on_connection=self._on_connection,
                                  port=self.port, client_name=self.name)
        await listener.start()
        log.info("Passerelle Sendspin %s : « %s », identifiant %s, port %d, accès sans appairage %s",
                 VERSION, self.name, identity.peer_id, self.port, "autorisé" if self.unpaired else "refusé")
        tasks = [asyncio.create_task(t) for t in (self._reader(), self._feeder(), self._watch_stream(),
                                                   self._watch_signal(), self._status())]
        try:
            await asyncio.gather(*tasks)
        finally:
            unlink(STATUS)
            await self.client.disconnect()
            await listener.stop()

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

    def _later(self, coro):
        """Lance coro sans l'attendre. asyncio ne garde qu'une référence faible : sans cet ensemble, la tâche pouvait
        disparaître avant la fin."""
        t = asyncio.ensure_future(coro)
        self.jobs.add(t)
        t.add_done_callback(self._job_done)

    def _job_done(self, t):
        self.jobs.discard(t)
        if not t.cancelled() and t.exception():
            log.warning("Erreur inattendue : %r", t.exception())

    def _on_command(self, payload):
        src = getattr(payload, "source", None)
        if src is None:
            return
        log.info("Commande source de Music Assistant : %s", src.command)
        if src.command == "start":
            self._later(self.begin_stream())
        elif src.command == "stop":
            self._later(self.end_stream("demandé par le serveur"))

    def _current_format(self):
        """Format du flux commun (24 bits, stéréo) : fréquence annoncée par le moteur, sinon sa configuration."""
        lv = read_level()
        if lv and lv.get("rate"):
            return int(lv["rate"]), 24, int(lv.get("ch", 2))
        c = read_kv(EMITTER_CONF)
        return int(c.get("VBAN_RATE", 48000)), 24, 2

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
                    await in_time(old.stop())
                except Exception as err:
                    log.debug("Fin du flux précédent : %s", err)
            try:
                rate, bits, ch = self._current_format()
                capture = self.client.create_source_capture(
                    SupportedAudioFormat(codec=AudioCodec.PCM, sample_rate=rate, bit_depth=bits, channels=ch))
                await in_time(capture.start())
            except Exception as err:
                self.stream_since = None
                log.warning("Flux Sendspin non démarré : %s", err)
                self.last_error = f"démarrage refusé : {err}"
                return
            self.capture, self.fmt = capture, (rate, bits, ch)
            self.next_ts = None
            self.wrong = 0
            while not self.queue.empty():       # blocs de l'ancien flux
                self.queue.get_nowait()
            self.stream_since = time.time()
            self.stats["starts"] += 1
            self.last_error = ""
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
        """Libère la capture dont aiosendspin a fermé le flux (la lecture du flux commun s'arrête)."""
        async with self.lock:
            if self.capture is not None and not self._stream_open(self.capture):
                self.capture = None
                self.stream_since = None
                log.info("Flux Sendspin fermé par le serveur")

    async def end_stream(self, why):
        async with self.lock:
            capture, self.capture = self.capture, None
            self.stream_since = None
            if capture is None:
                return
            try:
                await in_time(capture.stop())
            except Exception as err:
                log.debug("Fin de flux : %s", err)
            log.info("Flux Sendspin fermé (%s)", why)

    async def _reader(self):
        """Lit le flux commun tant que le flux Sendspin est ouvert : blocs de 20 ms, sans gêner le moteur."""
        secs = CHUNK_MS / 1000
        while True:
            if self.capture is None:
                if self.reader is not None:
                    self.reader.close()
                    self.reader = None
                await asyncio.sleep(0.05)
                continue
            if self.reader is None:
                self.reader = apbus.Reader(BUS_PATH)      # départ au son en cours
            try:
                blk = self.reader.read_nowait(secs=secs)
            except Exception as err:            # flux commun illisible : nouvel essai
                log.warning("Flux audio commun : %s", err)
                self.reader.close()
                self.reader = None
                await asyncio.sleep(1.0)
                continue
            if blk is None:
                await asyncio.sleep(max(0.002, self.reader.wait_hint(secs=secs)))
                continue
            self.on_block(blk)

    def on_block(self, blk):
        """Bloc du flux commun : converti en PCM 24 bits et horodaté (horloge du client Sendspin)."""
        if (blk.rate, 24, blk.channels) != self.fmt:
            self.stats["mismatch"] += 1
            self.wrong += 1
            if self.wrong == 1:
                log.warning("Flux commun à %d Hz/%d voies, différent du flux Sendspin ouvert %s : son ignoré",
                            blk.rate, blk.channels, self.fmt)
            elif self.wrong == WRONG_MAX:
                # Fréquence de la carte changée pendant la lecture. aiosendspin n'accepte qu'une ouverture par
                # « start » du serveur : le flux est fermé (Music Assistant le voit) au lieu de rester ouvert et muet.
                self.last_error = f"fréquence de la source changée ({blk.rate} Hz) : relancer la lecture"
                self._later(self.end_stream("fréquence de la source changée"))
            return
        self.wrong = 0
        dur = blk.frames * 1_000_000 / blk.rate
        # Horloge d'échantillons continue, recalée en douceur sur l'heure de capture donnée par le moteur :
        # gigue de lecture lissée, dérive entre le quartz de l'ADC et l'horloge du Pi suivie. Après un trou (son
        # sauté, capture relancée), recalage immédiat.
        est = self.client.now_us() - (time.monotonic() - blk.t) * 1e6
        if self.next_ts is None or abs(est - self.next_ts) > 100_000 or blk.disc:
            if self.next_ts is not None:
                self.stats["resyncs"] += 1
            self.next_ts = est
        else:
            self.next_ts += (est - self.next_ts) * 0.005
        try:
            self.queue.put_nowait((apbus.to_s24(blk.data), int(self.next_ts)))
        except asyncio.QueueFull:
            self.stats["dropped"] += 1
        self.next_ts += dur

    async def _feeder(self):
        while True:
            pcm, ts = await self.queue.get()
            async with self.lock:
                if self.capture is None:
                    continue
                try:
                    await in_time(self.capture.feed(pcm, ts))
                    self.stats["chunks"] += 1
                except (RuntimeError, ConnectionError, TimeoutError) as err:   # flux fermé par le serveur entre-temps
                    self.stats["dropped"] += 1
                    log.debug("Bloc abandonné : %s", err)
                    if not self._stream_open(self.capture):
                        self.capture = None
                        self.stream_since = None
                        log.info("Flux Sendspin fermé par le serveur")

    async def _watch_stream(self):
        """Vérifie chaque seconde que le flux est toujours ouvert côté aiosendspin."""
        while True:
            await asyncio.sleep(1.0)
            await self._check_stream()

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
                with open(CMD, encoding="utf-8", errors="replace") as f:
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
            except Exception as err:        # refus de la bibliothèque : sans cela, l'état ne serait plus jamais publié
                log.warning("Demande d'appairage sans effet : %s", err)
                self.last_error = f"appairage : {err}"[:200]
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
            watchdog.ping()                 # boucle asyncio en marche
            await asyncio.sleep(1.0)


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
