"""Discord : diffuse l'entrée ligne (après l'égaliseur) dans un salon vocal Discord, par un bot.

Exemple de plugin AudioPiTx avec dépendances Python (requirements.txt) : copie du flux audio (ap.Audio)
convertie en 48 kHz / 16 bits / stéréo, encodée en Opus et chiffrée (DAVE) par discord.py.

Chaîne : paquets VBAN (~2,5 ms) → conversion (audioop) → tampon de 60 à 200 ms → discord.py, qui lit une trame
de 20 ms toutes les 20 ms. Les horloges de la carte son et du Pi ne sont pas tout à fait égales : le tampon
absorbe l'écart et se recale (une coupure brève) quand il est trop plein ou vide, au plus toutes les dizaines
de minutes.
"""
import asyncio, audioop, logging, re, signal, threading, time

import discord

import audiopitx_plugin as ap

TOKEN = (ap.setting("TOKEN", "") or "").strip()
CHANNEL = ap.setting("CHANNEL", "") or ""
MODE = ap.setting("MODE", "always")
THRESHOLD = ap.setting("THRESHOLD_DB", -50.0, float)
SILENCE_LEAVE = ap.setting("SILENCE_LEAVE", 120.0, float)
PAUSE_SILENT = ap.setting("PAUSE_SILENT", True, bool)
BITRATE = ap.setting("BITRATE", 0, int)
COMPLEXITY = max(0, min(10, ap.setting("COMPLEXITY", 10, int)))

PAUSE_AFTER = 2.0                   # s sous le seuil avant de se taire
KICK_WAIT = 60.0                    # s avant de revenir si quelqu'un a sorti le bot du salon
RATE = 48000                        # format imposé par Discord : 48 kHz, 16 bits, stéréo, trames de 20 ms
FRAME = RATE // 50 * 4              # 3840 octets
SILENCE = bytes(FRAME)
TARGET = FRAME * 3                  # 60 ms de réserve avant de jouer
MAX = FRAME * 10                    # 200 ms : au-delà, retour à TARGET
OPUS_SET_COMPLEXITY = 4010

ids = re.findall(r"\d{15,21}", CHANNEL)     # identifiant seul, ou dernier nombre d'un lien de salon
CHANNEL_ID = int(ids[-1]) if ids else None


class Stream(discord.AudioSource):
    """Source lue par discord.py ; alimentée par le fil audio (feed), vidée par trames de 20 ms (read)."""

    def __init__(self):
        self.lock = threading.Lock()
        self.buf = bytearray()
        self.active = False         # conversion seulement quand le bot est dans le salon
        self.filling = True         # tampon en cours de remplissage : silence
        self.holding = False        # bot muet (silence) : tampon gardé à jour sans compter de recalage
        self.fmt = None             # (fréquence, bits, canaux) reçus
        self.ratecv = None          # état du rééchantillonneur
        self.underruns = self.trims = 0
        self.warned = False

    def feed(self, pkt):
        fmt = (pkt.rate, pkt.bits, pkt.ch)
        if fmt != self.fmt:
            self.fmt, self.ratecv = fmt, None
        if not self.active:
            return
        if pkt.ch not in (1, 2):
            if not self.warned:
                ap.log(f"{pkt.ch} canaux reçus : seuls la mono et la stéréo sont diffusées")
                self.warned = True
            return
        pcm = audioop.lin2lin(pkt.pcm, 3, 2) if pkt.bits == 24 else pkt.pcm
        if pkt.ch == 1:
            pcm = audioop.tostereo(pcm, 2, 1, 1)
        if pkt.rate != RATE:
            # Au-dessus de 48 kHz, moyenne de deux échantillons avant de réduire (limite le repliement)
            weights = (1, 1) if pkt.rate > RATE else (1, 0)
            pcm, self.ratecv = audioop.ratecv(pcm, 2, 2, pkt.rate, RATE, self.ratecv, *weights)
        with self.lock:
            self.buf += pcm
            if len(self.buf) > MAX:
                del self.buf[:len(self.buf) - TARGET]
                if not self.holding:
                    self.trims += 1

    def read(self):
        with self.lock:
            if self.filling:
                if len(self.buf) < TARGET:
                    return SILENCE
                self.filling = False
            if len(self.buf) < FRAME:
                self.filling = True
                self.underruns += 1
                return SILENCE
            out = bytes(self.buf[:FRAME])
            del self.buf[:FRAME]
            return out

    def hold(self):
        self.holding = True

    def resync(self):
        """Après une pause : ne garder que les 60 derniers ms (le début du son, sans retard accumulé)."""
        with self.lock:
            self.holding = False
            if len(self.buf) > TARGET:
                del self.buf[:len(self.buf) - TARGET]
            self.filling = len(self.buf) < TARGET

    def start(self):
        with self.lock:
            self.buf.clear()
            self.filling = True
            self.holding = False
            self.active = True

    def stop(self):
        with self.lock:
            self.active = False
            self.buf.clear()

    def buffered_ms(self):
        return len(self.buf) * 1000 // (RATE * 4)

    def is_opus(self):
        return False

    def cleanup(self):              # appelé par discord.py à la fin de la lecture : la source resservira
        pass


