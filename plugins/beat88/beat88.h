/*
 * beat88.h : boîte à rythmes du plugin « Boîte à rythmes Beat88 », calculée par le moteur audio d'AudioPiTx.
 *
 * Onze voies, seize sons, tous fabriqués (aucun échantillon) : oscillateurs amortis (grosse caisse, caisse claire, toms ou
 * congas, rimshot ou claves), bruit filtré (caisse claire, clap ou maracas), et six ondes carrées désaccordées à travers des
 * passe-bande (cymbale, charlestons ; deux d'entre elles pour la cloche).
 *
 * Séquenceur : compté en trames, ici ; même horloge que la Bass33 (bass33.h), pour jouer calées. Le plugin donne un repère un
 * peu à l'avance : « start », instant du pas « pas » (CLOCK_MONOTONIC, ns), et le tempo. Position, en doubles croches :
 * pas + trames depuis le repère x tempo x 4 / 60 / fs. Un repère n'est relu que s'il a changé ; l'ancien compte jusqu'à lui,
 * sans jouer de pas >= « pas ». En retard : la position où on devrait être est calculée, et on reprend au pas entier suivant.
 * Absurde (trop loin dans le futur, tempo hors bornes) : écarté. Un autre motif (pat) attend le repère qui l'annonce ; le
 * même motif, retouché, est pris aussitôt.
 *
 * Le plugin garde tout le reste : motifs, programmes, réglages, page, notes MIDI. Il écrit l'état en cours dans TR8_FILE (son
 * propre dossier de /run), d'un seul bloc (tr8_msg_t). Le moteur le relit à chaque période et ne lui fait pas confiance :
 * taille, version et somme de contrôle vérifiées, valeurs bornées. Sans signe de vie du plugin pendant TR8_STALE_NS, ou
 * fichier disparu : le séquenceur s'arrête, les sons en cours s'éteignent. Au repos, rien n'est calculé.
 *
 * TR8_NO_FILE : la synthèse seule, sans la lecture du fichier (essais hors de Linux).
 */
#ifndef BEAT88_H
#define BEAT88_H

#include <math.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

#define TR8_FILE     "/run/audiopitx-plugin-beat88/voice"
#define TR8_MAGIC    0x31385254u            /* « TR81 » : à changer avec tr8_msg_t ou l'ordre des réglages */
#define TR8_STALE_NS 2000000000LL
#define TR8_OPEN_NS  100000000LL            /* fichier absent ou remplacé : regardé tous les... */
#define TR8_AHEAD_NS 5000000000LL           /* repère plus loin que cela dans le futur : écarté */
#define TR8_CHUNK    32                     /* trames calculées d'un coup, au plus */
#define TR8_END      3e-5                   /* enveloppe sous -90 dB : voie éteinte */

/* Voies, dans l'ordre des motifs ; TR8_AC, l'accent, n'a pas de son */
enum { TR8_BD, TR8_SD, TR8_LT, TR8_MT, TR8_HT, TR8_RS, TR8_CP, TR8_CB, TR8_CY, TR8_OH, TR8_CH, TR8_NCH, TR8_AC = TR8_NCH, TR8_ROWS };
/* Sons : les onze voies, puis l'autre son de cinq d'entre elles (congas, claves, maracas) */
enum { TR8_LC = TR8_NCH, TR8_MC, TR8_HC, TR8_CL, TR8_MA, TR8_SOUNDS };

/* Réglages, dans l'ordre de main.py (ENGINE) */
enum { T8P_LEVEL, T8P_ACC, T8P_SWING,                       /* dBFS, %, % de la paire de pas */
       T8P_BDL, T8P_BDT, T8P_BDD, T8P_SDL, T8P_SDT, T8P_SDS, /* niveau, tonalité, déclin ; niveau, tonalité, timbre */
       T8P_LTL, T8P_LTT, T8P_MTL, T8P_MTT, T8P_HTL, T8P_HTT, /* niveau, accord */
       T8P_RSL, T8P_CPL, T8P_CBL, T8P_CYL, T8P_CYT, T8P_CYD, T8P_OHL, T8P_OHD, T8P_CHL,
       T8P_LTC, T8P_MTC, T8P_HTC, T8P_RSC, T8P_CPC,         /* 1 : l'autre son de la voie */
       T8P_N };

static const float TR8_LO[T8P_N] = { -60, 0, 50, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0 };
static const float TR8_HI[T8P_N] = { -3, 100, 75, 100, 100, 100, 100, 100, 100, 100, 100, 100, 100, 100, 100, 100, 100, 100, 100, 100, 100, 100, 100, 100,
                                     1, 1, 1, 1, 1 };
