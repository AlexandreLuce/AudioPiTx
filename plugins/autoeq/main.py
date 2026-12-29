"""Égaliseur automatique : « Régler maintenant » écoute le son, mesure son équilibre sur les 10 bandes, le compare à une
courbe visée et règle une fois l'égaliseur 10 bandes. Ensuite, le plugin n'y touche plus.

Le plugin entend le son après les traitements : l'effet des deux égaliseurs est retiré de la mesure, par leur courbe
exacte. Recommencer sur le même son donne donc le même réglage, et l'égaliseur paramétrique, réglé à la main, garde
son effet. Le niveau perçu reste le même ; si les crêtes de l'extrait écouté devaient saturer, tout baisse ensemble.
Rien n'est calculé en dehors des écoutes."""
import json, math, os, time
import numpy as np
import audiopitx_plugin as ap

F = np.array([31.5, 63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000])      # bandes du moteur (GEQ_F), Q de 1,41 (GEQ_Q)
Q = 1.41
NAMES = ("31", "63", "125", "250", "500", "1k", "2k", "4k", "8k", "16k")
KEYS = tuple(f"geq_{i}" for i in range(1, 11))
# Courbes visées : niveau de chaque octave (dB), seule la forme compte. Neutre : moyenne des disques du commerce
# (Pestana, Ma et Reiss, « Spectral Characteristics of Popular Commercial Recordings 1950-2010 », AES 135, figures 2 et 5,
# décennies récentes). Voix : parole normale (ANSI S3.5), grave et extrême aigu estimés. Les autres : neutre retouchée.
NEUTRAL = np.array([-9, 0, 0, -3, -4.5, -7, -8.5, -11, -15, -23.0])
TARGETS = {"neutral": ("Neutre", NEUTRAL),
           "warm": ("Chaleureuse", NEUTRAL + [1.5, 2, 2, 1, 0, 0, -1, -1.5, -2, -2]),
           "party": ("Soirée", NEUTRAL + [3, 3.5, 2, 0, -1, -1, 0, 1, 1.5, 1.5]),
           "voice": ("Voix", np.array([-35, -25, -10, -2.5, 0, -6, -11, -16, -21, -29.0]))}
LOUD = 10 ** (np.array([-7.8, -2.7, -0.8, -0.2, 0, 0.7, 2.6, 4, 4, 4]) / 10)      # sonie : pondération K (BS.1770)
EMPTY_DB = 20           # bande plus de 20 dB sous la courbe visée : rien à y remonter que du bruit
CEIL_DB = -1.0          # crête à ne pas dépasser après réglage
STATE = os.path.join(ap.STATE_DIR, "autoeq.json")


class Stop(Exception):
    """Mesure arrêtée ou impossible : message pour la carte. act : action demandée entre-temps, à faire ensuite."""

    def __init__(self, msg, act=None):
        super().__init__(msg)
        self.act = act


# ---------------------------------------------------------------- courbe des égaliseurs

def biquad(f, kind, f0, db, q):
    """Réponse complexe d'une bande : filtre analogique que le moteur suit jusqu'à 20 kHz (design_eq)."""
    a, s = 10 ** (db / 40), 1j * np.asarray(f, float) / f0
    if kind == "peak":
        return (s * s + s * a / q + 1) / (s * s + s / (a * q) + 1)
    r = math.sqrt(a) / q
    low, high = s * s + s * r + a, a * s * s + s * r + 1
    return a * (low / high if kind == "low" else high / low)


def geq_h(f, gains, rate):
    h = np.ones(len(f), complex)
    for f0, g in zip(F, gains):
        if g and f0 <= rate * 0.45:                 # comme le moteur : bande trop haute pour la fréquence, ignorée
            h *= biquad(f, "peak", f0, g, Q)
    return h


def peq_h(f, eq):
    h = np.ones(len(f), complex)
    if not eq.get("eq_on", 1) or eq.get("bypass"):
        return h
    for i in range(1, 5):
        g = eq.get(f"b{i}_gain", 0)
        if g and not eq.get(f"b{i}_byp"):
            kind = {1: "low", 4: "high"}.get(i, "peak") if eq.get(f"b{i}_shelf") else "peak"
            h *= biquad(f, kind, eq[f"b{i}_freq"], g, eq[f"b{i}_q"])
    return h


