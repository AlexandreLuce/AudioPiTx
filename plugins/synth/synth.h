/*
 * synth.h : synthétiseur monophonique du plugin « Synthé » (esprit Minimoog), calculé par le moteur audio d'AudioPiTx.
 *
 * Trois oscillateurs (triangle, requin, dent de scie, carré, impulsions large et étroite, sans repliement : PolyBLEP) et
 * un bruit -> filtre en échelle 24 dB par octave, résonant jusqu'à l'auto-oscillation, saturé -> amplificateur. Deux
 * enveloppes ADSR (filtre, volume), un oscillateur lent (hauteur et filtre, dosé par la molette de modulation), glissé.
 * Au-dessous de 64 kHz, oscillateurs et filtre tournent au double de la fréquence du moteur.
 *
 * Le plugin garde tout le reste : clavier, choix de la note jouée, réglages, préréglages, page. Il écrit la note et les
 * réglages en cours dans SYN_FILE (son propre dossier de /run), d'un seul bloc (syn_msg_t). Le moteur le relit à chaque
 * période et ne lui fait pas confiance : taille, version et somme de contrôle vérifiées, valeurs bornées. Sans signe de
 * vie du plugin pendant SYN_STALE_NS, ou fichier disparu : la note est relâchée. Plugin arrêté : rien n'est calculé.
 *
 * Le moteur ajoute ce que rend syn_render() à la voie de la sirène : le synthé part donc dans le délai et l'écho.
 * SYN_NO_FILE : la synthèse seule, sans la lecture du fichier (essais hors de Linux).
 */
#ifndef SYNTH_H
#define SYNTH_H

#include <math.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

#define SYN_FILE     "/run/audiopitx-plugin-synth/voice"
#define SYN_MAGIC    0x31595341u            /* « ASY1 » : à changer avec syn_msg_t ou l'ordre des réglages */
#define SYN_STALE_NS 2000000000LL
#define SYN_OPEN_NS  100000000LL            /* fichier absent ou remplacé : regardé tous les... */
#define SYN_CTL      16                     /* trames entre deux calculs des modulations */
#define SYN_HB       23                     /* filtre de décimation : 47 coefficients, demi-longueur */

/* Réglages, dans l'ordre de main.py (ENGINE) */
enum { SYP_LEVEL, SYP_TUNE, SYP_GLIDE,                      /* dBFS, centièmes de demi-ton, ms */
       SYP_W1, SYP_O1, SYP_L1,                              /* oscillateur 1 : onde, octave, niveau (%) */
       SYP_W2, SYP_O2, SYP_D2, SYP_L2,                      /* oscillateurs 2 et 3 : avec un écart en demi-tons */
       SYP_W3, SYP_O3, SYP_D3, SYP_L3,
       SYP_NOISE, SYP_CUT, SYP_RES, SYP_ENV, SYP_TRACK, SYP_DRIVE,      /* %, Hz, %, octaves, %, % */
       SYP_FA, SYP_FD, SYP_FS, SYP_FR,                      /* enveloppe du filtre : ms, ms, %, ms */
       SYP_AA, SYP_AD, SYP_AS, SYP_AR,                      /* enveloppe du volume */
       SYP_LW, SYP_LR, SYP_LP, SYP_LC,                      /* oscillateur lent : onde, Hz, demi-tons, octaves */
       SYP_N };
enum { SYW_TRI, SYW_SHARK, SYW_SAW, SYW_SQUARE, SYW_WIDE, SYW_NARROW, SYW_N };
enum { SYL_TRI, SYL_SQUARE, SYL_UP, SYL_RANDOM, SYL_N };

static const float SYN_LO[SYP_N] = { -60, -100, 0, 0, -2, 0, 0, -2, -12, 0, 0, -2, -12, 0, 0, 20, 0, -7, 0, 0,
                                     1, 5, 0, 5, 1, 5, 0, 5, 0, 0.05f, 0, 0 };
static const float SYN_HI[SYP_N] = { -3, 100, 5000, 5, 2, 100, 5, 2, 12, 100, 5, 2, 12, 100, 100, 18000, 100, 7, 100, 100,
                                     10000, 10000, 100, 10000, 10000, 10000, 100, 10000, 3, 40, 12, 4 };