#define TR8_TEMPO_LO 30.0f
#define TR8_TEMPO_HI 300.0f

/* Bloc écrit par le plugin, petit-boutiste (struct Python « <IIqq35I46fI ») */
typedef struct {
    uint32_t magic, seq;            /* seq : change à chaque écriture */
    int64_t  beat;                  /* instant de l'écriture, CLOCK_MONOTONIC, ns */
    int64_t  start;                 /* repère : instant du pas « pas », sur la grille droite */
    uint32_t run, pas;              /* le séquenceur tourne ; numéro absolu (double croche) du pas à « start » */
    uint32_t pat, pat0;             /* motif : change avec le programme ou la variation ; pas absolu où il commence */
    uint32_t bar, parts, div;       /* pas par mesure (1 à 16), mesures (1 ou 2), pas par noire (1 à 8) */
    uint32_t mask[TR8_ROWS];        /* par voie : un bit par pas, la première mesure dans les bits de poids faible */
    uint32_t trig[TR8_SOUNDS];      /* par son : change à chaque frappe (pads, page) */
    float    vel[TR8_SOUNDS];       /* force de cette frappe, 0 à 1 */
    float    tempo;                 /* noires par minute, à partir du repère */
    float    p[T8P_N];
    uint32_t crc;                   /* CRC-32 de tout ce qui précède */
} tr8_msg_t;

typedef struct { double b0, b1, b2, a1, a2; } tr8_bqc_t;
typedef struct { double z1, z2; } tr8_bq_t;

typedef struct {
    int      on, alt;               /* en calcul ; autre son de la voie */
    long     t;                     /* trames depuis la frappe */
    double   a, g;                  /* force de la frappe, niveau appliqué */
    double   e[3], k[3];            /* enveloppes et leur déclin par trame */
    double   ph[2], dt[2];          /* oscillateurs */
    double   f, fk, f2, f2k;        /* hauteur : écarts passagers et leur déclin */
    double   lp, lpk;               /* passe-bas du premier ordre */
    double   last, res;             /* dernière valeur ; reste de la frappe précédente, éteint en 1 ms : pas de clic */
    tr8_bq_t bq[2];
} tr8_ch_t;

typedef struct {
    double    fs;
    tr8_msg_t m;                    /* dernier bloc valable */
    int       have, live, lost;     /* un bloc a été lu ; signe de vie ; perdu : le repère est à relire */
    uint32_t  hit;                  /* sons frappés depuis la dernière période */
    /* motif joué */
    uint32_t  pat, pat0, bar, parts, div, mask[TR8_ROWS];
    float     p[T8P_N];
    double    tempo;
    int       run, pend;            /* tourne ; repère en attente */
    double    pas;                  /* repère suivi : son pas */
    int64_t   fr, wait;             /* trames depuis ce repère ; trames jusqu'au suivant */
    int64_t   next;                 /* prochain pas, compté depuis le début du motif */
    int64_t   now;                  /* relevé des niveaux : instant de la dernière lecture, et la position à cet instant */
    double    pos;                  /* pas absolu, -1 à l'arrêt */
    double    lvl, resk;
    double    mph[6], mdt[6];       /* les six carrés */
    tr8_bqc_t snare, clap, mara, bell, lo, hi, hat;
    tr8_bq_t  zlo, zhi;
    tr8_ch_t  ch[TR8_NCH];
    uint32_t  rng;
    double    nv;                   /* bruit : valeur, trames depuis son tirage, trames qu'elle dure */
    int       nn, hold;
    int       act;                  /* une voie sonne */
    int       fd;                   /* lecture du fichier */
    int64_t   t_open;
    unsigned long bad;              /* blocs refusés */
} tr8_t;

static inline double tr8_clamp(double v, double lo, double hi) { return !(v >= lo) ? lo : v > hi ? hi : v; }   /* NaN : lo */

static inline uint32_t tr8_crc(const void *buf, size_t n)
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

/* type : 0 passe-haut, 1 passe-bande (0 dB au centre) */
static inline tr8_bqc_t tr8_biquad(int type, double f, double q, double fs)
{
    const double w = 2.0 * M_PI * fmin(f, fs * 0.45) / fs, c = cos(w), al = sin(w) / (2.0 * q), a0 = 1.0 + al;
    tr8_bqc_t r;
    if (type) {
        r.b0 = al / a0; r.b1 = 0.0; r.b2 = -al / a0;
    } else {
        r.b0 = r.b2 = (1.0 + c) / 2.0 / a0; r.b1 = -(1.0 + c) / a0;
    }
    r.a1 = -2.0 * c / a0;
    r.a2 = (1.0 - al) / a0;
    return r;
}

