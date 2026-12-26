/* Signe de vie au chien de garde de systemd (WatchdogSec= du service), pour le moteur audio et le flux VBAN ; même rôle
 * qu'audiopitx_watchdog.py. Restart=always relance un service arrêté, pas un service figé.
 *   wd_init();              au démarrage : lit NOTIFY_SOCKET et WATCHDOG_USEC ; hors de systemd, tout est sans effet
 *   wd_ping(maintenant);    dans la boucle principale : envoi quatre fois par délai au plus, jamais d'attente */
#ifndef AUDIOPITX_WATCHDOG_H
#define AUDIOPITX_WATCHDOG_H
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

static struct {
    int fd;
    int64_t every, next;                             /* ns ; every = 0 : pas de chien de garde */
    struct sockaddr_un to;
    socklen_t len;
} wd = { -1, 0, 0, { 0 }, 0 };

static void wd_init(void)
{
    const char *path = getenv("NOTIFY_SOCKET"), *usec = getenv("WATCHDOG_USEC"), *pid = getenv("WATCHDOG_PID");
    long long us = usec ? atoll(usec) : 0;
    size_t n = path ? strlen(path) : 0;
    if (n < 2 || n >= sizeof wd.to.sun_path || (path[0] != '/' && path[0] != '@') || us < 4 || us > INT64_MAX / 1000
        || (pid && *pid && atol(pid) != (long)getpid()))
        return;
    if ((wd.fd = socket(AF_UNIX, SOCK_DGRAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0)) < 0)
        return;
    wd.to.sun_family = AF_UNIX;
    memcpy(wd.to.sun_path, path, n);
    if (path[0] == '@')
        wd.to.sun_path[0] = 0;                       /* adresse abstraite */
    wd.len = (socklen_t)(offsetof(struct sockaddr_un, sun_path) + n + (path[0] == '/'));
    wd.every = us * 1000 / 4;
}

static void wd_ping(int64_t now_ns)
{
    static const char msg[] = "WATCHDOG=1";
    if (!wd.every || now_ns < wd.next)
        return;
    if (sendto(wd.fd, msg, sizeof msg - 1, MSG_DONTWAIT | MSG_NOSIGNAL, (const struct sockaddr *)&wd.to, wd.len) >= 0)
        wd.next = now_ns + wd.every;
    else                                             /* systemd occupé : nouvel essai vite, bien avant la fin du délai */
        wd.next = now_ns + (wd.every < 1000000000 ? wd.every : 1000000000);
}
#endif