def geq_now(eq):
    """Gains du 10 bandes qui agissent sur le son."""
    on = eq.get("geq_on") and not eq.get("geq_bypass")
    return [float(eq.get(k, 0)) if on else 0.0 for k in KEYS]


# ---------------------------------------------------------------- mesure

class Spectrum:
    """Énergie moyenne du son par petits groupes de fréquences, silences exclus ; le son mesuré est gardé pour prévoir les
    crêtes après réglage (16 bits : 8 Mo pour 20 s à 96 kHz)."""

    def __init__(self, rate, threshold):
        self.rate, self.threshold = rate, 10 ** (threshold / 10)
        self.n = n = 2 ** round(math.log2(rate * 0.17))         # 0,17 s : 6 Hz de résolution, assez pour l'octave de 31 Hz
        self.hop = n // 2
        df = rate / n
        edges = np.unique(np.round(np.geomspace(20 / df, min(20000, rate * 0.47) / df, 160)).astype(int))
        self.at, self.end = edges[:-1], edges[-1]
        self.f = (edges[:-1] + edges[1:] - 1) / 2 * df
        self.width = np.log2((edges[1:] - 0.5) / (edges[:-1] - 0.5))                    # largeur en octaves
        self.band = np.abs(np.log2(self.f[:, None] / F)).argmin(1)
        self.window = np.hanning(n + 1)[:n].astype(np.float32)
        self.power, self.blocks = np.zeros(len(self.f)), 0
        self.buf, self.sound, self.was = [], [], False
        self.lim = 0.0                              # plus forte réduction du limiteur de sortie pendant l'écoute (dB)

    @property
    def secs(self):
        return self.blocks * self.hop / self.rate

    def cut(self):
        """Son perdu : ce qui attend ne se suit plus."""
        self.buf, self.was = [], False

    def feed(self, pcm, ch):
        """pcm : flux commun tel quel (entiers 32 bits entrelacés)."""
        self.buf.append(np.frombuffer(pcm, "<i4").reshape(-1, ch)[:, :2].T.astype(np.float32) / 2 ** 31)
        if sum(b.shape[1] for b in self.buf) < self.n:
            return
        x = np.concatenate(self.buf, axis=1)
        while x.shape[1] >= self.n:
            self.block(x[:, :self.n])
            x = x[:, self.hop:]
        self.buf = [x]

    def block(self, x):
        x0 = x - x.mean(axis=1, keepdims=True)
        loud = float((x0 * x0).mean()) >= self.threshold
        if loud or self.was:                        # fin du dernier bloc fort comprise
            self.sound.append((x[:, :self.hop] * 32767).astype(np.int16))
        self.was = loud
        if loud:
            X = np.fft.rfft(x0 * self.window, axis=1)[:, :self.end]
            self.power += np.add.reduceat((X.real ** 2 + X.imag ** 2).sum(0), self.at)
            self.blocks += 1

    def source(self, eq):
        """Énergie par groupe, effet des deux égaliseurs retiré."""
        h = geq_h(self.f, geq_now(eq), self.rate) * peq_h(self.f, eq)
        return self.power / np.abs(h) ** 2

    def peak_db(self, old, new, only=None):
        """Crête du son écouté si le 10 bandes passait des gains old aux gains new : (dBFS, passages les plus forts).
        Le limiteur de sortie baisse toutes les bandes ensemble : l'équilibre mesuré reste juste, mais il cache les crêtes ;
        ce qu'il a retenu est ajouté. only : ces passages seulement. Convolution par morceaux de 8 demi-blocs, dont les 2 premiers amorcent les filtres."""
        size = 8 * self.hop
        f = np.fft.rfftfreq(size, 1 / self.rate)
        f[0] = 1e-3
        h = geq_h(f, new, self.rate) / geq_h(f, old, self.rate)
        peaks = []
        for i in range(0, len(self.sound), 6) if only is None else only:
            part = self.sound[max(0, i - 2):i + 6]
            x = np.zeros((part[0].shape[0], size), np.float32)
            at = size - self.hop * (6 + min(i, 2))              # début du son : silence avant ; fin : silence après
            x[:, at:at + self.hop * len(part)] = np.concatenate(part, axis=1)
            y = np.fft.irfft(np.fft.rfft(x, axis=1) * h, axis=1)[:, 2 * self.hop:]
            peaks.append((float(np.abs(y).max()) / 32767, i))
        peaks.sort(reverse=True)
        return 20 * math.log10(peaks[0][0] + 1e-9) + self.lim, [i for _, i in peaks[:4]]