static inline double tr8_bq(tr8_bq_t *z, const tr8_bqc_t *c, double x)
{
    const double y = c->b0 * x + z->z1;
    z->z1 = c->b1 * x - c->a1 * y + z->z2;
    z->z2 = c->b2 * x - c->a2 * y;
    return y;
}

static inline double tr8_sin(double p)               /* sin(2 pi p), p de 0 à 1 */
{
    double x = p < 0.25 ? 2.0 * p : p < 0.75 ? 1.0 - 2.0 * p : 2.0 * p - 2.0, q = x * x;
    return x * (3.14159265 + q * (-5.16771278 + q * (2.55016404 + q * (-0.59926453 + q * 0.08214589))));
}

static inline double tr8_square(double p, double dt)
{
    double y = p < 0.5 ? 1.0 : -1.0, q = p < 0.5 ? p + 0.5 : p - 0.5, t;
    if (p < dt) { t = p / dt; y += t + t - t * t - 1.0; }
    else if (p > 1.0 - dt) { t = (p - 1.0) / dt; y += t * t + t + t + 1.0; }
    if (q < dt) { t = q / dt; y -= t + t - t * t - 1.0; }
    else if (q > 1.0 - dt) { t = (q - 1.0) / dt; y -= t * t + t + t + 1.0; }
    return y;
}

static inline double tr8_sat(double x)               /* tangente hyperbolique approchée */
{
    if (x > 3.0) return 1.0;
    if (x < -3.0) return -1.0;
    return x * (27.0 + x * x) / (27.0 + 9.0 * x * x);
}

static inline double tr8_noise(tr8_t *s)            /* même bruit à toutes les fréquences : renouvelé 44100 à 48000 fois par seconde */
{
    if (++s->nn < s->hold)
        return s->nv;
    s->nn = 0;
    s->rng ^= s->rng << 13;
    s->rng ^= s->rng >> 17;
    s->rng ^= s->rng << 5;
    return s->nv = (int32_t)s->rng * (1.0 / 2147483648.0);
}

static inline double tr8_fall(const tr8_t *s, double sec) { return exp(-1.0 / (sec * s->fs)); }

static inline void tr8_init(tr8_t *s, double fs)
{
    static const double HZ[6] = { 205.3, 304.4, 369.6, 522.7, 540.0, 800.0 };
    int i;
    memset(s, 0, sizeof *s);
    s->fs = fs;
    s->fd = -1;
    s->rng = 0x9E3779B9u;
    s->resk = tr8_fall(s, 0.0004);
    s->hold = fs > 150000.0 ? 4 : fs > 64000.0 ? 2 : 1;
    s->bar = 16; s->parts = 1; s->div = 4;
    s->tempo = 120.0;
    s->pos = -1.0;
    for (i = 0; i < 6; i++) {
        s->mdt[i] = HZ[i] / fs;
        s->mph[i] = i / 6.0;
    }
    s->snare = tr8_biquad(0, 1800.0, 0.7, fs);
    s->clap = tr8_biquad(1, 1050.0, 1.6, fs);
    s->mara = tr8_biquad(0, 5500.0, 0.9, fs);
    s->bell = tr8_biquad(1, 2640.0, 0.9, fs);
    s->lo = tr8_biquad(1, 3440.0, 1.8, fs);
    s->hi = tr8_biquad(1, 7100.0, 1.8, fs);
    s->hat = tr8_biquad(0, 6500.0, 0.8, fs);
}

/* ------------------------------------------------------------------ sons */

