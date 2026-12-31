/*
 * Essai de sampler_reader.h (fil de lecture du plugin « Sampler »), sans moteur ni carte son : le fil est créé sans priorité temps réel ni
 * signaux, prend la banque et la séquence, le son sort, tout est rendu à la fin ; sans fil, le sampler est muet. Le même fichier dans
 * AudioPiTx et AudioPiRx. Le son lui-même est essayé dans AP-Plugins (tests/test_sampler.c).
 *
 *   gcc -O2 -Wall -pthread -o test_sampler_reader engine/test_sampler_reader.c -lm && ./test_sampler_reader
 */
#include "sampler_reader.h"

#include <stdlib.h>
#include <time.h>

#define FRAMES 48000
#define SEC    1000000000LL

static int fails;
#define CHECK(ok, ...) do { const int ok_ = (ok); printf("%-6s", ok_ ? "ok" : "ÉCHEC"); printf(__VA_ARGS__); puts(""); fails += !ok_; } while (0)

static smp_t S;
static smp_reader_t R;
static smp_msg_t M;
static char DIR[64];

static int64_t now_ns(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return (int64_t)t.tv_sec * SEC + t.tv_nsec; }

static void put(const char *name, const void *a, size_t n)           /* complet dès qu'il a son nom, comme le plugin */
{
    char tmp[128], path[128];
    FILE *f;
    snprintf(tmp, sizeof tmp, "%s%s.tmp", DIR, name);
    snprintf(path, sizeof path, "%s%s", DIR, name);
    f = fopen(tmp, "wb");
    if (!f || fwrite(a, 1, n, f) != n || fclose(f) || rename(tmp, path)) {
        perror(path);
        exit(2);
    }
}

static void voice(void)
{
    static int fd = -1;
    char path[128];
    M.magic = SMP_MAGIC;
    M.seq++;
    M.beat = now_ns();
    M.tempo = 120;
    M.level = -12;
    M.crc = smp_crc(0, &M, offsetof(smp_msg_t, crc));
    if (fd < 0) {
        put("voice", &M, sizeof M);
        snprintf(path, sizeof path, "%svoice", DIR);
        fd = open(path, O_WRONLY);
    } else if (pwrite(fd, &M, sizeof M, 0) != (ssize_t)sizeof M)     /* ensuite réécrit en place, comme le plugin */
        perror("voice");
}

static int banks(void) { int i, n = 0; for (i = 0; i < 3; i++) n += S.bank[i].f != NULL; return n; }

/* Des périodes de 128 trames, jusqu'à ce que cette banque soit prise (0 : rendue) ; leur nombre, ou -1. */
static int until(uint32_t id, double *o)
{
    const struct timespec ms = { 0, 1000000 };
    int i;
    for (i = 0; i < 5000; i++) {
        const smp_bankf_t *b = S.bank[S.bk].f;
        if (S.seen == M.song && (id ? b && b->id == id : !b))
            return i;
        if (i % 50 == 0)
            voice();
        smp_follow(&R, now_ns());
        smp_render(&S, o, 128);
        nanosleep(&ms, NULL);
    }
    return -1;
}