/* Bloc écrit par le plugin, petit-boutiste (struct Python « <IIqIIffff32fII ») */
typedef struct {
    uint32_t magic, seq;            /* seq : change à chaque écriture */
    int64_t  beat;                  /* instant de l'écriture, CLOCK_MONOTONIC, ns */
    uint32_t trig, gate;            /* trig : change à chaque départ de note ; gate : une touche est tenue */
    float    note, vel, bend, mod;  /* note MIDI, force (0 à 1), molettes : demi-tons, 0 à 1 */
    float    p[SYP_N];
    uint32_t pad, crc;              /* CRC-32 de tout ce qui précède */
} syn_msg_t;

typedef struct { double v; int st; } syn_env_t;         /* st : 0 au repos, 1 attaque, 2 chute et tenue, 3 relâchement */

typedef struct {
    double    fs, os;               /* fréquence du moteur ; suréchantillonnage, 1 ou 2 */
    syn_msg_t m;                    /* dernier bloc valable */
    int       have, live;           /* un bloc a été lu ; le plugin donne signe de vie */
    uint32_t  trig;
    int       fresh;                /* note déclenchée depuis le dernier calcul */
    int       act;                  /* en calcul */
    syn_env_t fe, ae;
    double    note, bend, mod, vel; /* valeurs appliquées (glissé, lissage) */
    double    cut, res, drv, lvl;   /* de même : log2(Hz), 0 à 1, gain, gain */
    double    ph[3], lv[4], lph, sh;
    double    g, k;                 /* filtre : coefficient et réaction du dernier calcul */
    double    s[4];
    double    dcx, dcy;             /* coupe-bas de sortie (5 Hz) : la saturation décale les ondes asymétriques */
    uint32_t  rng;
    double    hb[SYN_HB + 1];
    double    hist[2 * SYN_HB + 2 * SYN_CTL];
    int       fd;                   /* lecture du fichier */
    int64_t   t_open;
    unsigned long bad;              /* blocs refusés */
} syn_t;

static inline double syn_clamp(double v, double lo, double hi) { return !(v >= lo) ? lo : v > hi ? hi : v; }   /* NaN : lo */

static inline uint32_t syn_crc(const void *buf, size_t n)
{
    const unsigned char *b = (const unsigned char *)buf;
    uint32_t c = 0xFFFFFFFFu;
    int i;
    while (n--) {
        c ^= *b++;
        for (i = 0; i < 8; i++)
            c = c >> 1 ^ (c & 1 ? 0xEDB88320u : 0);
    }
    return ~c;
}

static inline void syn_init(syn_t *s, double fs)
{
    double sum = 0.0;
    int i;
    memset(s, 0, sizeof *s);
    s->fs = fs;
    s->os = fs < 64000.0 ? 2.0 : 1.0;
    s->fd = -1;
    s->rng = 0x9E3779B9u;
    s->note = 48.0;
    for (i = 1; i <= SYN_HB; i += 2) {               /* sinus cardinal, fenêtre de Blackman */
        const double x = (double)i / (SYN_HB + 1);
        s->hb[i] = sin(M_PI * i / 2.0) / (M_PI * i) * (0.42 + 0.5 * cos(M_PI * x) + 0.08 * cos(2.0 * M_PI * x));
        sum += 2.0 * s->hb[i];
    }
    for (i = 1; i <= SYN_HB; i += 2)
        s->hb[i] *= 0.5 / sum;
}

/* Bloc valable : pris, valeurs bornées. Le premier ne déclenche rien : au démarrage du moteur, le synthé se tait. */
static inline int syn_take(syn_t *s, const syn_msg_t *in)
{
    int i;
    if (in->magic != SYN_MAGIC || in->crc != syn_crc(in, offsetof(syn_msg_t, crc))) {
        s->bad++;
        return 0;
    }
    s->m = *in;
    for (i = 0; i < SYP_N; i++)
        s->m.p[i] = (float)syn_clamp(in->p[i], SYN_LO[i], SYN_HI[i]);
    s->m.note = (float)syn_clamp(in->note, 0.0, 127.0);
    s->m.vel = (float)syn_clamp(in->vel, 0.0, 1.0);
    s->m.bend = (float)syn_clamp(in->bend, -24.0, 24.0);
    s->m.mod = (float)syn_clamp(in->mod, 0.0, 1.0);
    if (s->have && in->trig != s->trig)
        s->fresh = 1;
    s->trig = in->trig;
    s->have = 1;
    return 1;
}

