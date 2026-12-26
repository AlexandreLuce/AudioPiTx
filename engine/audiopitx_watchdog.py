"""Signe de vie au chien de garde de systemd (bibliothèque standard seule).

Restart=always relance un service qui s'arrête, pas un service figé (verrou jamais rendu, boucle bloquée) : il reste
« actif » sans rien faire. Avec WatchdogSec= dans son service, systemd attend un signe de vie régulier ; sans lui, il
arrête le service et le relance.

    import audiopitx_watchdog as watchdog
    watchdog.ping()                 # dans la boucle dont l'arrêt veut dire « figé », aussi souvent qu'on veut

L'envoi se fait quatre fois par délai au plus. Hors de systemd, ou sans WatchdogSec=, ping() ne fait rien. Au premier
import, l'adresse de systemd est retirée de l'environnement : les programmes lancés par le service ne la voient pas.
Service figé : systemd envoie SIGABRT, et Python écrit au journal où en était chaque fil.
"""
import faulthandler
import os
import socket
import time

__version__ = "1.0.0"

_ADDR = os.environ.pop("NOTIFY_SOCKET", "")
_USEC = os.environ.pop("WATCHDOG_USEC", "")
_PID = os.environ.pop("WATCHDOG_PID", "")

EVERY = 0.0                         # s entre deux envois ; 0 : pas de chien de garde
if _ADDR[:1] in ("/", "@") and _USEC.isdecimal() and _PID in ("", str(os.getpid())):
    EVERY = int(_USEC) / 4e6
if EVERY:
    try:
        faulthandler.enable()
    except (OSError, ValueError, AttributeError, RuntimeError):      # sortie d'erreur sans descripteur
        pass
_next = 0.0


def ping():
    """Signe de vie, sans jamais attendre ni lever d'erreur."""
    global _next
    now = time.monotonic()
    if not EVERY or now < _next:
        return
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
            s.setblocking(False)
            s.sendto(b"WATCHDOG=1", "\0" + _ADDR[1:] if _ADDR[0] == "@" else _ADDR)
        _next = now + EVERY
    except OSError:                 # systemd occupé : nouvel essai vite, bien avant la fin du délai
        _next = now + min(1.0, EVERY)