/* Frappe : sound, 0 à TR8_SOUNDS - 1 ; amp, 0 à 1. */
static inline void tr8_hit(tr8_t *s, int sound, double amp)
{
    static const int CH[TR8_SOUNDS] = { TR8_BD, TR8_SD, TR8_LT, TR8_MT, TR8_HT, TR8_RS, TR8_CP, TR8_CB, TR8_CY, TR8_OH, TR8_CH,
                                        TR8_LT, TR8_MT, TR8_HT, TR8_RS, TR8_CP };
    /* toms et congas : hauteur du plus grave au plus aigu de l'accord, déclin */
    static const double TOM[6][3] = { { 78, 105, .115 }, { 115, 162, .095 }, { 160, 225, .078 },
                                      { 160, 225, .075 }, { 245, 315, .062 }, { 365, 460, .048 } };
    const int c = CH[sound], alt = sound >= TR8_NCH;
    const float *p = s->p;
    const double fs = s->fs;
    tr8_ch_t *v = &s->ch[c];
    double x;
    v->res += v->on ? v->last : 0.0;                 /* la frappe précédente finit en douceur, à côté */
    if (!v->on)
        v->g = -1.0;                                 /* niveau pris tel quel */
    v->on = 1;
    v->alt = alt;
    v->t = 0;
    v->a = amp;
    v->last = 0.0;
    v->e[0] = v->e[1] = v->e[2] = 1.0;
    v->ph[0] = v->ph[1] = 0.0;
    v->f = v->f2 = 0.0;
    v->lp = 0.0;
    memset(v->bq, 0, sizeof v->bq);
    switch (c) {
    case TR8_BD:
        x = p[T8P_BDD] * 0.01;
        v->k[0] = tr8_fall(s, 0.035 * pow(12.0, x));
        v->k[1] = tr8_fall(s, 0.0011);               /* clic de la frappe, plus ou moins filtré par la tonalité */
        v->lpk = 1.0 - exp(-2.0 * M_PI * 250.0 * pow(24.0, p[T8P_BDT] * 0.01) / fs);
        v->dt[0] = 48.5 / fs;
        v->f = 1.9; v->fk = tr8_fall(s, 0.0055);
        v->f2 = 0.14; v->f2k = tr8_fall(s, 0.05);
        break;
    case TR8_SD:
        v->k[0] = tr8_fall(s, 0.038);
        v->k[1] = tr8_fall(s, 0.021);
        v->k[2] = tr8_fall(s, 0.055);
        v->dt[0] = 178.0 / fs; v->dt[1] = 331.0 / fs;
        v->f = 0.35; v->fk = tr8_fall(s, 0.006);
        break;
    case TR8_LT: case TR8_MT: case TR8_HT: {
        const double *t = TOM[c - TR8_LT + (alt ? 3 : 0)];
        x = p[c == TR8_LT ? T8P_LTT : c == TR8_MT ? T8P_MTT : T8P_HTT] * 0.01;
        v->dt[0] = t[0] * pow(t[1] / t[0], x) / fs;
        v->k[0] = tr8_fall(s, t[2]);
        v->k[1] = tr8_fall(s, 0.06);
        v->lpk = 1.0 - exp(-2.0 * M_PI * 900.0 / fs);
        v->f = alt ? 0.08 : 0.3; v->fk = tr8_fall(s, alt ? 0.008 : 0.022);
        break;
    }
    case TR8_RS:
        v->dt[0] = (alt ? 2500.0 : 1667.0) / fs; v->dt[1] = 455.0 / fs;
        v->k[0] = tr8_fall(s, alt ? 0.0115 : 0.0042);
        v->k[1] = tr8_fall(s, 0.0065);
        break;
    case TR8_CP:
        v->k[0] = tr8_fall(s, alt ? 0.011 : 0.0035);
        v->k[1] = tr8_fall(s, 0.055);
        break;
    case TR8_CB:
        v->dt[0] = 540.0 / fs; v->dt[1] = 800.0 / fs;
        v->k[0] = tr8_fall(s, 0.012);
        v->k[1] = tr8_fall(s, 0.085);
        break;
    case TR8_CY:
        x = p[T8P_CYD] * 0.01;
        v->k[0] = tr8_fall(s, 0.11 * pow(5.0, x));   /* bande grave : la traîne */
        v->k[1] = tr8_fall(s, 0.035);                /* bande aiguë : le coup, puis sa traîne */
        v->k[2] = tr8_fall(s, 0.09 * pow(4.0, x));
        break;
    case TR8_OH:
        v->k[0] = tr8_fall(s, 0.028 * pow(6.5, p[T8P_OHD] * 0.01));
        break;
    default:
        v->k[0] = tr8_fall(s, 0.0165);
        if (s->ch[TR8_OH].on)                        /* charleston fermé : il étouffe l'ouvert */
            s->ch[TR8_OH].k[0] = tr8_fall(s, 0.003);
    }
}

