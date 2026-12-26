/* Tests du flux audio commun (audiobus.h) : un écrivain (le moteur) et des lecteurs dans d'autres processus.
 * Contenu vérifié trame par trame, réveil par futex, lecteur lent rattrapé, moteur sans horloge puis redémarré
 * (nouveau fichier), arrêt vu par les lecteurs. Sans carte son :
 *   gcc -O2 -Wall -o test_bus engine/test_bus.c && ./test_bus */
#include "audiobus.h"
#include "watchdog.h"
#include <signal.h>
#include <stdlib.h>
#include <sys/wait.h>

#define PATH   "/tmp/test_audiopitx_bus"
#define RATE   96000u
#define PERIOD 256u

static int32_t val(uint32_t pos, int ch)            /* 24 bits utiles, différent pour chaque trame et voie */
{
    return (int32_t)(((pos * 2654435761u) ^ (ch ? 0x5A5A5Au : 0x0F0F0Fu)) << 8);
}

static void sleep_ns(int64_t ns)
{
    struct timespec ts = { (time_t)(ns / 1000000000), (long)(ns % 1000000000) };
    nanosleep(&ts, NULL);
}

/* Écrit pendant secs secondes, au rythme d'une vraie carte ; si stall : 0,5 s sans son au milieu. */
static void write_for(bus_t *b, double secs, int stall)
{
    int64_t t0 = bus_now_ns(CLOCK_MONOTONIC), per = (int64_t)PERIOD * 1000000000 / RATE;
    long k, n = (long)(secs * RATE / PERIOD);
    for (k = 0; k < n; k++) {
        uint32_t w = b->h->wpos, i;
        if (stall && k == n / 2) {
            int j;
            for (j = 0; j < 5; j++) {
                bus_heartbeat(b, BUS_STALL);
                sleep_ns(100000000);
            }
            bus_discontinuity(b);
            t0 += 500000000;
        }
        for (i = 0; i < PERIOD; i++) {
            int32_t *s = bus_slot(b, w + i);
            s[0] = val(w + i, 0);
            s[1] = val(w + i, 1);
        }
        bus_publish(b, PERIOD, bus_now_ns(CLOCK_MONOTONIC));
        sleep_ns(t0 + (k + 1) * per - bus_now_ns(CLOCK_MONOTONIC));
    }
}

/* Lecteur : 0 si tout est juste. slow : s'endort 3,5 s une fois (doit être rattrapé et le voir). */
static int reader(int slow, const char *name)
{
    busr_t r;
    bus_snap_t sn;
    uint32_t pos = 0;
    unsigned long frames = 0, bad = 0, wakes = 0, overruns = 0, reopens = 0, discs = 0;
    int64_t worst = 0, t_start = bus_now_ns(CLOCK_MONOTONIC), lat_sum = 0, lat_n = 0;
    uint32_t last_disc = 0;
    int slept = 0, opened = 0, saw_stall = 0;

    memset(&r, 0, sizeof r);
    while (bus_now_ns(CLOCK_MONOTONIC) - t_start < 30000000000LL) {
        if (!r.h) {
            if (bus_open(&r, PATH) < 0) {
                sleep_ns(10000000);
                continue;
            }
            bus_snapshot(r.h, &sn);
            if (sn.state == BUS_STOPPED) {          /* ancien fichier en cours d'arrêt */
                bus_unmap(&r);
                sleep_ns(10000000);
                continue;
            }
            pos = sn.wpos;
            last_disc = sn.disc;
            reopens += opened;
            opened = 1;
        }
        bus_snapshot(r.h, &sn);
        if (sn.state == BUS_STALL)
            saw_stall = 1;
        if (sn.disc != last_disc) {
            discs++;
            last_disc = sn.disc;
        }
        if (sn.state == BUS_STOPPED || bus_replaced(&r, PATH)) {
            bus_unmap(&r);
            if (reopens >= 1)
                break;                               /* second arrêt : fin du test */
            continue;
        }
        if (sn.wpos - pos > r.h->capacity - r.h->guard) {
            overruns++;
            pos = sn.wpos;
        }
        if (sn.wpos != pos) {
            int64_t lat = bus_now_ns(CLOCK_MONOTONIC) - sn.t_ns;
            if (lat > worst) worst = lat;
            lat_sum += lat;
            lat_n++;
        }
        while (pos != sn.wpos) {
            uint32_t n = sn.wpos - pos, c = bus_rcontig(&r, pos), i;
            int32_t tmp[2 * 512];
            if (n > 512) n = 512;
            if (n > c) n = c;
            memcpy(tmp, bus_rslot(&r, pos), n * 2 * sizeof(int32_t));
            if (!bus_intact(&r, pos)) {
                overruns++;
                break;
            }
            for (i = 0; i < n; i++)
                if (tmp[2 * i] != val(pos + i, 0) || tmp[2 * i + 1] != val(pos + i, 1))
                    bad++;
            pos += n;
            frames += n;
        }
        if (slow && !slept && frames > RATE) {
            slept = 1;
            sleep_ns(3500000000LL);
            continue;
        }
        if (bus_futex_wait(&r.h->wpos, sn.wpos, 200) == 0)
            wakes++;
    }
    printf("%-14s %8lu trames, %lu fausses, %lu réveils, %lu rattrapages, %lu réouverture(s), %lu discontinuité(s), "
           "sans horloge vu : %s, retard moyen %.2f ms, pire %.2f ms\n", name, frames, bad, wakes, overruns, reopens,
           discs, saw_stall ? "oui" : "non", lat_n ? lat_sum / 1e6 / lat_n : 0.0, worst / 1e6);
    return !(bad == 0 && frames > (slow ? 4 : 8) * RATE && reopens == 1 && discs >= 1 && (slow || saw_stall)
             && (slow ? overruns >= 1 : overruns == 0) && wakes > 1000);
}

