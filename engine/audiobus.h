/*
 * audiobus.h : flux audio commun d'AudioPiTx, en mémoire partagée.
 *
 * Le moteur audio (audiopitx-engine) capture la carte ADC, applique le gain et les égaliseurs, et écrit le
 * résultat UNE fois dans un anneau en mémoire (fichier /run/audiopitx/audio, tmpfs). Chaque protocole (VBAN,
 * Sendspin, DLNA, Snapcast, écoute de la page web, plugins) le lit de son côté, à son rythme, et le convertit
 * dans son propre format : un lecteur lent ou arrêté ne gêne ni le moteur ni les autres.
 *
 * Format (petit-boutiste, positions en octets ; même description dans audiopitx_bus.py) :
 *
 *    0  char[8]  "APXBUS1"               32  u32 capacité, en trames (puissance de 2)
 *    8  u32 version (1)                  36  u32 garde : trames que le moteur peut être en train d'écrire
 *   12  u32 taille de l'en-tête (4096)   40  u32 verrou de séquence : impair pendant une mise à jour
 *   16  u32 fréquence, Hz                44  u32 trames écrites depuis la création (modulo 2^32)
 *   20  u32 canaux (2)                   48  i64 CLOCK_MONOTONIC, ns : capture de la dernière trame écrite
 *   24  u32 octets par échantillon (4)   56  i64 CLOCK_MONOTONIC, ns : dernier signe de vie du moteur
 *   28  u32 bits utiles (24)             64  u32 état : 0 arrêté, 1 son reçu, 2 pas d'horloge de la carte
 *                                        68  u32 discontinuités (capture relancée : trou dans le temps)
 *                                        72  u32 position de la dernière discontinuité
 *                                        76  u32 pid du moteur ;  80  i64 CLOCK_REALTIME de la création, ns
 *   4096 : échantillons entrelacés, entiers 32 bits signés (24 bits utiles, octet de poids faible nul) ;
 *          la trame n est à l'emplacement n modulo la capacité.
 *
 * Écriture (moteur seul) : échantillons d'abord, puis, sous le verrou de séquence, position, heure et état ;
 * les lecteurs en attente sont réveillés (futex sur la position). Lecture : position et heure lues tant que le
 * verrou change ; trames [p, position) lues, puis encore valables si position - p <= capacité - garde (sinon le
 * lecteur a été rattrapé : trames perdues pour lui seul, il repart plus loin).
 *
 * Un nouveau fichier (autre inode) est créé à chaque démarrage du moteur : les lecteurs le rouvrent seuls.
 */
#ifndef AUDIOBUS_H
#define AUDIOBUS_H

#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <linux/futex.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

#define BUS_PATH        "/run/audiopitx/audio"
#define BUS_MAGIC       "APXBUS1"
#define BUS_VERSION     1
#define BUS_HDR         4096
#define BUS_FRAMES      (1u << 18)         /* 2,7 s à 96 kHz, 5,9 s à 44,1 kHz ; 2 Mio en stéréo */
#define BUS_GUARD       8192u              /* au moins la plus grande période écrite d'un coup */
#define BUS_VALID_BITS  24

enum { BUS_STOPPED = 0, BUS_RUNNING = 1, BUS_STALL = 2 };

typedef struct {
    char     magic[8];
    uint32_t version, hdr_size, rate, channels, sample_bytes, valid_bits, capacity, guard;
    uint32_t seq;                          /* verrou de séquence */
    uint32_t wpos;                         /* mot du futex */
    int64_t  t_ns, hb_ns;
    uint32_t state, disc, disc_pos, pid;
    int64_t  created_ns;
} bus_hdr_t;

_Static_assert(offsetof(bus_hdr_t, seq) == 40 && offsetof(bus_hdr_t, wpos) == 44, "en-tête du flux commun");
_Static_assert(offsetof(bus_hdr_t, t_ns) == 48 && offsetof(bus_hdr_t, state) == 64, "en-tête du flux commun");
_Static_assert(offsetof(bus_hdr_t, created_ns) == 80 && sizeof(bus_hdr_t) <= BUS_HDR, "en-tête du flux commun");

static inline int64_t bus_now_ns(clockid_t clk)
{
    struct timespec ts;
    clock_gettime(clk, &ts);
    return (int64_t)ts.tv_sec * 1000000000 + ts.tv_nsec;
}