STREAM = Stream()


def audio_loop():
    """Copie du flux demandée à l'émetteur seulement quand le bot est dans le salon (sinon rien à lire :
    recevoir 400 paquets par seconde pour rien coûterait 8 % d'un cœur du Pi 2)."""
    while not ap.stopping.is_set():
        if not STREAM.active:
            ap.stopping.wait(0.1)
            continue
        with ap.Audio(timeout=0.5) as audio:
            while STREAM.active and not ap.stopping.is_set():
                pkt = audio.read()
                if pkt is not None:
                    try:
                        STREAM.feed(pkt)
                    except audioop.error as e:
                        ap.log("Paquet non converti :", e)


# ---------------------------------------------------------------- bot

class Bot(discord.Client):
    def __init__(self):
        intents = discord.Intents.none()
        intents.guilds = True           # salons du serveur
        intents.voice_states = True     # connexion vocale et auditeurs présents
        super().__init__(intents=intents)
        self.ctl = None

    async def setup_hook(self):
        self.ctl = asyncio.create_task(control(self))

    async def on_ready(self):
        ap.log(f"Connecté à Discord : {self.user} (serveurs : {', '.join(g.name for g in self.guilds) or 'aucun'})")

    async def close(self):
        if self.ctl:
            self.ctl.cancel()
        await super().close()


class Ctl:
    """État de la commande du salon (boucle control)."""
    wanted = False                  # mode à la demande : bouton « Rejoindre » pressé
    last_loud = None
    retry_at = 0.0
    fails = 0
    ours = False                    # le bot est entré dans le salon et n'en est pas sorti de lui-même
    note = ""
    error = ""
    bitrate = 0