# ---------------------------------------------------------------- calcul du réglage

def levels(sp, power):
    """Niveau de chaque octave (dB) ; -inf pour une bande que la fréquence d'échantillonnage ne porte pas."""
    e = np.bincount(sp.band, power, 10) / np.maximum(np.bincount(sp.band, sp.width, 10), 1e-9)
    e[F > sp.rate * 0.45] = 0
    return 10 * np.log10(np.maximum(e, 1e-30))


def correction(lv, target, strength, limit):
    """Correction voulue par bande (dB) : écart à la courbe visée, à la force demandée, bornée, sonie inchangée."""
    d = np.asarray(target, float) - lv
    use = lv > -200
    for _ in range(2):                              # médiane : une bande vide ne décale pas les autres
        d = d - np.median(d[use])
        use = use & (d <= EMPTY_DB)
    e = 10 ** (lv / 10) * LOUD * use
    lo, hi = -40.0, 40.0
    for _ in range(50):
        s = (lo + hi) / 2
        if (e * 10 ** (np.clip(d * strength + s, -limit, limit) / 10)).sum() > e.sum():
            hi = s
        else:
            lo = s
    return np.where(use, np.clip(d * strength + lo, -limit, limit), 0.0), use


def solve(sp, power, want, use, limit):
    """Gains des 10 curseurs qui donnent la correction voulue, le recouvrement des bandes voisines compris."""
    g, base = np.array(want), levels(sp, power)
    for _ in range(40):
        got = levels(sp, power * np.abs(geq_h(sp.f, g, sp.rate)) ** 2) - base
        g = np.where(use, np.clip(g + 0.7 * (want - got), -12, limit), np.minimum(want, 0))
    return np.round(g, 1) + 0.0


def compute(sp, eq, target, strength, limit):
    """(gains des 10 bandes, baisse d'ensemble appliquée pour ne pas saturer, en dB)."""
    power, old = sp.source(eq), geq_now(eq)
    want, use = correction(levels(sp, power), target, strength, limit)
    drop, top = 0.0, None
    for _ in range(6):
        g = solve(sp, power, want - drop, use, limit)
        peak, top = sp.peak_db(old, g, top)         # tout le son la première fois, puis ses passages les plus forts
        over = peak - CEIL_DB
        if over <= 0.1:
            break
        drop += over
    return [float(x) for x in g], drop


# ---------------------------------------------------------------- écoute

def blocker(eq):
    """Traitement en service qui fausserait la mesure, ou None. Mixage en service : un effet ne compte que si l'entrée son
    y passe (départ ouvert, ou filtre en série sur elle)."""
    mix = eq.get("mix_on") and not eq.get("mix_bypass", 1)
    sent = lambda *fx: not mix or any(eq.get(f"mix_in_{e}", 0) > 0 for e in fx)
    flt = eq.get("mix_flt_pos") == 1 if mix and eq.get("mix_flt_pos") else sent("flt")
    if flt and eq.get("flt_on") and not (eq.get("flt_bypass", 1) and eq.get("flt2_bypass", 1)):
        return "Mesure impossible : filtre résonant en service (le mettre en bypass)"
    if sent("echo", "rev") and eq.get("fx_on") and not eq.get("fx_bypass", 1):
        return "Mesure impossible : écho ou réverbération en service (mettre en bypass)"
    if sent("dly") and eq.get("dly_on") and not eq.get("dly_bypass", 1):
        return "Mesure impossible : délai analogique en service (le mettre en bypass)"
    if eq.get("sir_gate") or eq.get("sir_act"):
        return "Mesure impossible : la sirène sonne"
    if eq.get("eq_on", 1) and not eq.get("bypass") and any(eq.get(f"b{i}_kill") and not eq.get(f"b{i}_byp") for i in range(1, 5)):
        return "Mesure impossible : une bande de l'égaliseur paramétrique est coupée (kill)"
    return None


