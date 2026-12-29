/* Essai du flux VBAN quand le réseau change : le vrai programme (inclus ici), un faux moteur dans un autre processus,
 * et un réseau simulé par de faux connect() et send(). Comme sous Linux, une prise ouverte reste liée à l'adresse du
 * Pi du moment : l'adresse changée, elle ne marche plus jamais. Sans droits, sans carte son, rien n'est envoyé :
 *   gcc -O2 -Wall -o test_vban vban/test_vban.c -lm -pthread && ./test_vban */
#define _GNU_SOURCE
#include <pthread.h>
#include <stdatomic.h>
#include <sys/socket.h>
#include <sys/types.h>
#include <sys/wait.h>

static int fake_connect(int fd, const struct sockaddr *a, socklen_t n);
static ssize_t fake_send(int fd, const void *p, size_t n, int flags);
#define connect fake_connect
#define send    fake_send
#define main    vban_main
#include "audiopitx_vban.c"
#undef connect
#undef send
#undef main

#define BUS    "/tmp/test_audiopitx_vban_bus"
#define STATUS "/tmp/test_audiopitx_vban.json"

static atomic_int up = 1, addr = 1;          /* réseau présent ; adresse actuelle du Pi */
static atomic_int refuse;                    /* récepteur arrêté : ECONNREFUSED */
static atomic_int sock_addr, opened;         /* adresse liée à la prise ouverte ; nombre d'ouvertures */
static atomic_ulong sent, failed;

static int fake_connect(int fd, const struct sockaddr *a, socklen_t n)
{
    (void)fd; (void)a; (void)n;
    if (!up) {
        errno = ENETUNREACH;
        return -1;
    }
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
    char *args[] = { "audiopitx-vban", "-i", "127.0.0.1", "-s", "essai", "-f", "24I", "-B", BUS, "-S", STATUS, NULL };
    pthread_t t;
    pid_t pid;
    int c;
    unlink(BUS);
    fflush(stdout);
    if ((pid = fork()) == 0)
        writer();
    sleep_ms(100);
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