/* n trames (TR8_CHUNK au plus) de toutes les voies, ajoutées à zéro dans out. */
static inline void tr8_voices(tr8_t *s, double *out, int n)
{
    static const int LV[TR8_NCH] = { T8P_BDL, T8P_SDL, T8P_LTL, T8P_MTL, T8P_HTL, T8P_RSL, T8P_CPL, T8P_CBL, T8P_CYL, T8P_OHL, T8P_CHL };
    double y[TR8_CHUNK], mlo[TR8_CHUNK], mhi[TR8_CHUNK], x, e, g0, g1, a, b;
    const double fs = s->fs, soft = 1.0 - exp(-n / (0.005 * fs));
    int c, i, j;
    memset(out, 0, (size_t)n * sizeof *out);
    s->act = 0;
    if (s->ch[TR8_CY].on || s->ch[TR8_OH].on || s->ch[TR8_CH].on) {     /* les six carrés, communs aux trois */
        for (i = 0; i < n; i++) {
            x = 0.0;
            for (j = 0; j < 6; j++) {
                x += tr8_square(s->mph[j], s->mdt[j]);
                s->mph[j] += s->mdt[j];
                if (s->mph[j] >= 1.0)
                    s->mph[j] -= 1.0;
            }
            mlo[i] = tr8_bq(&s->zlo, &s->lo, x);
            mhi[i] = tr8_bq(&s->zhi, &s->hi, x);
        }
    }
    for (c = 0; c < TR8_NCH; c++) {
        tr8_ch_t *v = &s->ch[c];
        if (!v->on)
            continue;
        switch (c) {
        case TR8_BD:
            for (i = 0; i < n; i++) {
                v->lp += (v->e[1] - v->lp) * v->lpk;
                y[i] = tr8_sat(1.15 * (tr8_sin(v->ph[0]) * v->e[0] + 0.55 * v->lp)) * 1.16;
                v->ph[0] += v->dt[0] * (1.0 + v->f + v->f2);
                if (v->ph[0] >= 1.0) v->ph[0] -= 1.0;
                v->f *= v->fk; v->f2 *= v->f2k;
                v->e[0] *= v->k[0]; v->e[1] *= v->k[1];
            }
            e = v->e[0];
            break;
        case TR8_SD:
            b = s->p[T8P_SDT] * 0.01;
            a = 0.5 * (1.0 - 0.6 * b);
            b = 0.16 + 0.36 * b;
            x = s->p[T8P_SDS] * 0.01 * 0.68;
            for (i = 0; i < n; i++) {
                y[i] = a * tr8_sin(v->ph[0]) * v->e[0] + b * tr8_sin(v->ph[1]) * v->e[1]
                     + x * tr8_bq(&v->bq[0], &s->snare, tr8_noise(s)) * v->e[2];
                for (j = 0; j < 2; j++) {
                    v->ph[j] += v->dt[j] * (1.0 + v->f);
                    if (v->ph[j] >= 1.0) v->ph[j] -= 1.0;
                    v->e[j] *= v->k[j];
                }
                v->e[2] *= v->k[2];
                v->f *= v->fk;
            }
            e = v->e[0] + v->e[2];
            break;
        case TR8_LT: case TR8_MT: case TR8_HT:
            for (i = 0; i < n; i++) {
                y[i] = 0.85 * tr8_sin(v->ph[0]) * v->e[0];
                if (!v->alt) {                       /* toms : un souffle derrière la peau */
                    v->lp += (tr8_noise(s) - v->lp) * v->lpk;
                    y[i] += 0.55 * v->lp * v->e[1];
                    v->e[1] *= v->k[1];
                }
                v->ph[0] += v->dt[0] * (1.0 + v->f);
                if (v->ph[0] >= 1.0) v->ph[0] -= 1.0;
                v->f *= v->fk;
                v->e[0] *= v->k[0];
            }
            e = v->e[0];
            break;
        case TR8_RS:
            for (i = 0; i < n; i++) {
                y[i] = v->alt ? 0.75 * tr8_sin(v->ph[0]) * v->e[0]
                              : 0.75 * tr8_sat(3.0 * (tr8_sin(v->ph[0]) * v->e[0] + 0.7 * tr8_sin(v->ph[1]) * v->e[1]));
                for (j = 0; j < 2; j++) {
                    v->ph[j] += v->dt[j];
                    if (v->ph[j] >= 1.0) v->ph[j] -= 1.0;
                    v->e[j] *= v->k[j];
                }
            }
            e = v->e[0] + v->e[1];
            break;
        case TR8_CP: {
            const long d = (long)(0.0105 * fs), up = (long)(0.006 * fs);
            for (i = 0; i < n; i++) {
                const long t = v->t + i;
                if (v->alt) {                        /* maracas : montée brève, déclin */
                    y[i] = 0.8 * tr8_bq(&v->bq[0], &s->mara, tr8_noise(s)) * (t < up ? (double)t / up : v->e[0]);
                    if (t >= up) v->e[0] *= v->k[0];
                } else {                             /* clap : trois mains, puis la salle */
                    if (t == d || t == 2 * d) v->e[0] = 1.0;
                    y[i] = 2.0 * tr8_bq(&v->bq[0], &s->clap, tr8_noise(s)) * (v->e[0] + (t >= 2 * d ? 0.55 * v->e[1] : 0.0));
                    v->e[0] *= v->k[0];
                    if (t >= 2 * d) v->e[1] *= v->k[1];
                }
            }
            e = v->alt ? v->e[0] : v->e[1];
            break;
        }
        case TR8_CB:
            for (i = 0; i < n; i++) {
                x = tr8_square(v->ph[0], v->dt[0]) + tr8_square(v->ph[1], v->dt[1]);
                x = 0.44 * tr8_bq(&v->bq[0], &s->bell, x) + 0.14 * x;
                y[i] = x * (0.5 * v->e[0] + 0.45 * v->e[1]);
                for (j = 0; j < 2; j++) {
                    v->ph[j] += v->dt[j];
                    if (v->ph[j] >= 1.0) v->ph[j] -= 1.0;
                    v->e[j] *= v->k[j];
                }
            }
            e = v->e[1];
            break;
        case TR8_CY:
            b = s->p[T8P_CYT] * 0.01;
            a = 0.55 * (1.0 - 0.8 * b);
            b = 0.16 + 0.52 * b;
            for (i = 0; i < n; i++) {
                x = a * mlo[i] * v->e[0] + b * mhi[i] * (0.6 * v->e[1] + 0.6 * v->e[2]);
                y[i] = tr8_bq(&v->bq[0], &s->snare, x);
                v->e[0] *= v->k[0]; v->e[1] *= v->k[1]; v->e[2] *= v->k[2];
            }
            e = v->e[0] + v->e[2];
            break;
        default:
            for (i = 0; i < n; i++) {
                y[i] = (c == TR8_CH ? 1.05 : 0.85) * tr8_bq(&v->bq[0], &s->hat, mhi[i]) * v->e[0];
                v->e[0] *= v->k[0];
            }
            e = v->e[0];
        }
        x = s->p[LV[c]] * 0.01;
        g1 = x * x;                                  /* niveau : course en carré */
        g0 = v->g < 0.0 ? g1 : v->g;
        v->g = g0 + (g1 - g0) * (v->g < 0.0 ? 1.0 : soft);
        for (i = 0; i < n; i++) {
            const double w = y[i] * v->a * (g0 + (v->g - g0) * (i + 1.0) / n);
            out[i] += w + v->res;
            v->last = w;
            v->res *= s->resk;
        }
        v->last += v->res;
        if (v->res < 1e-9 && v->res > -1e-9)
            v->res = 0.0;
        v->t += n;
        if (e < TR8_END && v->res == 0.0)
            v->on = 0;
        else
            s->act = 1;
    }
}

