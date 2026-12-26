#!/usr/bin/env python3
"""Santé du flux VBAN (web/audiopitx_web.py), sans matériel : un flux sain ne donne jamais d'alerte, un vrai manque de
paquets en donne une. Un faux service VBAN publie son compteur toutes les 0,5 s, comme le vrai ; la page le lit à son
propre rythme. Heures simulées : aucun délai réel.  Usage : python3 tools/test_sante.py"""
import os, random, sys
from collections import deque

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.dont_write_bytecode = True
for d in ("engine", "web"):
    sys.path.insert(0, os.path.join(ROOT, d))
import audiopitx_web as web  # noqa: E402

EXP = round(96000 / 239, 1)                     # 96 kHz, 24 bits stéréo : 401,7 paquets/s
BAD = 0


def check(name, ok, detail=""):
    global BAD
    BAD += not ok
    print(("OK     " if ok else "ÉCHEC  ") + name + ("" if ok else f" : {str(detail)[:400]}"))


def published(now, rate=EXP, **k):
    """Relevé publié par le service à l'instant now : le dernier multiple de 0,5 s (plus un réveil du moteur)."""
    t = int(now / 0.5) * 0.5 + 0.0027
    return {"t": 1e9 + t, "pid": 10, "state": "running", "resolved": 1, "pk": int(t * rate), **k}


def health(pps, span, **em):
    """Alertes du flux VBAN pour ce débit."""
    web._health.clear()
    st = {"service": {"ActiveState": "active"}, "conf": {}, "pps": pps, "pps_span_s": span,
          "emitter": {"vban": 1, "expected_pps": EXP, "resolved": 1, **em}}
    return next(f for f in web.flow_health(st)["flows"] if f["id"] == "vban")["issues"]


def play(times, rate=EXP):
    """Relevés de la page aux instants donnés : (débits mesurés, nombre d'alertes)."""
    s, out, alerts = deque(), [], 0
    for now in times:
        pps, span = web.vban_pps(published(now, rate), now, s)
        if pps is not None:
            out.append(pps)
        alerts += bool(health(pps, span))
    return out, alerts


rnd = random.Random(1)
for name, step in (("toutes les 2,1 s (relevé du Pi 3)", lambda: 2.1), ("toutes les 2 s", lambda: 2.0),
                   ("chaque seconde", lambda: 1.0), ("irrégulière, deux pages ouvertes", lambda: rnd.uniform(0.05, 3)),
                   ("avec des pauses du réseau", lambda: rnd.choice((2.1, 2.1, 9.2)))):
    now, times = 100.0, []
    for _ in range(600):
        times.append(now)
        now += step()
    v, alerts = play(times)
    check(f"flux sain, lecture {name} : aucune alerte", len(v) > 500 and not alerts, f"{alerts} alertes, {min(v)} à {max(v)}")
    check("… débit juste à 1 % près", all(abs(x - EXP) < EXP * 0.01 for x in v), (min(v), max(v)))
v, alerts = play([100 + 2.1 * i for i in range(100)], EXP * 0.95)
check("5 % de paquets en moins : alerte à chaque mesure", alerts == len(v) >= 95, (alerts, len(v)))

s = deque()
for i in range(5):
    r = web.vban_pps(published(100 + 2 * i), 100 + 2 * i, s)
check("service redémarré (autre PID) : mesure reprise de zéro",
      r[0] and web.vban_pps(published(112, pid=11), 112, s) == (None, None))
r = web.vban_pps(published(114, pid=11), 114, s)
check("… puis juste", abs(r[0] - EXP) < 4, r)
late = published(116, pid=11)
late["t"] += 3600
check("horloge du Pi remise à l'heure : mesure reprise de zéro", web.vban_pps(late, 116, s) == (None, None))
check("moteur absent ou destination introuvable : pas de débit",
      web.vban_pps(published(118, state="nobus"), 118, s) == (None, None)
      and web.vban_pps(published(118, resolved=0), 118, s) == (None, None) and not s)
check("service arrêté : pas de débit", web.vban_pps(None, 120, s) == (None, None))
check("destination introuvable : signalée, une seule fois", health(None, None, resolved=0) == ["destination introuvable"])

s = deque()
web.vban_pps(published(100), 100, s)
old = published(700)                             # page fermée dix minutes, moteur redémarré entre-temps
old["pk"] = int(old["pk"] * 0.9)
r = web.vban_pps(old, 700, s)
check("page rouverte après dix minutes : moyenne donnée, pas d'alerte", r[0] and r[1] > 30 and not health(*r), r)
nxt = published(702)
nxt["pk"] = old["pk"] + int(2 * EXP)
r = web.vban_pps(nxt, 702, s)
check("… et débit récent dès le relevé suivant", r[1] == 2.0 and abs(r[0] - EXP) < 2, r)

clock, now = web.time.monotonic, [5000.0]
web.time.monotonic = lambda: now[0]


def snap(status, step=2.0):
    """Alertes du flux Snapcast, service en marche, relevé step secondes après le précédent."""
    now[0] += step
    st = {"service": {"ActiveState": "active"}, "conf": {}, "emitter": {"vban": 1, "resolved": 1},
          "snapcast": {"conf": {"SNAPCAST_ENABLED": "1"}, "service": "active", "status": status}}
    return next(f for f in web.flow_health(st)["flows"] if f["id"] == "snapcast")["issues"]


web._health.clear()
UP, mute = {"t": 1.0}, ["état non publié depuis plus de 15 s"]
check("flux qui démarre (état pas encore publié) : pas d'alerte", not any(snap(None) for _ in range(7)))
check("flux en marche mais figé : signalé après 15 s", [snap(None) for _ in range(3)][-1] == mute)
check("… et plus rien dès qu'il publie de nouveau", snap(UP) == [] and snap(None) == [])
check("page rouverte après dix minutes : pas d'alerte sur ce qu'elle n'a pas vu", snap(None, 600) == [])
web.time.monotonic = clock

print("Santé du flux VBAN : " + (f"{BAD} échec(s)" if BAD else "tout est bon"))
sys.exit(1 if BAD else 0)