int main(void)
{
    static smp_songf_t song;
    static double o[4800];
    static char far[300];
    const size_t size = sizeof(smp_bankf_t) + (FRAMES + 5) * 2;
    smp_bankf_t *b = calloc(1, size);
    int16_t *pcm = (int16_t *)(void *)(b + 1);
    struct sched_param sp = { .sched_priority = 1 };
    const struct timespec ms = { 0, 20000000 };
    sigset_t one, old, wait;
    double pk = 0;
    int i, rt, pol = -1, sig = 0;
    static const char *const NAME[3] = { "voice", "song", "bank" };

    if (!b)
        return 2;
    b->magic = SMP_BANK_MAGIC; b->id = 30; b->frames = FRAMES + 5; b->sounds = 1;
    b->snd[0].off = 2; b->snd[0].len = FRAMES;
    for (i = 0; i < FRAMES; i++)
        pcm[i + 2] = (int16_t)lrint(10000 * sin(i * 0.05));
    b->crc = smp_crc(smp_crc(0, b, offsetof(smp_bankf_t, crc)), pcm, (size_t)b->frames * 2);
    song.magic = SMP_SONG_MAGIC; song.id = 5; song.pat = 9; song.len = 384;
    for (i = 0; i < SMP_PADS; i++)
        song.pad[i] = (smp_padf_t){ .loop = SMP_NONE, .vol = 100 };
    song.crc = smp_crc(0, &song, offsetof(smp_songf_t, crc));
    M.song = 5; M.bank = 30; M.pat = 9;

    /* le fil ne peut pas être créé (ici : dossier au nom trop long) */
    memset(far, 'x', sizeof far - 1);
    smp_init(&S, 48000);
    CHECK(smp_start(&R, &S, far) != 0 && !R.on, "fil refusé : l'erreur est rendue");
    o[0] = 7;
    smp_follow(&R, now_ns());
    CHECK(!smp_render(&S, o, 256) && o[0] == 7, "sans fil : muet, tampon intact");
    smp_end(&R);

    snprintf(DIR, sizeof DIR, "/tmp/sampler-reader-%ld/", (long)getpid());
    if (mkdir(DIR, 0700)) {
        perror(DIR);
        return 2;
    }
    put("bank", b, size);
    put("song", &song, sizeof song);
    smp_init(&S, 48000);
    rt = pthread_setschedparam(pthread_self(), SCHED_FIFO, &sp) == 0;                 /* comme un moteur : il faut être root */
    CHECK(smp_start(&R, &S, DIR) == 0 && R.on, "fil créé");
    pthread_getschedparam(R.th, &pol, &sp);
    CHECK(pol == SCHED_OTHER && sp.sched_priority == 0, "sans priorité temps réel (créé depuis un fil temps réel : %s)", rt ? "oui" : "non, il faut être root");
    sp.sched_priority = 0;
    pthread_setschedparam(pthread_self(), SCHED_OTHER, &sp);

    sigemptyset(&one);
    sigaddset(&one, SIGTERM);
    pthread_sigmask(SIG_BLOCK, &one, &old);          /* s'il le recevait, l'essai s'arrêterait là */
    kill(getpid(), SIGTERM);
    nanosleep(&ms, NULL);
    sigpending(&wait);
    CHECK(sigismember(&wait, SIGTERM) == 1, "signal d'arrêt laissé à la boucle audio");
    sigwait(&one, &sig);
    pthread_sigmask(SIG_SETMASK, &old, NULL);

    CHECK((i = until(30, o)) >= 0, "banque et séquence prises, en %d période(s)", i);
    M.hit[M.nhit++ % SMP_HITS] = 0u | 127u << 8;
    voice();
    smp_follow(&R, now_ns());
    i = smp_render(&S, o, 4800);
    for (sig = 0; sig < 4800; sig++)
        pk = fmax(pk, fabs(o[sig]));
    CHECK(i && pk > 0.05 && pk < 0.1, "son joué depuis la banque lue par le fil (crête %.3f)", pk);
    M.bank = 0;
    CHECK(until(0, o) >= 0 && !S.act, "banque rendue à la demande du plugin");
    M.bank = 30;
    CHECK(until(30, o) >= 0, "et reprise");
    smp_end(&R);
    CHECK(!R.on && !banks() && S.fd < 0, "fin : fil arrêté, mémoire et fichier rendus");
    smp_end(&R);
    smp_follow(&R, now_ns());
    CHECK(S.fd < 0, "après la fin : sans effet");

    for (i = 0; i < 3; i++) {
        char path[128];
        snprintf(path, sizeof path, "%s%s", DIR, NAME[i]);
        unlink(path);
    }
    rmdir(DIR);
    free(b);
    printf("%s : %d échec(s)\n", fails ? "À corriger" : "Tout est bon", fails);
    return fails != 0;
}