/* futex partagé entre processus (pas FUTEX_PRIVATE) : le moteur réveille, les lecteurs attendent. Sur un système
 * 32 bits à time_t 64 bits (Raspberry Pi OS trixie armhf), l'attente passe par futex_time64. */
static inline void bus_futex_wake(uint32_t *addr)
{
    syscall(__NR_futex, addr, FUTEX_WAKE, INT_MAX, NULL, NULL, 0);
}

static inline long bus_futex_wait(const uint32_t *addr, uint32_t val, long ms)
{
#if defined(__NR_futex_time64) && __SIZEOF_POINTER__ == 4
    {
        struct { int64_t s, ns; } t64 = { ms / 1000, (ms % 1000) * 1000000L };
        long r = syscall(__NR_futex_time64, addr, FUTEX_WAIT, val, &t64, NULL, 0);
        if (r == 0 || errno != ENOSYS)
            return r;
    }
#endif
    {
        struct { long s, ns; } t = { ms / 1000, (ms % 1000) * 1000000L };
        return syscall(__NR_futex, addr, FUTEX_WAIT, val, &t, NULL, 0);
    }
}

/* ------------------------------------------------------------------ Écriture (moteur) */

typedef struct {
    bus_hdr_t *h;
    int32_t   *data;
    size_t     size;
    char       path[256];
} bus_t;

static inline int32_t *bus_slot(bus_t *b, uint32_t pos)
{
    return b->data + (size_t)(pos & (b->h->capacity - 1)) * b->h->channels;
}

/* Trames que l'on peut écrire d'un seul tenant à partir de pos (fin de l'anneau). */
static inline uint32_t bus_contig(const bus_t *b, uint32_t pos)
{
    return b->h->capacity - (pos & (b->h->capacity - 1));
}

/* Champs variables de l'en-tête, sous le verrou de séquence ; n trames de plus, déjà écrites. */
static inline void bus_update(bus_t *b, uint32_t n, int64_t t_ns, uint32_t state, int disc)
{
    bus_hdr_t *h = b->h;
    uint32_t s = h->seq, w = h->wpos;
    __atomic_store_n(&h->seq, s + 1, __ATOMIC_RELAXED);
    __atomic_thread_fence(__ATOMIC_SEQ_CST);       /* échantillons, puis verrou impair, avant les champs */
    if (disc) {
        h->disc++;
        h->disc_pos = w;
    }
    if (n)
        h->t_ns = t_ns;
    h->hb_ns = bus_now_ns(CLOCK_MONOTONIC);
    h->state = state;
    __atomic_store_n(&h->wpos, w + n, __ATOMIC_RELAXED);
    __atomic_thread_fence(__ATOMIC_SEQ_CST);
    __atomic_store_n(&h->seq, s + 2, __ATOMIC_RELAXED);
    if (n || disc)
        bus_futex_wake(&h->wpos);
}

static inline void bus_publish(bus_t *b, uint32_t n, int64_t t_ns) { bus_update(b, n, t_ns, BUS_RUNNING, 0); }
static inline void bus_heartbeat(bus_t *b, uint32_t state) { bus_update(b, 0, 0, state, 0); }
static inline void bus_discontinuity(bus_t *b) { bus_update(b, 0, 0, b->h->state, 1); }

/* Crée le flux (fichier temporaire puis renommé : un lecteur ne voit jamais un en-tête à moitié écrit).
 * Le dossier doit appartenir à root seul (/run/audiopitx) : personne d'autre n'y prépare de lien. */
static inline int bus_create(bus_t *b, const char *path, unsigned rate, unsigned channels)
{
    char tmp[300];
    int fd;
    void *p;
    memset(b, 0, sizeof *b);
    snprintf(b->path, sizeof b->path, "%s", path);
    snprintf(tmp, sizeof tmp, "%s.tmp", path);
    b->size = BUS_HDR + (size_t)BUS_FRAMES * channels * sizeof(int32_t);
    unlink(tmp);
    if ((fd = open(tmp, O_RDWR | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0644)) < 0)
        return -1;
    if (fchmod(fd, 0644) != 0 || ftruncate(fd, (off_t)b->size) != 0
            || (p = mmap(NULL, b->size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0)) == MAP_FAILED) {
        close(fd);
        unlink(tmp);
        return -1;
    }
    close(fd);
    b->h = p;
    b->data = (int32_t *)((char *)p + BUS_HDR);
    memcpy(b->h->magic, BUS_MAGIC, sizeof BUS_MAGIC);
    b->h->version = BUS_VERSION;
    b->h->hdr_size = BUS_HDR;
    b->h->rate = rate;
    b->h->channels = channels;
    b->h->sample_bytes = sizeof(int32_t);
    b->h->valid_bits = BUS_VALID_BITS;
    b->h->capacity = BUS_FRAMES;
    b->h->guard = BUS_GUARD;
    b->h->state = BUS_STALL;
    b->h->pid = (uint32_t)getpid();
    b->h->created_ns = bus_now_ns(CLOCK_REALTIME);
    b->h->hb_ns = bus_now_ns(CLOCK_MONOTONIC);
    if (rename(tmp, path) != 0) {
        munmap(p, b->size);
        unlink(tmp);
        b->h = NULL;
        return -1;
    }
    return 0;
}