def signature(eq):
    """Réglages qui changent l'équilibre du son : s'ils bougent pendant l'écoute, la mesure ne vaut plus rien."""
    return {k: v for k, v in eq.items() if k.startswith(("geq_", "b1_", "b2_", "b3_", "b4_", "ria_")) or k in ("bypass", "eq_on")}


def listen(secs, threshold, show):
    """Écoute secs secondes de son (silences non comptés) ; (Spectrum, réglages du son pendant l'écoute)."""
    eq = ap.api("GET", "/api/eq")
    why = blocker(eq)
    if why:
        raise Stop(why)
    sp, sig, start, seen, skip = None, None, time.monotonic(), 0.0, 0.3       # 0,3 s : fin d'une transition en cours
    with ap.Audio(timeout=0.5, bits=32, block_ms=50) as audio:
        for pkt in audio:
            if ap.stopping.is_set():
                raise Stop("Mesure arrêtée")
            act = ap.command()
            if act and act not in ("run", "learn"):
                raise Stop("Mesure arrêtée", act)
            now = time.monotonic()
            if now - seen >= 0.5:
                seen, lv = now, ap.level()
                if lv and isinstance(lv.get("eq"), dict):
                    why = blocker(lv["eq"])
                    if why:
                        raise Stop(why)
                    sig = sig or signature(lv["eq"])
                    if signature(lv["eq"]) != sig:
                        raise Stop("Mesure arrêtée : un réglage du son a changé pendant l'écoute")
                if sp and lv:                       # moteur 2.11 ou plus : réduction du limiteur, en dB
                    sp.lim = max(sp.lim, float(lv.get("lim") or 0))
                show(sp.secs if sp else 0.0, pkt is not None)
            if now - start > 3 * secs + 15:
                raise Stop("Pas assez de son : lancer la musique, puis recommencer")
            if pkt is None:
                continue
            if skip > 0:
                skip -= pkt.frames / pkt.rate
                continue
            if sp is None or sp.rate != pkt.rate:
                sp = Spectrum(pkt.rate, threshold)
            elif pkt.lost:
                sp.cut()
            sp.feed(pkt.pcm, pkt.ch)
            if sp.secs >= secs:
                return sp, eq


# ---------------------------------------------------------------- plugin

def load():
    """{"before": réglage d'avant le dernier changement, "reference": 10 niveaux}, ou None pour ce qui manque ou est abîmé."""
    out = {"before": None, "reference": None}
    try:
        with open(STATE, encoding="utf-8") as f:
            d = json.load(f)
        num = lambda v, n: isinstance(v, list) and len(v) == n and all(     # noqa: E731
            isinstance(x, (int, float)) and math.isfinite(x) for x in v)
        out.update({k: d[k] for k, n in (("before", 11), ("reference", 10)) if num(d.get(k), n)})
    except (OSError, ValueError, AttributeError):
        pass
    return out


def save(st):
    tmp = STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f)
    os.replace(tmp, STATE)


def state_of(eq):
    return [float(eq.get(k, 0)) for k in KEYS] + [int(bool(eq.get("geq_bypass")))]