static inline double syn_blep(double t, double dt)
{
    if (t < dt) { t /= dt; return t + t - t * t - 1.0; }
    if (t > 1.0 - dt) { t = (t - 1.0) / dt; return t * t + t + t + 1.0; }
    return 0.0;
}

static inline double syn_saw(double p, double dt) { return 2.0 * p - 1.0 - syn_blep(p, dt); }

static inline double syn_osc(int w, double p, double dt)
{
    static const double PW[SYW_N] = { 0, 0, 0, 0.5, 0.3, 0.15 };
    double d, q;
    switch (w) {
    case SYW_TRI:   return p < 0.5 ? 4.0 * p - 1.0 : 3.0 - 4.0 * p;
    case SYW_SHARK: return 0.5 * (p < 0.5 ? 4.0 * p - 1.0 : 3.0 - 4.0 * p) + 0.5 * syn_saw(p, dt);
    case SYW_SAW:   return syn_saw(p, dt);
    default:                                         /* impulsion, sans composante continue */
        d = PW[w];
        q = p - d;
        if (q < 0.0)
            q += 1.0;
        return (p < d ? 1.0 : -1.0) + syn_blep(p, dt) - syn_blep(q, dt) + 1.0 - 2.0 * d;
    }
}

static inline double syn_sat(double x)               /* tangente hyperbolique approchée */
{
    if (x > 3.0) return 1.0;
    if (x < -3.0) return -1.0;
    return x * (27.0 + x * x) / (27.0 + 9.0 * x * x);
}

/* Enveloppe, n trames plus loin : charge et décharge d'un condensateur. a, d, r en trames : l'attaque atteint le sommet
 * en a, la chute et le relâchement font 99 % du chemin en d et r. */
static inline double syn_env(syn_env_t *e, int gate, double n, double a, double d, double sus, double r)
{
    if (!gate && (e->st == 1 || e->st == 2))
        e->st = 3;
    if (e->st == 1) {
        e->v += (1.3 - e->v) * (1.0 - exp(-1.4663 * n / a));
        if (e->v >= 1.0) {
            e->v = 1.0;
            e->st = 2;
        }
    } else if (e->st == 2)
        e->v += (sus - e->v) * (1.0 - exp(-4.6052 * n / d));
    else if (e->st == 3) {
        e->v *= exp(-4.6052 * n / r);
        if (e->v < 1e-5) {
            e->v = 0.0;
            e->st = 0;
        }
    }
    return e->v;
}

static inline double syn_noise(syn_t *s)
{
    s->rng ^= s->rng << 13;
    s->rng ^= s->rng >> 17;
    s->rng ^= s->rng << 5;
    return (int32_t)s->rng * (1.0 / 2147483648.0);
}

static inline double syn_lfo(syn_t *s, double step)
{
    const double p = s->lph;
    double v;
    switch ((int)lrintf(s->m.p[SYP_LW])) {
    case SYL_SQUARE: v = p < 0.5 ? 1.0 : -1.0; break;
    case SYL_UP:     v = 2.0 * p - 1.0; break;
    case SYL_RANDOM: v = s->sh; break;
    default:         v = p < 0.25 ? 4.0 * p : p < 0.75 ? 2.0 - 4.0 * p : 4.0 * p - 4.0;
    }
    s->lph += step;
    if (s->lph >= 1.0) {
        s->lph -= floor(s->lph);
        s->sh = syn_noise(s);
    }
    return v;
}

static inline void syn_rest(syn_t *s)                /* silence : tout repart de zéro à la prochaine note */
{
    s->act = 0;
    s->fe.v = s->ae.v = 0.0;
    s->fe.st = s->ae.st = 0;
    s->dcx = s->dcy = 0.0;
    memset(s->s, 0, sizeof s->s);
    memset(s->hist, 0, sizeof s->hist);
}