/* Arrêt : état « arrêté » pour les lecteurs, fichier retiré (le prochain démarrage en crée un autre). */
static inline void bus_close(bus_t *b)
{
    if (!b->h)
        return;
    bus_update(b, 0, 0, BUS_STOPPED, 0);
    bus_futex_wake(&b->h->wpos);
    unlink(b->path);
    munmap(b->h, b->size);
    b->h = NULL;
}

/* ------------------------------------------------------------------ Conversion (protocoles) */

/* Tramage (dither) des sorties en 16 bits : bruit triangulaire d'un pas, ajouté avant l'arrondi. Sans lui, l'arrondi d'un son
 * faible (fin de morceau, volume baissé par le gain) se change en distorsion liée au signal. Chaque tirage sert deux fois,
 * + puis - à l'échantillon suivant de la même voie : le bruit part vers les fréquences les plus hautes (en 96 kHz, 6 dB de
 * moins sous 20 kHz qu'un tramage ordinaire). */
typedef struct { uint32_t seed; int32_t prev[2]; } bus_dither_t;

/* Trames stéréo du flux commun -> PCM entier petit-boutiste, 16 ou 24 bits, stéréo ou mono (moyenne des deux voies).
 * 24 bits : tel quel, au bit près. 16 bits : arrondi avec tramage ; un son qui tient déjà dans 16 bits (carte 16 bits,
 * silence numérique) reste au bit près. Renvoie le nombre d'octets écrits. */
static inline size_t bus_to_pcm(const int32_t *src, uint32_t frames, int out_ch, int bits, uint8_t *out, bus_dither_t *dt)
{
    uint8_t *o = out;
    uint32_t i, low = 0, r = dt->seed ? dt->seed : 0x9E3779B9u;
    int ch;
    if (bits == 16)
        for (i = 0; i < 2 * frames; i++)
            low |= (uint32_t)src[i] & 0xFFFFu;
    for (i = 0; i < frames; i++) {
        int32_t v[2] = { src[2 * i], src[2 * i + 1] };
        if (out_ch == 1)
            v[0] = (int32_t)(((int64_t)v[0] + v[1]) >> 1);
        if (low) {
            r ^= r << 13; r ^= r >> 17; r ^= r << 5;                 /* xorshift32 : un tirage de 16 bits par voie */
            for (ch = 0; ch < out_ch; ch++) {
                const int32_t u = ch ? (int32_t)(r & 0xFFFFu) : (int32_t)(r >> 16);
                int64_t y = ((int64_t)v[ch] + 32768 + u - dt->prev[ch]) >> 16;
                dt->prev[ch] = u;
                y = y > 32767 ? 32767 : y < -32768 ? -32768 : y;
                *o++ = (uint8_t)y;
                *o++ = (uint8_t)(y >> 8);
            }
            continue;
        }
        for (ch = 0; ch < out_ch; ch++) {
            const uint32_t s = (uint32_t)v[ch];
            if (bits == 24)
                *o++ = (uint8_t)(s >> 8);
            *o++ = (uint8_t)(s >> 16);
            *o++ = (uint8_t)(s >> 24);
        }
    }
    dt->seed = r;
    return (size_t)(o - out);
}

/* ------------------------------------------------------------------ Lecture (protocoles) */

typedef struct {
    const bus_hdr_t *h;
    const int32_t   *data;
    size_t           size;
    dev_t            dev;
    ino_t            ino;
} busr_t;

typedef struct { uint32_t wpos, state, disc, disc_pos; int64_t t_ns, hb_ns; } bus_snap_t;