async def join(client, c):
    try:
        ch = client.get_channel(CHANNEL_ID) or await client.fetch_channel(CHANNEL_ID)
    except (discord.NotFound, discord.Forbidden):
        raise RuntimeError("salon introuvable : identifiant juste ? bot invité sur le serveur ?") from None
    if not isinstance(ch, (discord.VoiceChannel, discord.StageChannel)):
        raise RuntimeError(f"« {getattr(ch, 'name', ch)} » n'est pas un salon vocal")
    perms = ch.permissions_for(ch.guild.me)
    if not (perms.connect and perms.speak):
        raise RuntimeError(f"permissions « Se connecter » et « Parler » manquantes dans « {ch.name} »")
    vc = await ch.connect(timeout=20, reconnect=True, self_deaf=True)
    if isinstance(ch, discord.StageChannel):
        try:
            await ch.guild.me.edit(suppress=False)
        except discord.HTTPException:
            c.note = "salon de conférence : donner la parole au bot"
    c.bitrate = max(16, min(512, BITRATE or ch.bitrate // 1000))
    ap.log(f"Dans « {ch.name} » ({ch.guild.name}), Opus {c.bitrate} kbit/s")
    play(vc, c)


def play(vc, c):
    STREAM.start()
    # « lowdelay » : Opus en mode CELT seul, adapté à la musique et 3 fois moins coûteux que « audio »
    # (Pi 2, complexité 10 : 12 % d'un cœur au lieu de 38 %) ; tout client Discord le décode
    vc.play(STREAM, application="lowdelay", bitrate=c.bitrate, signal_type="music",
            after=lambda e: e and ap.log("Lecture interrompue :", repr(e)))
    try:                            # discord.py ne règle pas la complexité (laissée à celle de libopus)
        discord.opus._lib.opus_encoder_ctl(vc.encoder._state, OPUS_SET_COMPLEXITY, COMPLEXITY)
    except Exception as e:
        ap.log("Complexité Opus non réglée :", repr(e))


async def leave(vc, c, why):
    c.ours = False
    STREAM.stop()
    try:
        await vc.disconnect()
    except Exception as e:
        ap.log("Départ du salon :", repr(e))
    ap.log(f"Salon quitté ({why})")


async def control(client):
    c = Ctl()
    await client.wait_until_ready()
    shown = 0.0
    while True:
        # 20 fois par seconde dans le salon (reprise rapide après un silence), 4 fois sinon (Pi 2 : 2 % au repos)
        await asyncio.sleep(0.05 if client.voice_clients else 0.25)
        try:
            now = time.monotonic()
            db = ap.peak_db()
            if db >= THRESHOLD:
                c.last_loud = now
            quiet_for = now - c.last_loud if c.last_loud is not None else float("inf")
            act = ap.command()
            if act in ("join", "leave"):
                if MODE == "manual":
                    c.wanted = act == "join"
                    c.retry_at = c.fails = 0
                else:
                    c.note = "boutons actifs en mode « à la demande » seulement"
            want = {"always": True, "signal": quiet_for < SILENCE_LEAVE, "manual": c.wanted}.get(MODE, True)

            vc = client.voice_clients[0] if client.voice_clients else None
            if vc is None and c.ours:           # sorti du salon par quelqu'un d'autre
                c.ours = False
                STREAM.stop()
                c.retry_at = now + KICK_WAIT
                c.error = f"sorti du salon par un membre : retour dans {KICK_WAIT:.0f} s"
                ap.log(c.error)
            if want and vc is None and now >= c.retry_at:
                try:
                    c.ours = True
                    await join(client, c)
                    c.fails, c.error = 0, ""
                except Exception as e:
                    c.ours = False
                    c.fails += 1
                    wait = min(300, 5 * 2 ** min(c.fails, 6))
                    c.retry_at = time.monotonic() + wait
                    c.error = f"{e or type(e).__name__} (nouvel essai dans {wait} s)"
                    ap.log("Entrée dans le salon impossible :", c.error)
                    for v in client.voice_clients:
                        await v.disconnect(force=True)
                vc = client.voice_clients[0] if client.voice_clients else None
            elif not want and vc is not None:
                await leave(vc, c, "silence" if MODE == "signal" else "bouton")
                vc = None

            if vc is not None and vc.is_connected():
                if PAUSE_SILENT and quiet_for > PAUSE_AFTER:
                    if vc.is_playing():
                        STREAM.hold()
                        vc.pause()
                elif vc.is_paused():
                    STREAM.resync()
                    vc.resume()
                elif not vc.is_playing():       # lecture arrêtée sur une erreur : on relance
                    play(vc, c)

            if now - shown >= 1 or act:
                shown = now
                publish(client, vc, c, db)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            ap.log("Erreur :", repr(e))
            await asyncio.sleep(1)


def encryption(vc):
    """Chiffrement de la voix : DAVE (de bout en bout, négocié par Discord) ou transport seul."""
    try:
        conn = vc._connection                       # attributs internes de discord.py 2.7
        ver = conn.dave_protocol_version
        if conn.can_encrypt:
            code = vc.voice_privacy_code
            if code:                                # affiché par groupes de 5 chiffres, comme dans Discord
                code = " ".join(code[i:i + 5] for i in range(0, len(code), 5))
            return f"DAVE v{ver}, de bout en bout" + (f" (code {code})" if code else "")
        if ver:
            return f"DAVE v{ver} en cours d'établissement"
        return "transport seulement (DAVE non demandé par Discord)"
    except AttributeError:
        return "inconnu"


def publish(client, vc, c, db):
    items = {}
    lv = ap.level()
    if lv is None:
        items["Son reçu"] = "émetteur arrêté"
    elif lv.get("stall"):
        items["Son reçu"] = "pas de signal I2S"
    else:
        try:
            items["Son reçu"] = f"{lv['rate'] / 1000:g} kHz · {lv['bits']} bits · {lv['ch']} canaux · {db:.0f} dBFS"
        except (KeyError, TypeError):
            items["Son reçu"] = f"{db:.0f} dBFS"
    if vc is not None and vc.channel is not None:
        ch = vc.channel
        items["Salon"] = f"{ch.name} ({ch.guild.name})"
        items["Auditeurs"] = sum(1 for m in ch.members if not m.bot)
        items["Opus"] = f"{c.bitrate} kbit/s · complexité {COMPLEXITY}"
        lat = vc.average_latency
        if lat < 10:
            items["Latence réseau"] = f"{lat * 1000:.0f} ms"
        items["Tampon"] = (f"{STREAM.buffered_ms()} ms · recalages : {STREAM.underruns} manque(s), "
                           f"{STREAM.trims} trop-plein(s)")
        items["Chiffrement"] = encryption(vc)
    if c.error:
        items["Erreur"] = c.error
    if c.note:
        items["Remarque"] = c.note
    if vc is not None and not vc.is_connected():
        ap.status("Connexion au salon vocal…", None, **items)
    elif vc is not None and vc.is_paused():
        ap.status("Dans le salon · silence (bot muet)", True, **items)
    elif vc is not None:
        ap.status("Diffusion dans le salon", True, **items)
    elif c.error:
        ap.status("Hors du salon", False, **items)
    elif MODE == "signal":
        ap.status("Connecté à Discord · en attente du son", None, **items)
    elif MODE == "manual":
        ap.status("Connecté à Discord · hors du salon (bouton « Rejoindre »)", None, **items)
    else:
        ap.status("Connecté à Discord", None, **items)


# ---------------------------------------------------------------- démarrage

async def pause(stop, seconds):
    try:
        await asyncio.wait_for(stop.wait(), seconds)
    except asyncio.TimeoutError:
        pass


async def run():
    stop = asyncio.Event()
    current = {}

    def on_term():
        ap.stopping.set()
        stop.set()
        cl = current.get("client")
        if cl and not cl.is_closed():
            current["closing"] = asyncio.ensure_future(cl.close())   # gardée : sinon effaçable avant la fin ; quitte le salon proprement

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, on_term)

    delay = 5
    while not stop.is_set():
        client = current["client"] = Bot()
        try:
            async with client:
                await client.start(TOKEN)
            delay = 5
        except discord.LoginFailure:
            ap.log("Jeton du bot refusé par Discord")
            while not stop.is_set():
                ap.status("Jeton du bot refusé : le vérifier dans les réglages", False)
                await pause(stop, 10)
            break
        except Exception as e:                  # réseau absent au démarrage, Discord injoignable…
            ap.log("Connexion à Discord impossible :", repr(e))
        STREAM.stop()
        if stop.is_set():
            break
        ap.status(f"Discord injoignable : nouvel essai dans {delay} s", False)
        await pause(stop, delay)
        delay = min(delay * 2, 120)


def wait_forever(text):
    """Réglage ou installation incomplète : l'afficher jusqu'à l'arrêt (redémarrage après « Appliquer »)."""
    ap.log(text)
    ap.status(text, False)
    while not ap.stopping.wait(10):
        ap.status(text, False)


def main():
    logging.basicConfig(level=logging.WARNING, format="%(name)s : %(message)s")
    if not discord.opus.is_loaded():
        for name in ("libopus.so.0", "opus"):
            try:
                discord.opus.load_opus(name)
                break
            except OSError:
                pass
    if not discord.opus.is_loaded():
        return wait_forever("Bibliothèque Opus absente : sudo apt install libopus0")
    try:
        __import__("davey")         # chiffrement DAVE, utilisé par discord.py
    except ImportError:
        return wait_forever("Module davey absent : réinstaller le plugin (chiffrement vocal DAVE)")
    if not TOKEN:
        return wait_forever("Jeton du bot à saisir dans les réglages")
    if CHANNEL_ID is None:
        return wait_forever("Identifiant du salon vocal à saisir dans les réglages")
    ap.log(f"Salon {CHANNEL_ID}, mode {MODE}, seuil {THRESHOLD:g} dBFS, Opus "
           f"{BITRATE or 'débit du salon'}{' kbit/s' if BITRATE else ''}, complexité {COMPLEXITY}")
    threading.Thread(target=audio_loop, daemon=True).start()
    asyncio.run(run())


if __name__ == "__main__":
    main()