/* Signe de vie au chien de garde de systemd (watchdog.h), reçu par une fausse adresse NOTIFY_SOCKET. Nombre de fautes. */
static int test_watchdog(void)
{
    static const char *const names[] = { "/tmp/test_audiopitx_notify", "@test_audiopitx_notify" };
    int fails = 0, k;
    wd_ping(1);                                      /* hors de systemd : sans effet */
    fails += wd.every != 0;
    for (k = 0; k < 2; k++) {                        /* adresse ordinaire, puis abstraite */
        struct sockaddr_un a;
        char buf[64];
        size_t n = strlen(names[k]);
        int s = socket(AF_UNIX, SOCK_DGRAM | SOCK_NONBLOCK, 0), got = 0, i;
        memset(&a, 0, sizeof a);
        a.sun_family = AF_UNIX;
        memcpy(a.sun_path, names[k], n);
        unlink(names[k]);
        if (k)
            a.sun_path[0] = 0;
        if (bind(s, (struct sockaddr *)&a, (socklen_t)(offsetof(struct sockaddr_un, sun_path) + n + !k)) < 0)
            return 1;
        setenv("NOTIFY_SOCKET", names[k], 1);
        setenv("WATCHDOG_USEC", "4000000", 1);
        setenv("WATCHDOG_PID", "1", 1);              /* pour un autre programme : sans effet */
        wd.every = wd.next = 0;
        wd_init();
        fails += wd.every != 0;
        unsetenv("WATCHDOG_PID");
        wd_init();
        for (i = 0; i <= 40; i++)                    /* 4 s, dix appels par seconde : un envoi par seconde */
            wd_ping(1000000000 + (int64_t)i * 100000000);
        while ((i = (int)recv(s, buf, sizeof buf, 0)) > 0) {
            got++;
            fails += i != 10 || memcmp(buf, "WATCHDOG=1", 10);
        }
        fails += got != 5;
        close(s);
        unlink(names[k]);
        wd_ping(100000000000);                       /* plus personne au bout : ni attente, ni arrêt */
        fails += wd.next != 101000000000;
        close(wd.fd);
    }
    printf("chien de garde : %s\n", fails ? "ÉCHEC" : "OK");
    return fails;
}

int main(void)
{
    pid_t fast, slow;
    int st1, st2, fails = test_watchdog();
    bus_t b;

    fflush(stdout);                                  /* avant fork() : pas de texte écrit trois fois */
    unlink(PATH);
    if ((fast = fork()) == 0)
        return reader(0, "lecteur");
    if ((slow = fork()) == 0)
        return reader(1, "lecteur lent");
    sleep_ns(100000000);
    if (bus_create(&b, PATH, RATE, 2) < 0) {
        perror("bus_create");
        return 1;
    }
    {
        struct stat s;
        stat(PATH, &s);
        printf("flux commun : %ld octets, droits %o\n", (long)s.st_size, s.st_mode & 0777);
        fails += s.st_size != BUS_HDR + (off_t)BUS_FRAMES * 2 * 4 || (s.st_mode & 0777) != 0644;
    }
    write_for(&b, 6.0, 1);                           /* 6 s, dont 0,5 s sans horloge */
    bus_close(&b);                                   /* moteur redémarré : autre fichier */
    sleep_ns(300000000);
    if (bus_create(&b, PATH, RATE, 2) < 0)
        return 1;
    write_for(&b, 2.5, 0);
    bus_close(&b);
    waitpid(fast, &st1, 0);
    waitpid(slow, &st2, 0);
    fails += !WIFEXITED(st1) || WEXITSTATUS(st1);
    fails += !WIFEXITED(st2) || WEXITSTATUS(st2);
    {   /* fichier retiré à l'arrêt, en-tête refusé s'il n'est pas un flux commun */
        busr_t r;
        FILE *f;
        fails += access(PATH, F_OK) == 0;
        f = fopen(PATH, "w");
        fputs("pas un flux", f);
        fclose(f);
        fails += bus_open(&r, PATH) == 0;
        unlink(PATH);
    }
    {   /* moteur tué net au milieu d'une mise à jour : verrou impair, le lecteur doit rendre la main */
        bus_t w;
        busr_t r;
        bus_snap_t sn;
        int64_t t;
        if (bus_create(&w, PATH, RATE, 2) < 0 || bus_open(&r, PATH) < 0)
            return 1;
        bus_publish(&w, 100, bus_now_ns(CLOCK_MONOTONIC));
        w.h->seq++;
        alarm(10);                                   /* boucle sans fin : test tué, donc en échec */
        t = bus_now_ns(CLOCK_MONOTONIC);
        bus_snapshot(r.h, &sn);
        t = bus_now_ns(CLOCK_MONOTONIC) - t;
        alarm(0);
        printf("verrou resté impair : état %u rendu en %.0f ms\n", sn.state, t / 1e6);
        fails += sn.state != BUS_STOPPED || sn.wpos != 100 || t > 2000000000LL;
        bus_unmap(&r);
        bus_close(&w);
    }
    printf("\n%s\n", fails ? "*** ÉCHECS ***" : "Tous les tests passent.");
    return fails != 0;
}