static inline void bus_unmap(busr_t *r)
{
    if (r->h)
        munmap((void *)r->h, r->size);
    memset(r, 0, sizeof *r);
}

/* Ouvre le flux en lecture seule ; -1 s'il est absent ou d'un autre format. */
static inline int bus_open(busr_t *r, const char *path)
{
    struct stat st;
    bus_hdr_t hd;
    void *p;
    int fd;
    memset(r, 0, sizeof *r);
    if ((fd = open(path, O_RDONLY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK)) < 0)
        return -1;
    if (fstat(fd, &st) != 0 || !S_ISREG(st.st_mode) || st.st_size < BUS_HDR
            || pread(fd, &hd, sizeof hd, 0) != (ssize_t)sizeof hd || memcmp(hd.magic, BUS_MAGIC, sizeof BUS_MAGIC)
            || hd.version != BUS_VERSION || hd.hdr_size != BUS_HDR || hd.sample_bytes != 4 || !hd.channels
            || hd.channels > 8 || !hd.capacity || (hd.capacity & (hd.capacity - 1)) || hd.guard >= hd.capacity
            || (off_t)(BUS_HDR + (size_t)hd.capacity * hd.channels * 4) > st.st_size) {
        close(fd);
        return -1;
    }
    r->size = BUS_HDR + (size_t)hd.capacity * hd.channels * 4;
    p = mmap(NULL, r->size, PROT_READ, MAP_SHARED, fd, 0);
    close(fd);
    if (p == MAP_FAILED)
        return -1;
    r->h = p;
    r->data = (const int32_t *)((const char *)p + BUS_HDR);
    r->dev = st.st_dev;
    r->ino = st.st_ino;
    return 0;
}

/* Le fichier a-t-il été remplacé (moteur redémarré) ou retiré ? */
static inline int bus_replaced(const busr_t *r, const char *path)
{
    struct stat st;
    return stat(path, &st) != 0 || st.st_ino != r->ino || st.st_dev != r->dev;
}

/* État du flux, lu de façon cohérente. Moteur tué net au milieu d'une mise à jour (kill -9) : le verrou reste impair
 * pour toujours ; au bout de ~0,2 s le flux est rendu « arrêté », pour que le lecteur le rouvre au lieu de tourner
 * sans fin. */
static inline void bus_snapshot(const bus_hdr_t *h, bus_snap_t *s)
{
    uint32_t s1, s2;
    int tries = 0;
    memset(s, 0, sizeof *s);                       /* BUS_STOPPED si le verrou ne se libère pas */
    do {
        s1 = __atomic_load_n(&h->seq, __ATOMIC_ACQUIRE);
        if (s1 & 1) {                                 /* mise à jour en cours : quelques µs */
            if (++tries > 1000)
                usleep(50);
            if (tries > 3000) {
                memset(s, 0, sizeof *s);
                s->wpos = __atomic_load_n(&h->wpos, __ATOMIC_RELAXED);
                break;
            }
            continue;
        }
        s->wpos = __atomic_load_n(&h->wpos, __ATOMIC_RELAXED);
        s->t_ns = h->t_ns;
        s->hb_ns = h->hb_ns;
        s->state = h->state;
        s->disc = h->disc;
        s->disc_pos = h->disc_pos;
        __atomic_thread_fence(__ATOMIC_SEQ_CST);
        s2 = __atomic_load_n(&h->seq, __ATOMIC_RELAXED);
        if (s1 == s2)
            break;
    } while (1);
    __atomic_thread_fence(__ATOMIC_ACQUIRE);       /* échantillons lus après la position */
}

static inline const int32_t *bus_rslot(const busr_t *r, uint32_t pos)
{
    return r->data + (size_t)(pos & (r->h->capacity - 1)) * r->h->channels;
}

static inline uint32_t bus_rcontig(const busr_t *r, uint32_t pos)
{
    return r->h->capacity - (pos & (r->h->capacity - 1));
}

/* Trames depuis pos encore intactes (à vérifier APRÈS les avoir copiées). */
static inline int bus_intact(const busr_t *r, uint32_t pos)
{
    uint32_t w;
    __atomic_thread_fence(__ATOMIC_SEQ_CST);
    w = __atomic_load_n(&r->h->wpos, __ATOMIC_RELAXED);
    return (uint32_t)(w - pos) <= r->h->capacity - r->h->guard;
}

#endif
