/*
 * audiopitx-vban : flux VBAN d'AudioPiTx (Music Assistant, Voicemeeter ou tout récepteur VBAN).
 *
 *   flux audio commun du moteur (/run/audiopitx/audio, audiobus.h) -> 16 ou 24 bits, stéréo ou mono -> VBAN/UDP
 *
 * - Un protocole parmi d'autres : il lit le flux commun à son rythme, comme Sendspin, DLNA, Snapcast, l'écoute
 *   et les plugins. L'arrêter, le redémarrer ou changer sa destination ne coupe ni la capture ni les autres flux.
 * - Réveillé par le moteur à chaque période écrite (futex) : les paquets partent aussitôt, sans retard ajouté.
 * - Tourne sans droits (utilisateur créé par systemd) : il ne fait que lire le flux commun et envoyer de l'UDP.
 * - Réseau saturé (Wi-Fi lent…) : le paquet est abandonné sans attendre. Lecteur rattrapé par le moteur (Pi
 *   très chargé) : il repart au son en cours ; les deux sont comptés.
 * - Adresse du Pi changée (câble débranché, passage au Wi-Fi…) : la prise réseau est rouverte, le flux repart seul.
 * - Moteur redémarré (autre fréquence…) : le nouveau flux commun est repris seul.
 * - Publie son état (compteurs, format, destination) dans /run/audiopitx-vban/status.json, lu par la page web.
 *
 * Compilation : gcc -O2 -Wall -o audiopitx-vban vban/audiopitx_vban.c -lm   (audiobus.h : dossier engine/)
 */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <getopt.h>
#include <netdb.h>
#include <netinet/in.h>
#include <signal.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#include "../engine/audiobus.h"
#include "../engine/watchdog.h"

#define VERSION          "1.1.2"
#define VBAN_HEADER      28
#define VBAN_MAX_PACKET  1464
#define VBAN_MAX_DATA    (VBAN_MAX_PACKET - VBAN_HEADER)
#define VBAN_MAX_SAMPLES 256

static const long SR_LIST[] = {
    6000, 12000, 24000, 48000, 96000, 192000, 384000,
    8000, 16000, 32000, 64000, 128000, 256000, 512000,
    11025, 22050, 44100, 88200, 176400, 352800, 705600
};

static volatile sig_atomic_t running = 1;
static void on_signal(int s) { (void)s; running = 0; }

static void logmsg(const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    vfprintf(stderr, fmt, ap);
    va_end(ap);
    fputc('\n', stderr);
}

static void sleep_ms(long ms)
{
    struct timespec ts = { ms / 1000, (ms % 1000) * 1000000L };
    nanosleep(&ts, NULL);
}

static int write_atomic(const char *path, const char *txt, size_t len)
{
    char tmp[512];
    int fd;
    ssize_t w;
    snprintf(tmp, sizeof tmp, "%s.tmp", path);
    unlink(tmp);
    if ((fd = open(tmp, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0644)) < 0)
        return -1;
    w = write(fd, txt, len);
    if (close(fd) != 0 || w != (ssize_t)len) {
        unlink(tmp);
        return -1;
    }
    return rename(tmp, path);
}

/* Destination : nom ou adresse IPv4, cherchée de nouveau toutes les 5 s tant qu'elle est introuvable (réseau pas
 * encore prêt au démarrage, nom inconnu…) ; le flux commun continue d'être lu pendant ce temps. */
static int dest_open(const char *ip, const char *port, int *logged, struct sockaddr_in *cur)
{
    struct addrinfo hints, *ai;
    int c, sock;
    memset(&hints, 0, sizeof hints);
    hints.ai_family = AF_INET;
    hints.ai_socktype = SOCK_DGRAM;
    if ((c = getaddrinfo(ip, port, &hints, &ai)) != 0) {
        if (!*logged)
            logmsg("Destination %s:%s introuvable : %s (nouvel essai toutes les 5 s)", ip, port, gai_strerror(c));
        *logged = 1;
        return -1;
    }
    sock = socket(ai->ai_family, ai->ai_socktype | SOCK_CLOEXEC, ai->ai_protocol);
    if (sock < 0 || connect(sock, ai->ai_addr, ai->ai_addrlen) < 0) {
        if (!*logged)
            logmsg("Socket UDP vers %s:%s : %s (nouvel essai toutes les 5 s)", ip, port, strerror(errno));
        *logged = 1;
        if (sock >= 0)
            close(sock);
        sock = -1;
    } else {
        if (*logged)
            logmsg("Destination %s:%s trouvée : envoi en cours", ip, port);
        *logged = 0;
        if (ai->ai_addrlen == sizeof *cur)
            memcpy(cur, ai->ai_addr, sizeof *cur);
    }
    freeaddrinfo(ai);
    return sock;
}