/* Au plus SYN_CTL trames. */
static inline void syn_chunk(syn_t *s, double *out, int n)
{
    const float *p = s->m.p;
    const double fs = s->fs, fo = fs * s->os, ms = fs * 0.001, k5 = 1.0 - exp(-n / (0.005 * fs)), dc = 1.0 - 2.0 * M_PI * 5.0 / fs;
    const int gate = s->m.gate && s->live, no = n * (int)s->os, first = !s->act;
    const double lv_t[4] = { p[SYP_L1] * 0.01, p[SYP_L2] * 0.01, p[SYP_L3] * 0.01, p[SYP_NOISE] * 0.01 };
    const double oct[3] = { 12.0 * p[SYP_O1], 12.0 * p[SYP_O2] + p[SYP_D2], 12.0 * p[SYP_O3] + p[SYP_D3] };
    int w[3], i, j;
    double dt[3], lv[4], lst[4], x, lfo, semi, fc, g0, g1, gst, k0, kst, a0, a1, v0, l0, *b = s->hist + 2 * SYN_HB;

    if (s->fresh || first) {
        s->fresh = 0;
        s->fe.st = s->ae.st = 1;
        s->act = 1;
    }
    /* valeurs suivies en douceur (5 ms), prises telles quelles au départ d'une note */
#define SYN_FOLLOW(v, t) ((v) += first ? (t) - (v) : ((t) - (v)) * k5)
    v0 = first ? s->m.vel : s->vel;
    SYN_FOLLOW(s->vel, s->m.vel);
    SYN_FOLLOW(s->bend, s->m.bend);
    SYN_FOLLOW(s->mod, s->m.mod);
    SYN_FOLLOW(s->cut, log2(p[SYP_CUT]));
    SYN_FOLLOW(s->res, p[SYP_RES] * 0.01);
    SYN_FOLLOW(s->drv, pow(10.0, p[SYP_DRIVE] * 0.01));
    l0 = first ? pow(10.0, p[SYP_LEVEL] / 20.0) : s->lvl;
    SYN_FOLLOW(s->lvl, pow(10.0, p[SYP_LEVEL] / 20.0));
#undef SYN_FOLLOW
    if (p[SYP_GLIDE] < 1.0f)
        s->note = s->m.note;
    else                                             /* glissé : 98 % du chemin dans le temps réglé */
        s->note += (s->m.note - s->note) * (1.0 - exp(-4.0 * n / (p[SYP_GLIDE] * ms)));

    lfo = syn_lfo(s, (double)p[SYP_LR] * n / fs) * s->mod;
    semi = s->note - 69.0 + s->bend + p[SYP_TUNE] * 0.01 + lfo * p[SYP_LP];
    for (i = 0; i < 3; i++) {
        w[i] = (int)lrintf(p[i == 0 ? SYP_W1 : i == 1 ? SYP_W2 : SYP_W3]);
        dt[i] = fmin(440.0 * exp2((semi + oct[i]) / 12.0), fo * 0.4) / fo;
    }
    for (i = 0; i < 4; i++) {
        lv[i] = first ? lv_t[i] : s->lv[i];
        s->lv[i] = lv_t[i] + (lv[i] - lv_t[i]) * (1.0 - k5);
        lst[i] = (s->lv[i] - lv[i]) / no;
    }

    /* filtre : fréquence à la fin de la tranche, coefficient interpolé entre les deux */
    x = syn_env(&s->fe, gate, n, p[SYP_FA] * ms, p[SYP_FD] * ms, p[SYP_FS] * 0.01, p[SYP_FR] * ms);
    fc = s->cut + p[SYP_ENV] * x * s->vel + p[SYP_TRACK] * 0.01 * (s->note + s->bend - 60.0) / 12.0 + lfo * p[SYP_LC];
    fc = syn_clamp(exp2(syn_clamp(fc, 0.0, 20.0)), 16.0, fmin(20000.0, fo * 0.42));
    g1 = tan(M_PI * fc / fo);
    g0 = first ? g1 : s->g;
    k0 = first ? 4.4 * s->res : s->k;
    s->g = g1;
    s->k = 4.4 * s->res;                             /* l'échelle siffle seule à partir de 4 */
    gst = (g1 - g0) / no;
    kst = (s->k - k0) / no;

    for (j = 0; j < no; j++) {
        const double g = g0 + gst * (j + 1), k = k0 + kst * (j + 1), h = 1.0 / (1.0 + g), G = g * h, G2 = G * G;
        double S, u, v, y;
        x = 1e-12;
        for (i = 0; i < 3; i++) {
            lv[i] += lst[i];
            if (lv[i] > 0.0)
                x += lv[i] * syn_osc(w[i], s->ph[i], dt[i]);
            s->ph[i] += dt[i];
            if (s->ph[i] >= 1.0)
                s->ph[i] -= 1.0;
        }
        lv[3] += lst[3];
        if (lv[3] > 0.0)
            x += lv[3] * syn_noise(s);
        x *= 0.3 * s->drv * (1.0 + 0.5 * k);         /* la résonance creuse les graves : en partie rendus */
        /* quatre passe-bas en échelle, réaction résolue sans retard (TPT), étage d'entrée saturé */
        S = h * (G2 * (G * s->s[0] + s->s[1]) + G * s->s[2] + s->s[3]);
        u = syn_sat((x - k * S) / (1.0 + k * G2 * G2));
        for (i = 0; i < 4; i++) {
            v = (u - s->s[i]) * G;
            y = v + s->s[i];
            s->s[i] = y + v;
            u = y;
        }
        b[j] = u;
    }

    /* retour à la fréquence du moteur, puis amplificateur */
    a0 = s->ae.v;
    a1 = syn_env(&s->ae, gate, n, p[SYP_AA] * ms, p[SYP_AD] * ms, p[SYP_AS] * 0.01, p[SYP_AR] * ms);
    a0 *= v0 * l0;
    a1 *= s->vel * s->lvl;
    fc = 3.3 / sqrt(s->drv);
    for (j = 0; j < n; j++) {
        double y;
        if (no == n)
            y = b[j];
        else {
            const double *c = b + 2 * j + 1 - SYN_HB;
            y = 0.5 * c[0];
            for (i = 1; i <= SYN_HB; i += 2)
                y += s->hb[i] * (c[-i] + c[i]);
        }
        s->dcy = y - s->dcx + dc * s->dcy;
        s->dcx = y;
        out[j] = s->dcy * fc * (a0 + (a1 - a0) * (j + 1.0) / n);
    }
    if (no != n)
        memmove(s->hist, s->hist + no, 2 * SYN_HB * sizeof *s->hist);
}