/* ------------------------------------------------------------------ séquenceur */

static inline void tr8_adopt(tr8_t *s)               /* motif et réglages du dernier bloc */
{
    s->pat = s->m.pat;
    s->pat0 = s->m.pat0;
    s->bar = s->m.bar;
    s->parts = s->m.parts;
    s->div = s->m.div;
    memcpy(s->mask, s->m.mask, sizeof s->mask);
    memcpy(s->p, s->m.p, sizeof s->p);
}

static inline double tr8_inc(const tr8_t *s) { return s->tempo * 4.0 / 60.0 / s->fs; }     /* doubles croches par trame */
static inline double tr8_at(const tr8_t *s) { return s->pas + (double)s->fr * tr8_inc(s); }
static inline double tr8_grid(const tr8_t *s, int64_t n) { return s->pat0 + (double)n * 4.0 / s->div; }    /* pas n du motif, droit */

static inline int tr8_index(const tr8_t *s, int64_t n)             /* sa place dans le motif, qui tourne en rond */
{
    const int64_t total = (int64_t)s->bar * s->parts;
    return (int)(((n % total) + total) % total);
}

/* Trames d'ici au pas n, balancement compris (les pas impairs sont retardés). */
static inline int64_t tr8_left(const tr8_t *s, int64_t n)
{
    double at = tr8_grid(s, n);
    if (tr8_index(s, n) & 1)
        at += (s->p[T8P_SWING] * 0.02 - 1.0) * 4.0 / s->div;
    return llround((at - s->pas) / tr8_inc(s)) - s->fr;
}

static inline void tr8_seek(tr8_t *s) { s->next = (int64_t)ceil((tr8_at(s) - s->pat0) * s->div / 4.0 - 1e-6); }

static inline void tr8_go(tr8_t *s, int64_t late)                  /* le repère devient l'horloge ; late : trames de retard */
{
    const int64_t old = s->next;
    const int same = s->run && s->pat == s->m.pat && s->pat0 == s->m.pat0 && s->div == s->m.div;
    s->tempo = s->m.tempo;
    s->pas = s->m.pas;
    s->fr = late;
    tr8_adopt(s);
    tr8_seek(s);
    if (late && same && old == s->next + 1)          /* déjà joué par l'ancien */
        s->next = old;
    s->run = 1;
    s->pend = 0;
}