/* Destination donnée par un nom : le nom est cherché de nouveau toutes les DNS_EVERY_NS, car le récepteur peut changer
 * d'adresse (bail DHCP) ; les paquets partaient sinon sans fin vers l'ancienne, l'état restant « running ». La
 * recherche peut durer des secondes (mDNS) : elle est faite par un processus à part, qui rend l'adresse par un
 * tube ; l'envoi du son ne l'attend jamais. Renvoie le côté lecture du tube, ou -1. */
static int64_t dns_every_ns = 30000000000LL;

static int resolve_start(const char *ip, const char *port)
{
    int p[2];
    pid_t pid;
    if (pipe2(p, O_CLOEXEC | O_NONBLOCK) < 0)
        return -1;
    if ((pid = fork()) < 0) {
        close(p[0]);
        close(p[1]);
        return -1;
    }
    if (pid == 0) {
        struct addrinfo hints, *ai;
        signal(SIGALRM, SIG_DFL);
        alarm(20);                                   /* recherche sans fin : le processus s'arrête seul */
        memset(&hints, 0, sizeof hints);
        hints.ai_family = AF_INET;
        hints.ai_socktype = SOCK_DGRAM;
        if (getaddrinfo(ip, port, &hints, &ai) == 0 && ai->ai_addrlen == sizeof(struct sockaddr_in))
            if (write(p[1], ai->ai_addr, sizeof(struct sockaddr_in)) < 0)
                _exit(1);
        _exit(0);
    }
    close(p[1]);
    return p[0];
}

/* Erreurs d'envoi après lesquelles la prise réseau ne remarchera plus : connect() la lie à l'adresse du Pi du
 * moment ; cette adresse disparue (câble débranché, autre réseau Wi-Fi), tous les envois échouent, même une fois le
 * réseau revenu. Les autres erreurs (récepteur arrêté, machine éteinte) passent seules : la prise est gardée. */
static int sock_dead(int e)
{
    return e == ENETUNREACH || e == EINVAL || e == EADDRNOTAVAIL || e == ENETDOWN || e == ENODEV;
}

typedef struct {
    unsigned long packets, send_err, drops, lost, resyncs;   /* drops : réseau saturé ; lost : trames rattrapées */
    unsigned rate;
    int fpp, bits, ch, sock_ok;
    const char *state;
} vstats_t;

static void write_status(const char *path, const vstats_t *s, const char *ip, const char *port, const char *stream)
{
    char buf[768];
    struct timespec ts;
    int n;
    clock_gettime(CLOCK_REALTIME, &ts);
    n = snprintf(buf, sizeof buf,
        "{\"t\":%.3f,\"pid\":%d,\"version\":\"" VERSION "\",\"dest\":\"%s:%s\",\"stream\":\"%s\",\"resolved\":%d,"
        "\"state\":\"%s\",\"rate\":%u,\"bits\":%d,\"ch\":%d,\"fpp\":%d,\"pk\":%lu,\"err\":%lu,\"drop\":%lu,"
        "\"lost\":%lu,\"resyncs\":%lu}\n",
        ts.tv_sec + ts.tv_nsec / 1e9, (int)getpid(), ip, port, stream, s->sock_ok, s->state, s->rate, s->bits, s->ch,
        s->fpp, s->packets, s->send_err, s->drops, s->lost, s->resyncs);
    if (n > 0 && n < (int)sizeof buf)
        write_atomic(path, buf, n);
}

static void usage(void)
{
    printf("audiopitx-vban " VERSION " : flux VBAN d'AudioPiTx (lit le flux audio commun du moteur)\n\n"
           "  -i IP       destination (obligatoire)\n"
           "  -p PORT     port UDP (6980)\n"
           "  -s NOM      nom du flux, 16 caractères max (obligatoire)\n"
           "  -n 1|2      canaux transmis (2)\n"
           "  -f 16I|24I  format transmis (16I)\n"
           "  -B FICHIER  flux audio commun (" BUS_PATH ")\n"
           "  -S FICHIER  état, JSON (/run/audiopitx-vban/status.json)\n");
}