class Plugin:
    def __init__(self):
        self.st = load()
        name = ap.setting("TARGET", "neutral")
        self.target = name if name in TARGETS or name == "reference" else "neutral"
        self.secs = max(1.0, ap.setting("DURATION", 20, float))
        self.strength = min(1.0, max(0.1, ap.setting("STRENGTH", 75, float) / 100))
        self.limit = min(12.0, max(1.0, ap.setting("LIMIT_DB", 6, float)))
        self.threshold = ap.setting("THRESHOLD_DB", -50, float)
        self.msg, self.ok = "Prêt : lancer la musique, puis « Régler maintenant »", True
        self.last, self.now = "", None              # now : réglage du son que la page vient de renvoyer

    def curve(self):
        return "Disque de référence" if self.target == "reference" else TARGETS[self.target][0]

    def show(self, text=None, ok=True, eq=None, busy=False):
        eq = ap.eq() if eq is None else eq
        used = [f"{n} {g:+g}" for n, k in zip(NAMES, KEYS) if (g := round(float(eq.get(k, 0)), 1))]
        items = {"Courbe visée": self.curve(), "Bandes": ", ".join(used) if used else "toutes à 0 dB"}
        if self.last:
            items["Dernier réglage"] = self.last
        ap.status(self.msg if text is None else text, self.ok if text is None else ok,
                  data={"busy": busy, "target": self.target, "reference": self.st["reference"] is not None}, **items)

    def progress(self, secs, sound):
        if not sound:
            self.show("Moteur audio arrêté, ou pas de signal de la carte", False, busy=True)
        elif secs <= 0:
            self.show("En attente du son…", None, busy=True)
        else:
            self.show(f"Écoute en cours : {min(99, int(100 * secs / self.secs))} %", True, busy=True)

    def apply(self, values, eq):
        """Pose un réglage complet du 10 bandes et garde celui d'avant."""
        self.st["before"] = state_of(eq)
        save(self.st)
        self.now = ap.set_eq(**dict(zip(KEYS, values)), geq_bypass=int(values[10]))

    def run(self):
        if self.target == "reference":
            target = self.st["reference"]
            if target is None:
                raise Stop("Aucune référence : lancer un disque de référence, puis « Mémoriser la référence »")
        else:
            target = TARGETS[self.target][1]
        sp, eq = listen(self.secs, self.threshold, self.progress)
        self.show("Calcul du réglage…", True, busy=True)
        gains, drop = compute(sp, eq, target, self.strength, self.limit)
        self.apply(gains + [0], eq)
        self.last = time.strftime("%H:%M")
        self.msg = f"Réglé, avec {drop:.1f} dB de moins pour ne pas saturer".replace(".", ",") if drop >= 0.5 else "Réglé"
        ap.log(f"Réglé ({self.curve()}) : " + ", ".join(f"{n} {g:+g}" for n, g in zip(NAMES, gains)) + f" dB ; baisse {drop:.1f} dB")

    def learn(self):
        sp, eq = listen(self.secs, self.threshold, self.progress)
        lv = levels(sp, sp.source(eq))
        self.st["reference"] = [round(float(x), 2) for x in np.maximum(lv - lv.max(), -80)]
        save(self.st)
        self.msg = "Référence mémorisée"
        ap.log("Référence mémorisée (dB par octave) :", self.st["reference"])

    def swap(self):
        if self.st["before"] is None:
            raise Stop("Aucun réglage d'avant à remettre")
        self.apply(self.st["before"], ap.api("GET", "/api/eq"))
        self.msg = "Réglage d'avant remis (recommencer pour revenir)"

    def do(self, act):
        """Fait une action, et celle qui l'aurait interrompue (« cancel » n'a rien d'autre à faire qu'interrompre)."""
        todo = {"run": self.run, "learn": self.learn, "swap": self.swap}
        while act in todo:
            fn, act, self.ok = todo[act], None, True
            try:
                fn()
            except Stop as e:
                self.msg, self.ok, act = str(e), None if str(e) == "Mesure arrêtée" else False, e.act
            except ap.ApiError as e:
                self.msg, self.ok = f"Page web injoignable : {e}", False
            except OSError as e:
                self.msg, self.ok = f"Réglage non enregistré : {e}", False

    def main(self):
        last = 0.0
        while not ap.stopping.is_set():
            act = ap.command()
            if act:
                self.do(act)
                last = 0.0
            if time.monotonic() - last >= 2:
                last = time.monotonic()
                try:
                    now, self.now = self.now, None
                    self.show(eq=now)
                except ap.ApiError as e:
                    ap.status(f"Page web injoignable : {e}", False)
            ap.stopping.wait(0.2)


if __name__ == "__main__":
    Plugin().main()