static inline void tr8_anchor(tr8_t *s, int64_t now)               /* nouveau repère */
{
    int64_t n;
    s->pend = 0;
    if (!s->m.run) {                                 /* à l'arrêt, « start » n'est pas vérifié : pas de calcul dessus */
        s->run = 0;
        return;
    }
    n = llround((double)(s->m.start - now) * s->fs / 1e9);
    if (n > 0) {
        s->pend = 1;
        s->wait = n;
    } else
        tr8_go(s, -n);
}

static inline void tr8_step(tr8_t *s, int k)
{
    static const int SW[TR8_NCH] = { -1, -1, T8P_LTC, T8P_MTC, T8P_HTC, T8P_RSC, T8P_CPC, -1, -1, -1, -1 };
    const uint32_t bit = 1u << k;
    const double amp = s->mask[TR8_AC] & bit ? 0.55 * (1.0 + s->p[T8P_ACC] * 0.01 * 0.81818) : 0.55;
    int c;
    for (c = 0; c < TR8_NCH; c++)
        if (s->mask[c] & bit)
            tr8_hit(s, SW[c] >= 0 && s->p[SW[c]] > 0.5f ? (c <= TR8_HT ? TR8_LC + c - TR8_LT : c == TR8_RS ? TR8_CL : TR8_MA) : c, amp);
}

/* Bloc valable : pris, valeurs bornées ; now : CLOCK_MONOTONIC en ns. Le premier ne déclenche aucune frappe. */
static inline int tr8_take(tr8_t *s, const tr8_msg_t *in, int64_t now)
{
    const tr8_msg_t old = s->m;
    const int first = !s->have || s->lost;
    int i, moved;
    uint32_t div;
    if (in->magic != TR8_MAGIC || in->crc != tr8_crc(in, offsetof(tr8_msg_t, crc))) {
        s->bad++;
        return 0;
    }
    s->m = *in;
    for (i = 0; i < T8P_N; i++)
        s->m.p[i] = (float)tr8_clamp(in->p[i], TR8_LO[i], TR8_HI[i]);
    for (i = 0; i < TR8_SOUNDS; i++) {
        s->m.vel[i] = (float)tr8_clamp(in->vel[i], 0.0, 1.0);
        if (s->have && in->trig[i] != old.trig[i])
            s->hit |= 1u << i;
    }
    s->m.run = in->run == 1;
    s->m.bar = in->bar < 1 || in->bar > 16 ? 16 : in->bar;
    s->m.parts = in->parts == 2 ? 2 : 1;
    s->m.div = in->div < 1 || in->div > 8 ? 4 : in->div;
    if (s->m.run && (!(in->tempo >= TR8_TEMPO_LO && in->tempo <= TR8_TEMPO_HI) || in->start < 0 || in->start - now > TR8_AHEAD_NS)) {
        s->bad++;                                    /* repère absurde : celui d'avant reste, le reste du bloc sert */
        s->m.run = first ? 0 : old.run;
        s->m.start = old.start;
        s->m.pas = old.pas;
        s->m.tempo = old.tempo;
    }
    moved = first || s->m.run != old.run || s->m.start != old.start || s->m.pas != old.pas || s->m.tempo != old.tempo;
    s->have = 1;
    s->lost = 0;
    if (moved)
        tr8_anchor(s, now);
    if (s->m.pat == s->pat || !s->run) {             /* retouche du motif joué ; à l'arrêt : tout de suite */
        div = s->div;
        i = s->pat0 != s->m.pat0;
        tr8_adopt(s);
        if (s->run && (i || div != s->div))        /* autre découpage : prochain pas recalculé */
            tr8_seek(s);
    }
    s->p[T8P_LEVEL] = s->m.p[T8P_LEVEL];
    return 1;
}

static inline void tr8_halt(tr8_t *s)                /* plugin disparu */
{
    s->live = s->run = s->pend = 0;
    s->lost = 1;
}

/* Avant tr8_render : frappes à prendre, instant et position donnés au relevé des niveaux. */
static inline void tr8_period(tr8_t *s, int64_t now)
{
    s->now = now;
    s->pos = s->run ? tr8_at(s) : -1.0;
}

