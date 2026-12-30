/* Essai du flux VBAN quand le réseau change : le vrai programme (inclus ici), un faux moteur dans un autre processus,
 * et un réseau simulé par de faux connect() et send(). Comme sous Linux, une prise ouverte reste liée à l'adresse du
 * Pi du moment : l'adresse changée, elle ne marche plus jamais. Sans droits, sans carte son, rien n'est envoyé :
 *   gcc -O2 -Wall -o test_vban vban/test_vban.c -lm -pthread && ./test_vban */
#define _GNU_SOURCE
#include <netdb.h>
#include <netinet/in.h>
#include <pthread.h>
#include <stdatomic.h>
#include <sys/socket.h>
#include <sys/types.h>
#include <sys/wait.h>

static int fake_connect(int fd, const struct sockaddr *a, socklen_t n);
static ssize_t fake_send(int fd, const void *p, size_t n, int flags);
static int fake_getaddrinfo(const char *node, const char *service, const struct addrinfo *hints, struct addrinfo **res);
static void fake_freeaddrinfo(struct addrinfo *ai);
#define getaddrinfo fake_getaddrinfo
#define freeaddrinfo fake_freeaddrinfo
#define connect fake_connect
#define send    fake_send
#define main    vban_main
#include "audiopitx_vban.c"
#undef getaddrinfo
#undef freeaddrinfo
#undef connect
#undef send
#undef main

#define BUS    "/tmp/test_audiopitx_vban_bus"
#define STATUS "/tmp/test_audiopitx_vban.json"

static atomic_int up = 1, addr = 1;          /* réseau présent ; adresse actuelle du Pi */
static atomic_int refuse;                    /* récepteur arrêté : ECONNREFUSED */
static atomic_int sock_addr, opened;         /* adresse liée à la prise ouverte ; nombre d'ouvertures */
static atomic_ulong sent, failed;
static atomic_int dns = 1, dst;              /* adresse que rend le nom du récepteur ; adresse visée par la prise */

/* Le nom du récepteur rend 192.0.2.<dns> : une box qui lui donne une autre adresse */
static struct addrinfo fake_ai;
static struct sockaddr_in fake_sa;
static int fake_getaddrinfo(const char *node, const char *service, const struct addrinfo *hints, struct addrinfo **res)
{
    (void)node; (void)service; (void)hints;
    memset(&fake_sa, 0, sizeof fake_sa);
    fake_sa.sin_family = AF_INET;
    fake_sa.sin_port = htons(6980);
    fake_sa.sin_addr.s_addr = htonl(0xC0000200u + (unsigned)dns);
    memset(&fake_ai, 0, sizeof fake_ai);
    fake_ai.ai_family = AF_INET;
    fake_ai.ai_socktype = SOCK_DGRAM;
    fake_ai.ai_addr = (struct sockaddr *)&fake_sa;
    fake_ai.ai_addrlen = sizeof fake_sa;
    *res = &fake_ai;
    return 0;
}

static void fake_freeaddrinfo(struct addrinfo *ai) { (void)ai; }

static int fake_connect(int fd, const struct sockaddr *a, socklen_t n)
{
    (void)fd; (void)n;
    if (!up) {
        errno = ENETUNREACH;
        return -1;
    }
    dst = (int)(ntohl(((const struct sockaddr_in *)a)->sin_addr.s_addr) & 0xFF);
    sock_addr = addr;
    opened++;
    return 0;
}

static ssize_t fake_send(int fd, const void *p, size_t n, int flags)
{
    (void)fd; (void)p; (void)flags;
    if (!up || sock_addr != addr || refuse) {
        errno = up && sock_addr == addr ? ECONNREFUSED : ENETUNREACH;
        failed++;
        return -1;
    }
    sent++;
    return (ssize_t)n;
}

static int bad;
static void check(const char *name, int ok)
{
    printf("%-78s %s\n", name, ok ? "OK" : "ÉCHEC");
    fflush(stdout);
    bad += !ok;
}

/* Paquets partis pendant ms millisecondes */
static unsigned long during(long ms)
{
    unsigned long a = sent;
    sleep_ms(ms);
    return sent - a;
}

static void *scenario(void *arg)
{
    unsigned long f;
    int o;
    (void)arg;
    sleep_ms(500);
    check("flux en route", during(500) > 100);
    addr = 2;                                /* câble débranché, Wi-Fi déjà là : autre adresse, réseau présent */
    sleep_ms(1200);
    check("adresse du Pi changée : le flux repart seul", during(500) > 100);
    up = 0;                                  /* plus de réseau du tout */
    sleep_ms(300);
    f = failed;
    sleep_ms(1500);
    check("sans réseau : pas un essai d'envoi par paquet", failed - f < 5);
    addr = 3;
    up = 1;
    sleep_ms(5300);                          /* destination cherchée toutes les 5 s */
    check("réseau revenu avec une autre adresse : le flux repart seul", during(500) > 100);
    o = opened;
    refuse = 1;                              /* récepteur redémarré : la prise reste bonne */
    sleep_ms(500);
    refuse = 0;
    check("récepteur revenu : le flux repart aussitôt", during(300) > 60);
    check("récepteur arrêté : la prise est gardée", opened == o);
    sleep_ms(900);                           /* plusieurs recherches du nom : même adresse, rien ne bouge */
    check("nom du récepteur cherché de nouveau, même adresse : la prise est gardée", opened == o && dst == 1);
    dns = 2;                                 /* le récepteur a changé d'adresse */
    sleep_ms(1200);
    check("récepteur à une nouvelle adresse : l'envoi y est redirigé seul", dst == 2 && during(300) > 60);
    running = 0;
    return NULL;
}

static void writer(void)                     /* faux moteur : 96 kHz, périodes de 256 trames, silence */
{
    bus_t b;
    int64_t t0 = bus_now_ns(CLOCK_MONOTONIC), k;
    if (bus_create(&b, BUS, 96000, 2) < 0)
        _exit(1);
    for (k = 1; k < 30 * 375; k++) {         /* 30 s au plus, si le parent disparaît */
        int64_t w = t0 + k * 256 * 1000000000LL / 96000 - bus_now_ns(CLOCK_MONOTONIC);
        struct timespec ts = { w / 1000000000, w % 1000000000 };
        if (w > 0)
            nanosleep(&ts, NULL);
        bus_publish(&b, 256, bus_now_ns(CLOCK_MONOTONIC));
    }
    _exit(0);
}

int main(void)
{
    char *args[] = { "audiopitx-vban", "-i", "recepteur.test", "-s", "essai", "-f", "24I", "-B", BUS, "-S", STATUS, NULL };
    pthread_t t;
    pid_t pid;
    int c;
    unlink(BUS);
    fflush(stdout);
    if ((pid = fork()) == 0)
        writer();
    sleep_ms(100);
    dns_every_ns = 300000000LL;               /* nom cherché de nouveau toutes les 0,3 s, pour l'essai */
    pthread_create(&t, NULL, scenario, NULL);
    c = vban_main(11, args);
    pthread_join(t, NULL);
    check("arrêt propre", c == 0);
    kill(pid, SIGKILL);
    waitpid(pid, NULL, 0);
    unlink(BUS);
    printf("%s\n", bad ? "ÉCHEC" : "Tout est bon");
    return bad != 0;
}