int main(int argc, char **argv)
{
    const char *ip = NULL, *stream = NULL, *port = "6980", *bus_path = BUS_PATH;
    const char *status = "/run/audiopitx-vban/status.json";
    int out_ch = 2, bits = 16, c, sock = -1, dest_logged = 0, have_fmt = 0, frame_bytes;
    uint8_t pkt[VBAN_MAX_PACKET];
    uint32_t nu = 0, pos = 0;
    int64_t next_dns = 0, next_status = 0, next_check = 0, next_name = 0, name_t = 0;
    struct sockaddr_in cur, found;                   /* adresse de la destination : en cours, retrouvée */
    struct in_addr numeric;
    int named, name_fd = -1;
    bus_dither_t dither = { 0 };                     /* sortie en 16 bits : voir bus_to_pcm */
    ino_t bad_ino = 0;                               /* flux commun déjà signalé intransmissible */
    vstats_t st;
    busr_t r;
    struct sigaction sa;

    setvbuf(stderr, NULL, _IOLBF, 0);
    while ((c = getopt(argc, argv, "i:p:s:n:f:B:S:h")) != -1) {
        switch (c) {
        case 'i': ip = optarg; break;
        case 'p': port = optarg; break;
        case 's': stream = optarg; break;
        case 'n': out_ch = atoi(optarg) == 1 ? 1 : 2; break;
        case 'f': bits = !strcmp(optarg, "24I") ? 24 : 16; break;
        case 'B': bus_path = optarg; break;
        case 'S': status = optarg; break;
        default: usage(); return 2;
        }
    }
    if (!ip || !*ip || !stream || !*stream) {
        usage();
        return 2;
    }
    memset(&sa, 0, sizeof sa);
    sa.sa_handler = on_signal;
    sigaction(SIGTERM, &sa, NULL);
    sigaction(SIGINT, &sa, NULL);
    signal(SIGPIPE, SIG_IGN);
    signal(SIGCHLD, SIG_IGN);                        /* recherches du nom : processus finis sans suite */
    wd_init();
    memset(&cur, 0, sizeof cur);
    named = inet_pton(AF_INET, ip, &numeric) != 1;

    memset(&st, 0, sizeof st);
    memset(&r, 0, sizeof r);
    st.bits = bits;
    st.ch = out_ch;
    st.state = "nobus";
    frame_bytes = (bits / 8) * out_ch;
    st.fpp = VBAN_MAX_DATA / frame_bytes;
    if (st.fpp > VBAN_MAX_SAMPLES)
        st.fpp = VBAN_MAX_SAMPLES;
    memset(pkt, 0, sizeof pkt);
    memcpy(pkt, "VBAN", 4);
    pkt[5] = (uint8_t)(st.fpp - 1);
    pkt[6] = (uint8_t)(out_ch - 1);
    pkt[7] = bits == 24 ? 2 : 1;                     /* PCM, entiers 24 ou 16 bits */
    strncpy((char *)pkt + 8, stream, 16);
    logmsg("audiopitx-vban " VERSION " : flux commun %s -> %s:%s « %.16s », %d bits, %d canal(aux), %d trames/paquet",
           bus_path, ip, port, stream, bits, out_ch, st.fpp);

    while (running) {
        int64_t now = bus_now_ns(CLOCK_MONOTONIC);
        bus_snap_t sn;
        uint32_t avail;

        if (sock < 0 && now >= next_dns) {
            sock = dest_open(ip, port, &dest_logged, &cur);
            st.sock_ok = sock >= 0;
            next_dns = now + 5000000000LL;
            next_name = now + dns_every_ns;
        }
        if (named && sock >= 0 && name_fd < 0 && now >= next_name) {
            name_fd = resolve_start(ip, port);
            name_t = now;
            next_name = now + dns_every_ns;
        }
        if (name_fd >= 0) {
            ssize_t n = read(name_fd, &found, sizeof found);
            if (n == (ssize_t)sizeof found) {
                if (sock >= 0 && (found.sin_addr.s_addr != cur.sin_addr.s_addr || found.sin_port != cur.sin_port)) {
                    char txt[INET_ADDRSTRLEN] = "?";
                    inet_ntop(AF_INET, &found.sin_addr, txt, sizeof txt);
                    logmsg("Destination %s : nouvelle adresse %s, envoi redirigé", ip, txt);
                    close(sock);                     /* rouverte aussitôt, à la nouvelle adresse */
                    sock = -1;
                    st.sock_ok = 0;
                    next_dns = now;
                }
                close(name_fd);
                name_fd = -1;
            } else if (n == 0 || (n < 0 && errno != EAGAIN && errno != EINTR) || now - name_t > 25000000000LL) {
                close(name_fd);                      /* nom introuvable pour l'instant : adresse en cours gardée */
                name_fd = -1;
            }
        }
        if (now >= next_status) {
            write_status(status, &st, ip, port, stream);
            next_status = now + 500000000LL;
            wd_ping(now);
        }
        if (!r.h) {                                  /* flux commun absent : moteur arrêté ou en démarrage */
            if (bus_open(&r, bus_path) < 0) {
                st.state = "nobus";
                sleep_ms(200);
                continue;
            }
            have_fmt = 0;
            for (c = 0; c < (int)(sizeof SR_LIST / sizeof SR_LIST[0]); c++)
                if (SR_LIST[c] == (long)r.h->rate) {
                    pkt[4] = (uint8_t)c;            /* protocole audio (0) | fréquence */
                    have_fmt = 1;
                }
            if (!have_fmt || r.h->channels != 2) {
                if (r.ino != bad_ino)
                    logmsg("Flux commun à %u Hz, %u voies : pas transmissible en VBAN", r.h->rate, r.h->channels);
                bad_ino = r.ino;
                bus_unmap(&r);
                st.state = "format";
                sleep_ms(2000);
                continue;
            }
            st.rate = r.h->rate;
            bus_snapshot(r.h, &sn);
            pos = sn.wpos;                           /* départ au son en cours */
            next_check = now + 1000000000LL;
            logmsg("Flux commun ouvert : %u Hz, stéréo, %u bits utiles", r.h->rate, r.h->valid_bits);
        }
        bus_snapshot(r.h, &sn);
        st.state = sn.state == BUS_RUNNING ? "running" : sn.state == BUS_STALL ? "stall" : "stopped";
        if (now >= next_check) {                     /* moteur redémarré (nouveau fichier) ou arrêté */
            next_check = now + 1000000000LL;
            if (bus_replaced(&r, bus_path) || sn.state == BUS_STOPPED || now - sn.hb_ns > 5000000000LL) {
                if (sn.state != BUS_STOPPED && now - sn.hb_ns > 5000000000LL)
                    logmsg("Moteur audio muet depuis 5 s : flux commun rouvert");
                bus_unmap(&r);
                continue;
            }
        }
        avail = sn.wpos - pos;
        if (avail > r.h->capacity - r.h->guard) {    /* rattrapé par le moteur : reprise au son en cours */
            st.lost += avail;
            if (st.resyncs++ % 100 == 0)
                logmsg("Lecture du flux commun en retard (Pi surchargé ?) : %u trames sautées (%lu fois)", avail,
                       st.resyncs);
            pos = sn.wpos;
            avail = 0;
        }
        while (avail >= (uint32_t)st.fpp && running) {
            uint32_t first = bus_rcontig(&r, pos);
            size_t len;
            if (first >= (uint32_t)st.fpp)
                len = bus_to_pcm(bus_rslot(&r, pos), st.fpp, out_ch, bits, pkt + VBAN_HEADER, &dither);
            else {                                   /* paquet à cheval sur la fin de l'anneau */
                len = bus_to_pcm(bus_rslot(&r, pos), first, out_ch, bits, pkt + VBAN_HEADER, &dither);
                len += bus_to_pcm(bus_rslot(&r, pos + first), st.fpp - first, out_ch, bits, pkt + VBAN_HEADER + len,
                                  &dither);
            }
            if (!bus_intact(&r, pos)) {              /* écrasé pendant la copie : abandonné */
                st.lost += st.fpp;
                st.resyncs++;
                bus_snapshot(r.h, &sn);
                pos = sn.wpos;
                break;
            }
            pkt[24] = nu & 0xFF; pkt[25] = (nu >> 8) & 0xFF; pkt[26] = (nu >> 16) & 0xFF; pkt[27] = nu >> 24;
            nu++;
            pos += st.fpp;
            avail -= st.fpp;
            if (sock < 0)
                continue;                            /* destination pas encore trouvée */
            /* Sans attente : réseau saturé, le paquet est abandonné et la lecture continue */
            if (send(sock, pkt, VBAN_HEADER + len, MSG_DONTWAIT) < 0) {
                if (errno == EAGAIN || errno == EWOULDBLOCK || errno == ENOBUFS) {
                    if (st.drops++ % 1000 == 0)
                        logmsg("Réseau saturé : paquets VBAN abandonnés (%lu), le moteur et les autres flux continuent",
                               st.drops);
                } else if (sock_dead(errno)) {
                    st.send_err++;
                    logmsg("Envoi UDP impossible : %s ; destination cherchée de nouveau", strerror(errno));
                    close(sock);
                    sock = -1;
                    st.sock_ok = 0;
                    dest_logged = 1;                 /* le retour sera signalé */
                    next_dns = now + 500000000LL;
                } else if (st.send_err++ % 1000 == 0)
                    logmsg("Envoi UDP impossible (%lu) : %s", st.send_err, strerror(errno));
            } else
                st.packets++;
        }
        /* attente de la prochaine période du moteur (ou 100 ms : état, moteur arrêté) */
        if (bus_futex_wait(&r.h->wpos, sn.wpos, 100) < 0 && errno != EAGAIN && errno != ETIMEDOUT && errno != EINTR)
            sleep_ms(2);                             /* futex refusé : simple sondage */
    }
    unlink(status);                                  /* service arrêté : plus d'état (la page le voit arrêté) */
    logmsg("Arrêt du flux VBAN (%lu paquets envoyés)", st.packets);
    bus_unmap(&r);
    if (sock >= 0)
        close(sock);
    return 0;
}