/* n trames (une voie) dans out. Renvoie 1 si une voie sonne ; 0 : muet, out n'est pas touché. */
static inline int tr8_render(tr8_t *s, double *out, int n)
{
    int i = 0, j, len, any = 0, bad = 0;
    double g, st;
    for (j = 0; s->hit; j++)
        if (s->hit & 1u << j) {
            s->hit &= ~(1u << j);
            tr8_hit(s, j, 0.15 + 0.85 * s->m.vel[j] * s->m.vel[j]);
            s->act = 1;
        }
    if (!s->act && !s->run && !s->pend)
        return 0;
    while (i < n) {
        len = n - i < TR8_CHUNK ? n - i : TR8_CHUNK;
        if (s->pend) {
            if (s->wait <= 0) {                      /* le repère : son motif, son tempo, son pas */
                tr8_go(s, 0);
                continue;
            }
            if (s->wait < len)
                len = (int)s->wait;
        }
        if (s->run) {
            const int64_t left = tr8_left(s, s->next);
            if (left <= 0) {
                if (!s->pend || tr8_grid(s, s->next) < s->m.pas - 1e-6) {       /* sinon il revient au repère suivant */
                    tr8_step(s, tr8_index(s, s->next));
                    s->act = 1;
                }
                s->next++;
                continue;
            }
            if (left < len)
                len = (int)left;
        }
        if (s->act) {
            if (!any)
                memset(out, 0, (size_t)i * sizeof *out);
            any = 1;
            tr8_voices(s, out + i, len);
            g = pow(10.0, s->p[T8P_LEVEL] / 20.0);
            if (s->lvl <= 0.0)
                s->lvl = g;
            st = (g - s->lvl) * (1.0 - exp(-len / (0.005 * s->fs))) / len;
            for (j = i; j < i + len; j++) {
                double y;
                s->lvl += st;
                y = out[j] * s->lvl;
                if (y > 0.8 || y < -0.8)             /* tout frappé à la fois, niveau au maximum : arrondi, jamais au-delà de 1 */
                    y = (y > 0.0 ? 1.0 : -1.0) * (0.8 + 0.2 * tr8_sat((fabs(y) - 0.8) * 5.0));
                out[j] = y;
            }
        } else if (any)
            memset(out + i, 0, (size_t)len * sizeof *out);
        if (s->run)
            s->fr += len;
        if (s->pend)
            s->wait -= len;
        i += len;
    }
    if (!any)
        return 0;
    for (i = 0; i < n; i++)
        bad |= !(fabs(out[i]) < 100.0);
    if (bad) {                                       /* calcul devenu instable : voies remises à zéro */
        memset(out, 0, (size_t)n * sizeof *out);
        memset(s->ch, 0, sizeof s->ch);
        memset(&s->zlo, 0, sizeof s->zlo);
        memset(&s->zhi, 0, sizeof s->zhi);
        s->act = 0;
    }
    return 1;
}

/* relevé des niveaux : elle sonne, pas en cours (-1 : arrêtée), motif joué, instant de ce relevé, pas où ce motif a commencé */
#define TR8_JSON "[%d,%.3f,%u,%lld,%u]"
#define TR8_JSON_ARGS(s) (s)->act, (s)->pos, (unsigned)(s)->pat, (long long)(s)->now, (unsigned)(s)->pat0

#ifndef TR8_NO_FILE
#include <errno.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

static inline void tr8_close(tr8_t *s)
{
    if (s->fd >= 0)
        close(s->fd);
    s->fd = -1;
    tr8_halt(s);
}

/* À chaque période, now : CLOCK_MONOTONIC en ns. Jamais bloquant : le fichier est en mémoire, et un tube ou un lien posé à
 * sa place est refusé. Un bloc lu pendant qu'il est écrit a une mauvaise somme : repris à la période suivante. */
static inline void tr8_poll(tr8_t *s, const char *path, int64_t now)
{
    tr8_msg_t in;
    struct stat st;
    if (now - s->t_open >= TR8_OPEN_NS || now < s->t_open) {
        s->t_open = now;
        if (s->fd >= 0 && (fstat(s->fd, &st) != 0 || st.st_nlink == 0))      /* plugin relancé : nouveau fichier */
            tr8_close(s);
        if (s->fd < 0) {
            s->fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
            if (s->fd >= 0 && (fstat(s->fd, &st) != 0 || !S_ISREG(st.st_mode)))
                tr8_close(s);
            if (s->fd >= 0)
                s->have = 0;
        }
    }
    if (s->fd >= 0) {
        if (pread(s->fd, &in, sizeof in, 0) == (ssize_t)sizeof in && (!s->have || in.seq != s->m.seq)
            && fabs((double)now - (double)in.beat) < TR8_STALE_NS)      /* en double : une date extrême ne déborde pas */
            tr8_take(s, &in, now);
        s->live = s->have && fabs((double)now - (double)s->m.beat) < TR8_STALE_NS;
        if (!s->live && !s->lost)
            tr8_halt(s);
    }
    tr8_period(s, now);
}
#endif

#endif