/* n trames du synthé (une voie) dans out. Renvoie 1 s'il sonne ; 0 : muet, out n'est pas touché. */
static inline int syn_render(syn_t *s, double *out, int n)
{
    int i, len, bad = 0;
    if (!s->act && !s->fresh)
        return 0;
    for (i = 0; i < n; i += SYN_CTL) {
        len = n - i < SYN_CTL ? n - i : SYN_CTL;
        if (!s->act && !s->fresh) {
            memset(out + i, 0, (size_t)len * sizeof *out);
            continue;
        }
        syn_chunk(s, out + i, len);
        if (!s->ae.st)
            syn_rest(s);
    }
    for (i = 0; i < n; i++)
        bad |= !(fabs(out[i]) < 100.0);
    if (bad) {                                       /* calcul devenu instable : voix remise à zéro */
        memset(out, 0, (size_t)n * sizeof *out);
        syn_rest(s);
    }
    return 1;
}

#ifndef SYN_NO_FILE
#include <errno.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

static inline void syn_close(syn_t *s)
{
    if (s->fd >= 0)
        close(s->fd);
    s->fd = -1;
    s->live = 0;                                     /* la note en cours se relâche */
}

/* À chaque période, now : CLOCK_MONOTONIC en ns. Jamais bloquant : le fichier est en mémoire, et un tube ou un lien posé à
 * sa place est refusé. Un bloc lu pendant qu'il est écrit a une mauvaise somme : repris à la période suivante. */
static inline void syn_poll(syn_t *s, const char *path, int64_t now)
{
    syn_msg_t in;
    struct stat st;
    if (now - s->t_open >= SYN_OPEN_NS || now < s->t_open) {
        s->t_open = now;
        if (s->fd >= 0 && (fstat(s->fd, &st) != 0 || st.st_nlink == 0))      /* plugin relancé : nouveau fichier */
            syn_close(s);
        if (s->fd < 0) {
            s->fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
            if (s->fd >= 0 && (fstat(s->fd, &st) != 0 || !S_ISREG(st.st_mode)))
                syn_close(s);
            if (s->fd >= 0)
                s->have = 0;
        }
    }
    if (s->fd < 0)
        return;
    if (pread(s->fd, &in, sizeof in, 0) == (ssize_t)sizeof in && (!s->have || in.seq != s->m.seq))
        syn_take(s, &in);
    s->live = s->have && now - s->m.beat < SYN_STALE_NS && s->m.beat - now < SYN_STALE_NS;
}
#endif

#endif
