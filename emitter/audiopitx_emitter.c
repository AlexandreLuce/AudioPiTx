/*
 * audiopitx-emitter : émetteur VBAN pour Raspberry Pi + ADC I2S, avec égaliseur.
 *
 *   ADC (ALSA, S32) -> gain d'entrée -> égaliseur paramétrique 4 bandes + gain général (ou bypass)
 *                   -> égaliseur graphique 10 bandes (plugin, ou bypass) -> paquets VBAN/UDP
 *
 * - Gain d'entrée (-24 à +12 dB) : appliqué avant les vumètres d'entrée et l'égaliseur, même en bypass ; il
 *   rattrape une source trop faible (les cartes ADC n'ont pas de réglage de gain). Le voyant de saturation de
 *   l'entrée s'allume si la carte sature, ou si le gain fait dépasser la pleine échelle.
 * - Chaque bande : gain, fréquence, largeur (Q), « kill » (bande coupée à -40 dB) et bypass
 *   (bande neutre), réglages conservés. Bandes 1 et 4 : plateau ou cloche ; 2 et 3 : cloche.
 * - Lit la carte directement (sans dsnoop ni conversion) par périodes entières : le
 *   processus dort entre deux périodes au lieu de tourner en boucle.
 * - Réglages de l'égaliseur relus à chaud (fichier surveillé toutes les 100 ms), avec
 *   transitions lissées : pas de clic quand on tourne un bouton ou que l'on bascule le bypass.
 * - Égaliseur graphique 10 bandes (31 Hz à 16 kHz, une par octave, ±12 dB), en service tant que le plugin
 *   « Égaliseur 10 bandes » est activé (GEQ_ON, écrit par la page web), avec son propre bypass : les deux
 *   égaliseurs marchent ensemble ou séparément.
 * - Niveau de la sortie dans chaque bande des deux égaliseurs (indicateurs), calculé seulement tant qu'une
 *   page l'affiche (fichier témoin rafraîchi par la page web).
 * - Les deux égaliseurs en bypass, gain d'entrée nul : le signal est transmis tel quel, au bit près (stéréo).
 * - Trame I2S décalée d'un échantillon par le contrôleur du Pi (voies inversées, droite en avance) : reconnue sur
 *   le signal et corrigée avant tout traitement (voir « Trame I2S décalée »).
 * - Écoute depuis la page web, ponts Sendspin, DLNA et Snapcast : tant qu'un fichier « moniteur » (tmpfs) est
 *   rafraîchi, une copie de chaque paquet part aussi vers le port local qu'il indique.
 * - Publie 20 fois par seconde les niveaux d'entrée et de sortie et ses compteurs dans un
 *   petit fichier JSON (tmpfs) lu par la page web : plus besoin d'un second lecteur audio.
 *
 * Compilation : gcc -O2 -Wall -o audiopitx-emitter audiopitx_emitter.c -lasound -lm
 */
#define _GNU_SOURCE
#include <alsa/asoundlib.h>
#include <errno.h>
#include <fcntl.h>
#include <getopt.h>
#include <glob.h>
#include <math.h>
#include <netdb.h>
#include <netinet/in.h>
#include <signal.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#define VERSION          "1.14"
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

/* ------------------------------------------------------------------ Égaliseur */

#define NB      4               /* bandes */
#define NG      10              /* bandes de l'égaliseur graphique */
#define GEQ_Q   1.41            /* une octave de large */
#define KILL_DB (-40.0)         /* niveau d'une bande coupée (« kill ») */

typedef struct {
    int    shelf;               /* 1 = plateau (bandes 1 et 4 seulement), 0 = cloche */
    int    kill;                /* 1 = bande coupée à KILL_DB */
    double gain, freq, q;       /* dB, Hz, largeur */
    int    byp;                 /* 1 = bande neutre (0 dB), réglages conservés */
} band_t;

typedef struct {
    int    bypass;
    double gain;                /* gain général, dB */
    band_t b[NB];
    double in_gain;             /* gain d'entrée, dB (avant l'égaliseur, appliqué aussi en bypass) */
    int    geq_bypass;          /* égaliseur graphique en bypass (indépendant du bypass paramétrique) */
    double geq[NG];             /* gains de l'égaliseur graphique, dB */
    int    geq_on;              /* égaliseur graphique en service : plugin « Égaliseur 10 bandes » activé (écrit par la page) */
} eq_t;

/* Centres des bandes de l'égaliseur graphique (octaves normalisées). */
static const double GEQ_F[NG] = { 31.5, 63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000 };

/* Plages de fréquence de chaque bande ; seules les bandes extrêmes peuvent être en plateau. */
static const struct { double fmin, fmax; int can_shelf; } BAND_LIM[NB] = {
    { 20, 2000, 1 }, { 40, 8000, 0 }, { 200, 16000, 0 }, { 1000, 20000, 1 }
};

static const eq_t EQ_DEFAULT = { 0, 0.0, {
    /* plateau, kill, gain, fréquence, Q, bypass */
    { 1, 0, 0.0, 100.0, 0.71, 0 }, { 0, 0, 0.0, 400.0, 1.0, 0 }, { 0, 0, 0.0, 2500.0, 1.0, 0 }, { 1, 0, 0.0, 8000.0, 0.71, 0 }
}, 0.0, 0, { 0 }, 0 };

#define IN_GAIN_MIN (-24.0)
#define IN_GAIN_MAX 12.0

static double clampd(double v, double lo, double hi) { return v < lo ? lo : v > hi ? hi : v; }

static void eq_sanitize(eq_t *e, double fs)
{
    int i;
    e->bypass = e->bypass ? 1 : 0;
    e->gain   = clampd(e->gain, -24.0, 12.0);
    e->in_gain = clampd(e->in_gain, IN_GAIN_MIN, IN_GAIN_MAX);
    for (i = 0; i < NB; i++) {
        band_t *b = &e->b[i];
        b->shelf = BAND_LIM[i].can_shelf && b->shelf ? 1 : 0;
        b->kill  = b->kill ? 1 : 0;
        b->byp   = b->byp ? 1 : 0;
        b->gain  = clampd(b->gain, -12.0, 12.0);
        b->freq  = clampd(b->freq, BAND_LIM[i].fmin, fmin(BAND_LIM[i].fmax, fs * 0.45));
        b->q     = clampd(b->q, 0.3, b->shelf ? 2.0 : 5.0);   /* plateau : Q > 2 = bosse excessive */
    }
    e->geq_bypass = e->geq_bypass ? 1 : 0;
    e->geq_on = e->geq_on ? 1 : 0;
    for (i = 0; i < NG; i++)                         /* bande au-delà de 0,45 fs (fréquences basses) : neutre */
        e->geq[i] = GEQ_F[i] > fs * 0.45 ? 0.0 : clampd(e->geq[i], -12.0, 12.0);
}

/* Fichier KEY=VALUE (IN_GAIN, EQ_BYPASS, EQ_GAIN, EQ_B1_GAIN, EQ_B1_FREQ, EQ_B1_Q, EQ_B1_KILL, EQ_B1_BYPASS,
 * EQ_B1_SHELF..., GEQ_ON, GEQ_BYPASS, GEQ_1 à GEQ_10).
 * Clés absentes : valeurs par défaut. */
static int eq_load(const char *path, eq_t *e)
{
    FILE *f = fopen(path, "r");
    char line[256];
    if (!f)
        return -1;
    *e = EQ_DEFAULT;
    while (fgets(line, sizeof line, f)) {
        char *k = line, *v, *end, *ke;
        double d;
        while (*k == ' ' || *k == '\t') k++;
        if (*k == '#' || !(v = strchr(k, '=')))
            continue;
        ke = v;
        *v++ = 0;
        while (ke > k && (ke[-1] == ' ' || ke[-1] == '\t')) *--ke = 0;
        if (*v == '"') v++;
        d = strtod(v, &end);
        if (end == v || !isfinite(d))
            continue;
        if (!strcmp(k, "EQ_BYPASS"))
            e->bypass = d != 0;
        else if (!strcmp(k, "EQ_GAIN"))
            e->gain = d;
        else if (!strcmp(k, "IN_GAIN"))
            e->in_gain = d;
        else if (!strcmp(k, "GEQ_BYPASS"))
            e->geq_bypass = d != 0;
        else if (!strcmp(k, "GEQ_ON"))
            e->geq_on = d != 0;
        else if (!strncmp(k, "GEQ_", 4) && k[4] >= '1' && k[4] <= '9') {
            char *ne;
            long n = strtol(k + 4, &ne, 10);
            if (!*ne && n >= 1 && n <= NG)
                e->geq[n - 1] = d;
        }
        else if (!strncmp(k, "EQ_B", 4) && k[4] >= '1' && k[4] < '1' + NB && k[5] == '_') {
            band_t *b = &e->b[k[4] - '1'];
            const char *p = k + 6;
            if      (!strcmp(p, "GAIN"))  b->gain = d;
            else if (!strcmp(p, "FREQ"))  b->freq = d;
            else if (!strcmp(p, "Q"))     b->q = d;
            else if (!strcmp(p, "KILL"))  b->kill = d != 0;
            else if (!strcmp(p, "SHELF")) b->shelf = d != 0;
            else if (!strcmp(p, "BYPASS")) b->byp = d != 0;
        }
    }
    fclose(f);
    return 0;
}

typedef struct { double b0, b1, b2, a1, a2; } coef_t;
typedef struct { double z1, z2; } bq_t;
enum { LOWSHELF, PEAK, HIGHSHELF, BANDPASS, LOWPASS, HIGHPASS };

/* Filtres du « Audio EQ Cookbook » (R. Bristow-Johnson) ; plateaux réglés par Q (0,71 = pente S 1). */
static coef_t design(int type, double fs, double f, double db, double q)
{
    double A = pow(10.0, db / 40.0), w = 2.0 * M_PI * f / fs, c = cos(w), s = sin(w);
    double b0, b1, b2, a0, a1, a2, al = s / (2.0 * q);
    if (type == PEAK) {
        b0 = 1 + al * A; b1 = -2 * c; b2 = 1 - al * A;
        a0 = 1 + al / A; a1 = -2 * c; a2 = 1 - al / A;
    } else if (type == BANDPASS) {                   /* passe-bande, 0 dB au centre (mesure par bande) */
        b0 = al; b1 = 0; b2 = -al;
        a0 = 1 + al; a1 = -2 * c; a2 = 1 - al;
    } else if (type == LOWPASS || type == HIGHPASS) {  /* mesure des bandes en plateau */
        double h = type == LOWPASS ? 1 - c : 1 + c;
        b0 = h / 2; b1 = type == LOWPASS ? h : -h; b2 = h / 2;
        a0 = 1 + al; a1 = -2 * c; a2 = 1 - al;
    } else {
        double sa = 2.0 * sqrt(A) * al;
        if (type == LOWSHELF) {
            b0 = A * ((A + 1) - (A - 1) * c + sa);
            b1 = 2 * A * ((A - 1) - (A + 1) * c);
            b2 = A * ((A + 1) - (A - 1) * c - sa);
            a0 = (A + 1) + (A - 1) * c + sa;
            a1 = -2 * ((A - 1) + (A + 1) * c);
            a2 = (A + 1) + (A - 1) * c - sa;
        } else {
            b0 = A * ((A + 1) + (A - 1) * c + sa);
            b1 = -2 * A * ((A - 1) + (A + 1) * c);
            b2 = A * ((A + 1) + (A - 1) * c - sa);
            a0 = (A + 1) - (A - 1) * c + sa;
            a1 = 2 * ((A - 1) - (A + 1) * c);
            a2 = (A + 1) - (A - 1) * c - sa;
        }
    }
    return (coef_t){ b0 / a0, b1 / a0, b2 / a0, a1 / a0, a2 / a0 };
}

/* Forme directe transposée II, en double : stable et silencieuse même à 30 Hz / 96 kHz. */
static inline double biquad(const coef_t *c, bq_t *s, double x)
{
    double y = c->b0 * x + s->z1;
    s->z1 = c->b1 * x - c->a1 * y + s->z2;
    s->z2 = c->b2 * x - c->a2 * y;
    return y;
}

/* Même filtre sur un bloc des deux voies, en place (mêmes opérations que biquad()).
 * Les deux voies sont indépendantes : calculées ensemble, le processeur (Cortex-A7 du Pi 2, sans
 * exécution dans le désordre) n'attend plus chaque résultat avant le suivant. */
static void biquad_block2(const coef_t *c, bq_t *sl, bq_t *sr, double *xl, double *xr, int n)
{
    const double b0 = c->b0, b1 = c->b1, b2 = c->b2, a1 = c->a1, a2 = c->a2;
    double l1 = sl->z1, l2 = sl->z2, r1 = sr->z1, r2 = sr->z2;
    int i;
    for (i = 0; i < n; i++) {
        double u = xl[i], v = xr[i];
        double yl = b0 * u + l1, yr = b0 * v + r1;
        l1 = b1 * u - a1 * yl + l2;
        r1 = b1 * v - a1 * yr + r2;
        l2 = b2 * u - a2 * yl;
        r2 = b2 * v - a2 * yr;
        xl[i] = yl;
        xr[i] = yr;
    }
    sl->z1 = l1; sl->z2 = l2;
    sr->z1 = r1; sr->z2 = r2;
}

/* Indicateurs : énergie de deux bandes à la fois (chaque filtre de mesure appliqué deux fois). */
static void band_pair(const coef_t *ca, bq_t sa[2], const coef_t *cb, bq_t sb[2], const double *x, int n,
                      double *ea, double *eb)
{
    const double b0 = ca->b0, b1 = ca->b1, b2 = ca->b2, a1 = ca->a1, a2 = ca->a2;
    const double c0 = cb->b0, c1 = cb->b1, c2 = cb->b2, d1 = cb->a1, d2 = cb->a2;
    double p1 = sa[0].z1, p2 = sa[0].z2, q1 = sa[1].z1, q2 = sa[1].z2;
    double r1 = sb[0].z1, r2 = sb[0].z2, s1 = sb[1].z1, s2 = sb[1].z2, acca = 0, accb = 0;
    int i;
    for (i = 0; i < n; i++) {
        double v = x[i];
        double ya = b0 * v + p1, yb = c0 * v + r1;
        p1 = b1 * v - a1 * ya + p2;    r1 = c1 * v - d1 * yb + r2;
        p2 = b2 * v - a2 * ya;         r2 = c2 * v - d2 * yb;
        {
            double za = b0 * ya + q1, zb = c0 * yb + s1;
            q1 = b1 * ya - a1 * za + q2; s1 = c1 * yb - d1 * zb + s2;
            q2 = b2 * ya - a2 * za;    s2 = c2 * yb - d2 * zb;
            acca += za * za;           accb += zb * zb;
        }
    }
    sa[0].z1 = p1; sa[0].z2 = p2; sa[1].z1 = q1; sa[1].z2 = q2;
    sb[0].z1 = r1; sb[0].z2 = r2; sb[1].z1 = s1; sb[1].z2 = s2;
    *ea += acca;
    *eb += accb;
}

typedef struct {
    double fs;
    eq_t   tgt, cur;        /* réglage demandé, réglage appliqué (lissé ; cur.b[].gain inclut le kill) */
    coef_t c[NB];
    bq_t   st[2][NB];
    double gain_lin;        /* gain linéaire appliqué en fin de bloc précédent */
    double in_lin;          /* gain d'entrée linéaire, idem */
    double mix;             /* 0 = bypass, 1 = égaliseur */
    coef_t gc[NG];          /* égaliseur graphique (cloches) */
    bq_t   gst[2][NG];
    double gmix;            /* 0 = bypass, 1 = égaliseur graphique */
    coef_t ac[NG];          /* passe-bandes de mesure (niveau de chaque bande de la sortie), appliqués deux fois */
    bq_t   ast[NG][2];
    int    an;              /* bandes mesurables (centre < 0,45 fs) */
    int    bands_on;        /* niveaux par bande calculés (une page les affiche) */
    coef_t pc[NB];          /* mesure de chaque bande du paramétrique (passe-bande, ou passe-bas / passe-haut en plateau) */
    bq_t   pst[NB][2];
} dsp_t;

static int approach(double *c, double t, double k, double eps)
{
    if (*c == t)
        return 0;
    *c = fabs(t - *c) <= eps ? t : *c + (t - *c) * k;
    return 1;
}

static int approach_log(double *c, double t, double k)
{
    double lc, lt;
    if (*c == t)
        return 0;
    lc = log(*c);
    lt = log(t);
    *c = fabs(lt - lc) < 1e-4 ? t : exp(lc + (lt - lc) * k);
    return 1;
}

static void dsp_design(dsp_t *d)
{
    int i;
    for (i = 0; i < NB; i++) {
        const band_t *b = &d->cur.b[i];
        d->c[i] = design(!b->shelf ? PEAK : i == 0 ? LOWSHELF : HIGHSHELF, d->fs, b->freq, b->gain, b->q);
        /* indicateur de la bande : une octave autour de sa fréquence, ou tout ce que couvre son plateau */
        d->pc[i] = design(!b->shelf ? BANDPASS : i == 0 ? LOWPASS : HIGHPASS, d->fs, fmin(b->freq, d->fs * 0.45),
                          0.0, b->shelf ? M_SQRT1_2 : GEQ_Q);
    }
}

/* Gain que la bande doit atteindre : 0 dB en bypass (filtre neutre), KILL_DB si elle est coupée,
 * sinon celui réglé. */
static double band_target(const band_t *b) { return b->byp ? 0.0 : b->kill ? KILL_DB : b->gain; }

static void geq_design(dsp_t *d, int i)
{
    d->gc[i] = design(PEAK, d->fs, GEQ_F[i], d->cur.geq[i], GEQ_Q);
}

static void dsp_init(dsp_t *d, double fs, const eq_t *e)
{
    int i;
    memset(d, 0, sizeof *d);
    d->fs = fs;
    d->tgt = d->cur = *e;
    for (i = 0; i < NB; i++)
        d->cur.b[i].gain = band_target(&e->b[i]);
    d->gain_lin = pow(10.0, e->gain / 20.0);
    d->in_lin = pow(10.0, e->in_gain / 20.0);
    d->mix = e->bypass ? 0.0 : 1.0;
    d->gmix = e->geq_bypass || !e->geq_on ? 0.0 : 1.0;
    dsp_design(d);
    for (i = 0; i < NG; i++) {
        geq_design(d, i);
        if (GEQ_F[i] <= fs * 0.45) {
            d->ac[i] = design(BANDPASS, fs, GEQ_F[i], 0.0, GEQ_Q);
            d->an = i + 1;
        }
    }
}

/* ------------------------------------------------------------------ Mesures */

typedef struct { double peak, sum; int clip; } meter_t;

typedef struct {
    meter_t in[2], out[2];
    double  band[NG];       /* somme des carrés par bande de l'égaliseur graphique (sortie, G+D)/2 */
    double  pband[NB];      /* idem, bandes de l'égaliseur paramétrique */
    long    frames;
} meters_t;

static double to_db(double x) { return x > 1e-6 ? 20.0 * log10(x) : -120.0; }

/* ------------------------------------------------------------------ Traitement */

/* Traite n trames stéréo (entiers 32 bits normalisés) et écrit la charge utile VBAN. */
#define BLOCK VBAN_MAX_SAMPLES

/* Traite au plus BLOCK trames, par étapes : chaque filtre passe sur tout le bloc. */
static void process_block(dsp_t *d, meters_t *m, const int32_t *in, int n, uint8_t *out, int out_ch, int bits)
{
    const double tau = 0.010 * d->fs;                /* lissage des réglages : ~10 ms */
    const double k = 1.0 - exp(-n / tau);
    const double inv = 1.0 / 2147483648.0;
    double g0, g1, m0, m1, i0, i1, q0, q1, xb[2][BLOCK], yb[2][BLOCK];
    int i, j, ch, exact, changed = 0, ga[NG], gn = 0;

    for (i = 0; i < NB; i++) {
        band_t *c = &d->cur.b[i];
        const band_t *t = &d->tgt.b[i];
        /* changement plateau <-> cloche : la bande repasse par 0 dB (filtre neutre) avant de
         * changer de forme, puis rejoint son gain : aucun saut de coefficients audible */
        int retype = c->shelf != t->shelf;
        changed |= approach(&c->gain, retype ? 0.0 : band_target(t), k, 0.005);
        if (retype && c->gain == 0.0) {
            c->shelf = t->shelf;
            changed = 1;
        }
        changed |= approach_log(&c->freq, t->freq, k);
        changed |= approach_log(&c->q, t->q, k);
    }
    if (changed)
        dsp_design(d);
    approach(&d->cur.gain, d->tgt.gain, k, 0.005);
    approach(&d->cur.in_gain, d->tgt.in_gain, k, 0.005);
    for (j = 0; j < NG; j++) {
        if (approach(&d->cur.geq[j], d->tgt.geq[j], k, 0.005))
            geq_design(d, j);
        if (d->cur.geq[j] != 0.0)                    /* bande à 0 dB : neutre, pas calculée */
            ga[gn++] = j;
        else                                         /* repartira de zéro, sans état périmé */
            d->gst[0][j] = d->gst[1][j] = (bq_t){ 0, 0 };
    }

    g0 = d->gain_lin;
    g1 = pow(10.0, d->cur.gain / 20.0);
    i0 = d->in_lin;
    i1 = d->cur.in_gain == 0.0 ? 1.0 : pow(10.0, d->cur.in_gain / 20.0);
    m0 = d->mix;                                     /* fondu enchaîné bypass ~20 ms */
    m1 = d->tgt.bypass ? fmax(0.0, m0 - n / (0.020 * d->fs)) : fmin(1.0, m0 + n / (0.020 * d->fs));
    q0 = d->gmix;                                    /* idem pour l'égaliseur graphique */
    q1 = d->tgt.geq_bypass || !d->tgt.geq_on ? fmax(0.0, q0 - n / (0.020 * d->fs)) : fmin(1.0, q0 + n / (0.020 * d->fs));
    if (q0 == 0.0 && q1 == 0.0) {                    /* en bypass, ou plugin désactivé : pas calculé, repart de zéro */
        gn = 0;
        memset(d->gst, 0, sizeof d->gst);
    }
    /* les deux égaliseurs en bypass (ou le graphique à plat), gain d'entrée nul : copie au bit près */
    exact = m0 == 0.0 && m1 == 0.0 && gn == 0 && out_ch == 2 && i0 == 1.0 && i1 == 1.0;

    /* 1. gain d'entrée et vumètres d'entrée ; xb : signal sec, yb : copie filtrée par le paramétrique.
     * Les filtres tournent aussi en bypass : leur état reste chaud pour le retour. */
    for (i = 0; i < n; i++) {
        double gi = i0 + (i1 - i0) * (i + 1.0) / n;
        for (ch = 0; ch < 2; ch++) {
            double raw = in[2 * i + ch] * inv, x = raw * gi, ax = fabs(x);
            meter_t *mi = &m->in[ch];
            if (ax > mi->peak) mi->peak = ax;
            mi->sum += x * x;
            if (ax >= 0.9999 || fabs(raw) >= 0.9999) mi->clip = 1;   /* carte saturée, ou gain trop fort */
            xb[ch][i] = x;
            yb[ch][i] = x + 1e-18;                   /* évite les nombres dénormalisés */
        }
    }
    /* 2. égaliseur paramétrique et gain général, fondu avec le signal sec (bypass) */
    for (j = 0; j < NB; j++)
        biquad_block2(&d->c[j], &d->st[0][j], &d->st[1][j], yb[0], yb[1], n);
    for (ch = 0; ch < 2; ch++) {
        for (i = 0; i < n; i++) {
            double t = (i + 1.0) / n, g = g0 + (g1 - g0) * t, mx = m0 + (m1 - m0) * t, x = xb[ch][i];
            yb[ch][i] = x + (yb[ch][i] * g - x) * mx;
        }
    }
    /* 3. égaliseur graphique (bandes à 0 dB sautées), fondu de même avec son bypass */
    if (gn) {
        for (ch = 0; ch < 2; ch++)
            for (i = 0; i < n; i++)
                xb[ch][i] = yb[ch][i] + 1e-18;
        for (j = 0; j < gn; j++)
            biquad_block2(&d->gc[ga[j]], &d->gst[0][ga[j]], &d->gst[1][ga[j]], xb[0], xb[1], n);
        for (ch = 0; ch < 2; ch++)
            for (i = 0; i < n; i++)
                yb[ch][i] += (xb[ch][i] - yb[ch][i]) * (q0 + (q1 - q0) * (i + 1.0) / n);
    }
    /* 4. niveau de chaque bande de la sortie (indicateurs), seulement si une page les affiche */
    if (d->bands_on) {
        double dummy = 0;
        for (i = 0; i < n; i++)
            xb[0][i] = 0.5 * (yb[0][i] + yb[1][i]) + 1e-18;
        for (j = 0; j < NB; j += 2)                  /* NB pair : bandes du paramétrique deux par deux */
            band_pair(&d->pc[j], d->pst[j], &d->pc[j + 1], d->pst[j + 1], xb[0], n, &m->pband[j], &m->pband[j + 1]);
        for (j = 0; d->tgt.geq_on && j < d->an; j += 2) {
            if (j + 1 < d->an)
                band_pair(&d->ac[j], d->ast[j], &d->ac[j + 1], d->ast[j + 1], xb[0], n, &m->band[j], &m->band[j + 1]);
            else                             /* nombre impair de bandes : la dernière avec elle-même, sur une copie d'état */
            {
                bq_t tmp[2] = { d->ast[j][0], d->ast[j][1] };
                band_pair(&d->ac[j], d->ast[j], &d->ac[j], tmp, xb[0], n, &m->band[j], &dummy);
            }
        }
    }
    /* 5. mono éventuel, vumètres de sortie, charge utile VBAN */
    for (i = 0; i < n; i++) {
        double y[2] = { yb[0][i], yb[1][i] };
        if (out_ch == 1)
            y[0] = y[1] = 0.5 * (y[0] + y[1]);
        for (ch = 0; ch < 2; ch++) {
            double ay = fabs(y[ch]);
            meter_t *mo = &m->out[ch];
            if (ay > mo->peak) mo->peak = ay;
            mo->sum += y[ch] * y[ch];
            if (ay >= 0.99999) mo->clip = 1;
        }
        for (ch = 0; ch < out_ch; ch++) {
            int32_t v;
            if (bits == 24) {
                if (exact) v = in[2 * i + ch] >> 8;
                else v = (int32_t)lrint(clampd(y[ch] * 8388608.0, -8388608.0, 8388607.0));
                *out++ = v & 0xFF; *out++ = (v >> 8) & 0xFF; *out++ = (v >> 16) & 0xFF;
            } else {
                if (exact) v = in[2 * i + ch] >> 16;
                else v = (int32_t)lrint(clampd(y[ch] * 32768.0, -32768.0, 32767.0));
                *out++ = v & 0xFF; *out++ = (v >> 8) & 0xFF;
            }
        }
    }
    d->gain_lin = g1;
    d->in_lin = i1;
    d->mix = m1;
    d->gmix = q1;
    m->frames += n;
}

static void process(dsp_t *d, meters_t *m, const int32_t *in, int n, uint8_t *out, int out_ch, int bits)
{
    while (n > 0) {
        int k = n > BLOCK ? BLOCK : n;
        process_block(d, m, in, k, out, out_ch, bits);
        in += 2 * k;
        out += k * out_ch * (bits / 8);
        n -= k;
    }
}

/* ------------------------------------------------------------------ ALSA */

/* Tampon (bufsize) : marge contre les débordements si le Pi est momentanément occupé. Période
 * (persize) : quantité lue à chaque réveil, donc retard de capture ; les deux sont indépendants. */
static snd_pcm_t *open_capture(const char *dev, unsigned rate, unsigned bufsize, unsigned persize,
                               snd_pcm_format_t *fmt, snd_pcm_uframes_t *period, snd_pcm_uframes_t *buffer)
{
    static const snd_pcm_format_t fmts[] = { SND_PCM_FORMAT_S32_LE, SND_PCM_FORMAT_S24_LE, SND_PCM_FORMAT_S16_LE };
    snd_pcm_t *h;
    snd_pcm_hw_params_t *hw;
    snd_pcm_sw_params_t *sw;
    unsigned i, r = rate;
    int err;

    if ((err = snd_pcm_open(&h, dev, SND_PCM_STREAM_CAPTURE, 0)) < 0) {
        logmsg("Ouverture de %s impossible : %s", dev, snd_strerror(err));
        return NULL;
    }
    snd_pcm_hw_params_alloca(&hw);
    snd_pcm_hw_params_any(h, hw);
    snd_pcm_hw_params_set_access(h, hw, SND_PCM_ACCESS_RW_INTERLEAVED);
    for (i = 0; i < sizeof fmts / sizeof fmts[0]; i++)
        if (snd_pcm_hw_params_set_format(h, hw, fmts[i]) == 0)
            break;
    if (i == sizeof fmts / sizeof fmts[0]) {
        logmsg("%s : aucun format S32/S24/S16 accepté", dev);
        goto fail;
    }
    *fmt = fmts[i];
    if ((err = snd_pcm_hw_params_set_channels(h, hw, 2)) < 0) {
        logmsg("%s : stéréo refusée : %s", dev, snd_strerror(err));
        goto fail;
    }
    if ((err = snd_pcm_hw_params_set_rate_near(h, hw, &r, 0)) < 0 || r != rate) {
        logmsg("%s : fréquence %u Hz refusée (proposée : %u Hz)", dev, rate, r);
        goto fail;
    }
    *period = persize;
    *buffer = bufsize;
    snd_pcm_hw_params_set_period_size_near(h, hw, period, 0);
    snd_pcm_hw_params_set_buffer_size_near(h, hw, buffer);
    if ((err = snd_pcm_hw_params(h, hw)) < 0) {
        logmsg("%s : paramètres refusés : %s", dev, snd_strerror(err));
        goto fail;
    }
    snd_pcm_hw_params_get_period_size(hw, period, 0);
    snd_pcm_hw_params_get_buffer_size(hw, buffer);

    snd_pcm_sw_params_alloca(&sw);
    snd_pcm_sw_params_current(h, sw);
    snd_pcm_sw_params_set_avail_min(h, sw, *period);
    snd_pcm_sw_params(h, sw);

    if ((err = snd_pcm_prepare(h)) < 0 || (err = snd_pcm_start(h)) < 0) {
        logmsg("%s : démarrage impossible : %s", dev, snd_strerror(err));
        goto fail;
    }
    return h;
fail:
    snd_pcm_close(h);
    return NULL;
}

/* Ramène les échantillons au format entier 32 bits (MSB alignés). */
static void to_s32(const void *raw, int32_t *dst, long samples, snd_pcm_format_t fmt)
{
    long i;
    if (fmt == SND_PCM_FORMAT_S32_LE)
        memcpy(dst, raw, samples * 4);
    else if (fmt == SND_PCM_FORMAT_S24_LE)
        for (i = 0; i < samples; i++) dst[i] = (int32_t)((uint32_t)((const int32_t *)raw)[i] << 8);
    else
        for (i = 0; i < samples; i++) dst[i] = (int32_t)((uint32_t)(uint16_t)((const int16_t *)raw)[i] << 16);
}

/* ------------------------------------------------------------------ Trame I2S décalée
 *
 * Le Pi est esclave I2S (la carte ADC fournit BCK et LRCK). À l'ouverture de la capture (et après un débordement),
 * son contrôleur I2S peut ranger les échantillons en commençant par celui de droite : chaque « trame » reçue est
 * alors (droite n, gauche n+1). Les voies sont inversées et la droite est en avance d'un échantillon (10,4 µs à
 * 96 kHz). Rien ne l'indique côté ALSA ; observé une fois sur 27 démarrages avec une WM8782 (bilan sonore).
 *
 * Détection sur le signal reçu : corrélation des dérivées des deux voies (elles font ressortir les aigus, où un
 * échantillon d'écart se voit) pour des décalages de -1 à 2, par fenêtres de 0,5 s. Une trame décalée donne un pic
 * net exactement centré sur 1 ; une trame juste, sur 0. Un vrai écart entre voies d'une fraction d'échantillon, ou
 * des voies sans rapport, ne donnent pas d'avis. Il faut LR_NEED fenêtres concordantes sur les LR_HIST dernières, et
 * aucune contraire, pour changer d'état. Correction : gauche(n) = droite reçue(n-1), droite(n) = gauche reçue(n),
 * avec un fondu de 20 ms (pas de clic). Une réouverture de la capture repart sans correction (cas le plus
 * fréquent), la détection reprend. */
#define LR_WIN_S   0.5
#define LR_HIST    60          /* fenêtres gardées : 30 s */
#define LR_NEED    10          /* fenêtres concordantes pour changer d'état */
#define LR_MIN_R   0.3         /* corrélation minimale des dérivées */
#define LR_MIN_C   0.01        /* le pic dépasse ses voisins d'au moins autant */
#define LR_MAX_D   0.25        /* sommet interpolé à moins d'un quart d'échantillon du décalage entier */

typedef struct {
    double s[4], el, er;       /* sommes de la fenêtre : décalages -1, 0, 1, 2 ; énergies des dérivées */
    double l1, r1, dl1, dr1, dr2;
    long   n, win;
    signed char hist[LR_HIST];
    int    pos, n_slip, n_ok;
    int    fix;                /* 1 = correction en service */
    double mix, step;          /* fondu vers l'état demandé */
    int32_t prev_r;            /* dernier échantillon droit reçu */
    int    sim;                /* essai : trame décalée simulée (variable AUDIOPITX_TEST_SLIP=1) */
    int32_t sim_r;
    unsigned long switches;
} lrfix_t;

static void lr_reset(lrfix_t *z)
{
    memset(z->s, 0, sizeof z->s);
    z->el = z->er = z->l1 = z->r1 = z->dl1 = z->dr1 = z->dr2 = 0;
    z->n = 0;
    memset(z->hist, 0, sizeof z->hist);
    z->pos = z->n_slip = z->n_ok = 0;
    z->fix = 0;
    z->mix = 0;
}

static void lr_init(lrfix_t *z, unsigned rate)
{
    memset(z, 0, sizeof *z);
    z->win = (long)(rate * LR_WIN_S);
    z->step = 1.0 / (0.020 * rate);
    lr_reset(z);
}

/* Avis d'une fenêtre : 1 = trame décalée, -1 = trame juste, 0 = pas d'avis. */
static int lr_verdict(const double s[4], double el, double er)
{
    double e = sqrt(el * er), r[4], g;
    int k, kmax = 0, res = 0;
    if (!(e > 0))
        return 0;
    for (k = 0; k < 4; k++) {
        r[k] = s[k] / e;
        if (fabs(r[k]) > fabs(r[kmax]))
            kmax = k;
    }
    g = r[kmax] < 0 ? -1.0 : 1.0;                    /* voies en opposition de phase : même règle */
    for (k = 0; k < 4; k++)
        r[k] *= g;
    for (k = 1; k <= 2; k++) {                       /* r[1] : décalage 0, r[2] : décalage 1 */
        double c, den, d;
        if (r[k] < LR_MIN_R || r[k] <= r[k - 1] || r[k] <= r[k + 1])
            continue;
        c = r[k] - fmax(r[k - 1], r[k + 1]);
        den = r[k - 1] - 2 * r[k] + r[k + 1];
        d = den != 0 ? 0.5 * (r[k - 1] - r[k + 1]) / den : 0.0;
        if (c >= LR_MIN_C && fabs(d) <= LR_MAX_D)
            res = k == 2 ? 1 : -1;
    }
    return res;
}

/* Fin de fenêtre : avis gardé, changement d'état si les avis concordent. Renvoie 1 si l'état change. */
static int lr_window(lrfix_t *z)
{
    int v = lr_verdict(z->s, z->el, z->er), old = z->hist[z->pos];
    z->n_slip -= old == 1;
    z->n_ok -= old == -1;
    z->hist[z->pos] = (signed char)v;
    z->n_slip += v == 1;
    z->n_ok += v == -1;
    z->pos = (z->pos + 1) % LR_HIST;
    memset(z->s, 0, sizeof z->s);
    z->el = z->er = 0;
    z->n = 0;
    if (z->n_ok == 0 && z->n_slip >= LR_NEED && !z->fix) {
        z->fix = 1;
    } else if (z->n_slip == 0 && z->n_ok >= LR_NEED && z->fix) {
        z->fix = 0;
    } else
        return 0;
    memset(z->hist, 0, sizeof z->hist);              /* nouveaux avis pour le changement suivant */
    z->n_slip = z->n_ok = 0;
    z->switches++;
    return 1;
}

/* Détecte et corrige sur place n trames stéréo (entiers 32 bits). Renvoie 1 si l'état a changé. */
static int lr_process(lrfix_t *z, int32_t *in, long n)
{
    const double k = 1.0 / 2147483648.0;
    int changed = 0;
    long i;
    for (i = 0; i < n; i++) {
        int32_t L = in[2 * i], R = in[2 * i + 1];
        double l, r, dl, dr, want;
        if (z->sim) {                                /* essai : trame (droite n-1, gauche n) */
            int32_t t = z->sim_r;
            z->sim_r = R;
            R = L;
            L = t;
        }
        l = L * k; r = R * k;
        dl = l - z->l1; dr = r - z->r1;
        z->s[0] += z->dl1 * dr;                      /* gauche(n-1) avec droite(n) : décalage -1 */
        z->s[1] += dl * dr;                          /* décalage 0 */
        z->s[2] += dl * z->dr1;                      /* gauche(n) avec droite(n-1) : décalage 1 */
        z->s[3] += dl * z->dr2;                      /* décalage 2 */
        z->el += dl * dl;
        z->er += dr * dr;
        z->l1 = l; z->r1 = r; z->dl1 = dl; z->dr2 = z->dr1; z->dr1 = dr;
        if (++z->n >= z->win)
            changed |= lr_window(z);
        want = z->fix;
        if (z->mix != want)
            z->mix = want > z->mix ? fmin(want, z->mix + z->step) : fmax(want, z->mix - z->step);
        if (z->mix >= 1.0) {
            in[2 * i] = z->prev_r;
            in[2 * i + 1] = L;
        } else if (z->mix > 0.0) {
            in[2 * i] = (int32_t)lrint(L + (z->prev_r - (double)L) * z->mix);
            in[2 * i + 1] = (int32_t)lrint(R + ((double)L - R) * z->mix);
        } else if (z->sim) {
            in[2 * i] = L;
            in[2 * i + 1] = R;
        }
        z->prev_r = R;
    }
    return changed;
}

/* ------------------------------------------------------------------ Fichiers d'état */

/* Fichier temporaire recréé à chaque fois, sans suivre de lien : /dev/shm est partagé avec les services sans
 * droits (DLNA, Sendspin), qui pourraient y avoir préparé un lien ou un fichier à ce nom. */
static int write_atomic(const char *path, const char *txt, size_t len)
{
    char tmp[512];
    int fd;
    ssize_t w;
    snprintf(tmp, sizeof tmp, "%s.tmp", path);
    unlink(tmp);
    if ((fd = open(tmp, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0644)) < 0)
        return -1;
    w = write(fd, txt, len);
    if (close(fd) != 0 || w != (ssize_t)len) {
        unlink(tmp);
        return -1;
    }
    return rename(tmp, path);
}

typedef struct {
    unsigned long packets, send_err, xruns, drops;   /* drops : paquets VBAN abandonnés, réseau saturé */
    int stall, vban;                                 /* vban : 1 = paquets envoyés à Music Assistant */
    const char *eq_src;
    int mclk, adc;                                   /* SCKI fournie par le Pi (GPIO4) ; carte : 0 inconnue, 1 à quartz, 2 sans */
    int lr_fix;                                      /* trame I2S décalée, corrigée en ce moment */
    unsigned long lr_switches;                       /* changements d'état de la correction */
} stats_t;

static void write_levels(const char *path, meters_t *m, const dsp_t *d, const stats_t *s,
                         unsigned rate, int bits, int out_ch, int fpp,
                         snd_pcm_uframes_t period, snd_pcm_uframes_t buffer, snd_pcm_format_t fmt)
{
    char buf[3200], eqs[1280], bands[256], pbands[96];
    struct timespec ts;
    const eq_t *e = &d->tgt;
    double v[2][2][2];
    int n, io, ch, i, el, on;

    el = snprintf(eqs, sizeof eqs, "{\"bypass\":%d,\"gain\":%.2f,\"in_gain\":%.2f", e->bypass, e->gain, e->in_gain);
    for (i = 0; i < NB && el > 0 && el < (int)sizeof eqs; i++) {
        const band_t *b = &e->b[i];
        el += snprintf(eqs + el, sizeof eqs - el, ",\"b%d_gain\":%.2f,\"b%d_freq\":%.1f,\"b%d_q\":%.3f,\"b%d_kill\":%d,\"b%d_byp\":%d",
                       i + 1, b->gain, i + 1, b->freq, i + 1, b->q, i + 1, b->kill, i + 1, b->byp);
        if (BAND_LIM[i].can_shelf && el < (int)sizeof eqs)
            el += snprintf(eqs + el, sizeof eqs - el, ",\"b%d_shelf\":%d", i + 1, b->shelf);
    }
    if (el > 0 && el < (int)sizeof eqs)
        el += snprintf(eqs + el, sizeof eqs - el, ",\"geq_on\":%d,\"geq_bypass\":%d", e->geq_on, e->geq_bypass);
    for (i = 0; i < NG && el > 0 && el < (int)sizeof eqs; i++)
        el += snprintf(eqs + el, sizeof eqs - el, ",\"geq_%d\":%.2f", i + 1, e->geq[i]);
    if (el <= 0 || el + 2 > (int)sizeof eqs)
        return;
    strcpy(eqs + el, "}");
    /* niveau RMS de chaque bande de la sortie, dBFS (-120 : bande au-delà de 0,45 fs, ou rien) ;
     * null si non calculé (aucune page ne les affiche, ou 10 bandes hors service) */
    on = d->bands_on && e->geq_on;
    el = snprintf(bands, sizeof bands, on ? "[" : "null");
    for (i = 0; on && i < NG && el > 0 && el < (int)sizeof bands; i++)
        el += snprintf(bands + el, sizeof bands - el, "%s%.1f", i ? "," : "",
                       s->stall || !m->frames ? -120.0 : to_db(sqrt(m->band[i] / m->frames)));
    if (el <= 0 || el + 2 > (int)sizeof bands)
        return;
    if (on)
        strcpy(bands + el, "]");
    el = snprintf(pbands, sizeof pbands, d->bands_on ? "[" : "null");
    for (i = 0; d->bands_on && i < NB && el > 0 && el < (int)sizeof pbands; i++)
        el += snprintf(pbands + el, sizeof pbands - el, "%s%.1f", i ? "," : "",
                       s->stall || !m->frames ? -120.0 : to_db(sqrt(m->pband[i] / m->frames)));
    if (el <= 0 || el + 2 > (int)sizeof pbands)
        return;
    if (d->bands_on)
        strcpy(pbands + el, "]");

    for (io = 0; io < 2; io++)
        for (ch = 0; ch < 2; ch++) {
            meter_t *mt = io ? &m->out[ch] : &m->in[ch];
            v[io][ch][0] = s->stall ? -120.0 : to_db(mt->peak);
            v[io][ch][1] = s->stall || !m->frames ? -120.0 : to_db(sqrt(mt->sum / m->frames));
        }
    clock_gettime(CLOCK_REALTIME, &ts);
    n = snprintf(buf, sizeof buf,
        "{\"t\":%.3f,\"pid\":%d,\"version\":\"" VERSION "\",\"rate\":%u,\"bits\":%d,\"ch\":%d,\"fpp\":%d,"
        "\"period\":%lu,\"buffer\":%lu,\"fmt\":\"%s\",\"pk\":%lu,\"err\":%lu,\"drop\":%lu,\"xrun\":%lu,\"stall\":%d,\"mix\":%.3f,"
        "\"vban\":%d,\"mclk\":%d,\"adc\":%d,\"lr_fix\":%d,\"lr_switches\":%lu,\"eq_src\":\"%s\",\"eq\":%s,\"gmix\":%.3f,\"bands\":%s,\"pbands\":%s,"
        "\"in\":[[%.1f,%.1f,%d],[%.1f,%.1f,%d]],\"out\":[[%.1f,%.1f,%d],[%.1f,%.1f,%d]]}\n",
        ts.tv_sec + ts.tv_nsec / 1e9, (int)getpid(), rate, bits, out_ch, fpp,
        (unsigned long)period, (unsigned long)buffer, snd_pcm_format_name(fmt),
        s->packets, s->send_err, s->drops, s->xruns, s->stall, d->mix, s->vban, s->mclk, s->adc, s->lr_fix, s->lr_switches, s->eq_src, eqs, d->gmix, bands, pbands,
        v[0][0][0], v[0][0][1], m->in[0].clip, v[0][1][0], v[0][1][1], m->in[1].clip,
        v[1][0][0], v[1][0][1], m->out[0].clip, v[1][1][0], v[1][1][1], m->out[1].clip);
    if (n > 0 && n < (int)sizeof buf)
        write_atomic(path, buf, n);
    memset(m, 0, sizeof *m);
}

/* Indicateurs du 10 bandes : calculés tant que la page web rafraîchit ce fichier (une page affiche les niveaux). */
/* Fichiers de commande écrits par la page web (root) : dans /run/audiopitx, où seul root écrit */
#define RUN_DIR "/run/audiopitx"
#define BANDS_FLAG RUN_DIR "/bands"
static int bands_wanted(const char *path)
{
    struct stat st;
    struct timespec now;
    if (!path || stat(path, &st) != 0)
        return 0;
    clock_gettime(CLOCK_REALTIME, &now);
    return now.tv_sec - st.st_mtim.tv_sec <= 3;
}

/* Fichier d'égaliseur en vigueur : réglage « en direct » (tmpfs) sinon réglage enregistré. */
typedef struct { struct stat st; int which; } eqwatch_t;

static int eq_poll(eqwatch_t *w, const char *live, const char *saved, double fs, eq_t *e, const char **src)
{
    struct stat st;
    int which = 0;
    const char *path = NULL;
    eq_t ne;

    if (stat(live, &st) == 0) { which = 1; path = live; }
    else if (stat(saved, &st) == 0) { which = 2; path = saved; }
    if (which == w->which && (!which || (st.st_ino == w->st.st_ino && st.st_size == w->st.st_size
            && st.st_mtim.tv_sec == w->st.st_mtim.tv_sec && st.st_mtim.tv_nsec == w->st.st_mtim.tv_nsec)))
        return 0;
    w->which = which;
    if (which)
        w->st = st;
    ne = EQ_DEFAULT;
    if (path && eq_load(path, &ne) < 0)
        ne = EQ_DEFAULT;
    eq_sanitize(&ne, fs);
    *e = ne;
    *src = which == 1 ? "live" : which == 2 ? "saved" : "default";
    return 1;
}

/* Marche / arrêt du flux VBAN en direct (page web) : le fichier contient 0 ou 1 et n'est relu que s'il change.
 * Arrêté, l'émetteur continue de capturer et d'égaliser : écoute, Sendspin, DLNA, Snapcast et plugins ne sont pas
 * coupés. */
typedef struct { struct timespec mt; ino_t ino; int seen; } fwatch_t;

static int vban_poll(fwatch_t *w, const char *path, int *on)
{
    struct stat st;
    FILE *f;
    int c;

    if (stat(path, &st) != 0) {
        w->seen = 0;
        return 0;
    }
    if (w->seen && st.st_ino == w->ino && st.st_mtim.tv_sec == w->mt.tv_sec && st.st_mtim.tv_nsec == w->mt.tv_nsec)
        return 0;
    w->seen = 1;
    w->ino = st.st_ino;
    w->mt = st.st_mtim;
    if (!(f = fopen(path, "r")))
        return 0;
    c = fgetc(f);
    fclose(f);
    if ((c != '0' && c != '1') || (c == '1') == *on)
        return 0;
    *on = c == '1';
    return 1;
}

/* Copies locales du flux : écoute depuis la page web, ponts Sendspin, DLNA et Snapcast, plugins. Chaque
 * demandeur écrit dans son fichier (tmpfs) le port UDP local où il attend une copie des paquets, et le rafraîchit
 * chaque seconde tant qu'il en a besoin. Fichier absent ou plus vieux que 3 s : plus de copie.
 * Les fichiers des plugins (/run/audiopitx-plugin-ID/monitor) sont découverts toutes les 0,5 s. Ces fichiers
 * viennent de services sans droits : lus seulement s'ils sont ordinaires (ni lien, ni tube nommé, dont
 * l'ouverture bloquerait l'émetteur). */
#define MAX_MONITORS 6
#define SNAPCAST_MONITOR "/run/audiopitx-snapcast/monitor"   /* dossier propre au service Snapcast */
#define VBAN_LIVE RUN_DIR "/vban"
#define MAX_PLUGIN_MONITORS 8
#define PLUGIN_MONITORS "/run/audiopitx-plugin-*/monitor"   /* dossier propre à chaque plugin */
typedef struct { const char *path; int sock, port, dyn; struct sockaddr_in addr; } monitor_t;

static void monitor_poll(monitor_t *m)
{
    const char *path = m->path;
    struct stat st;
    int port = 0, fd;
    char buf[16];
    ssize_t n;
    if (lstat(path, &st) == 0 && S_ISREG(st.st_mode) && time(NULL) - st.st_mtime < 3
            && (fd = open(path, O_RDONLY | O_NOFOLLOW | O_NONBLOCK)) >= 0) {
        if (fstat(fd, &st) == 0 && S_ISREG(st.st_mode) && (n = read(fd, buf, sizeof buf - 1)) > 0) {
            buf[n] = 0;
            if (sscanf(buf, "%d", &port) != 1 || port < 1 || port > 65535)
                port = 0;
        }
        close(fd);
    }
    if (port == m->port)
        return;
    if (!port && m->sock >= 0 && m->dyn) {          /* plugin parti : emplacement libéré après ce message */
        close(m->sock);
        m->sock = -1;
    }
    if (port && m->sock < 0)
        m->sock = socket(AF_INET, SOCK_DGRAM, 0);
    if (port && m->sock < 0)
        port = 0;
    m->port = port;
    memset(&m->addr, 0, sizeof m->addr);
    m->addr.sin_family = AF_INET;
    m->addr.sin_port = htons((uint16_t)port);
    m->addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    if (port)
        logmsg("Copie du flux vers le port local %d (%s)", port, path);
    else
        logmsg("Copie du flux terminée (%s)", path);
}

/* Nouveaux fichiers de plugins : chacun prend un emplacement libre (path == NULL). */
static void monitor_scan(monitor_t *dyn, int n, const char *pattern)
{
    glob_t g;
    size_t i;
    int k, have;

    if (glob(pattern, GLOB_NOSORT, NULL, &g) != 0) {
        globfree(&g);
        return;
    }
    for (i = 0; i < g.gl_pathc; i++) {
        for (have = 0, k = 0; k < n && !have; k++)
            have = dyn[k].path && !strcmp(dyn[k].path, g.gl_pathv[i]);
        for (k = 0; k < n && !have; k++)
            if (!dyn[k].path && (dyn[k].path = strdup(g.gl_pathv[i])) != NULL) {
                dyn[k].port = 0;
                dyn[k].sock = -1;
                have = 1;
            }
    }
    globfree(&g);
}

/* Relit chaque demande ; un emplacement de plugin sans copie en cours est libéré (fichier périmé ou effacé). */
static void monitors_poll(monitor_t *mon, int n)
{
    int m;
    for (m = 0; m < n; m++) {
        if (!mon[m].path)
            continue;
        monitor_poll(&mon[m]);
        if (mon[m].dyn && !mon[m].port) {
            free((char *)mon[m].path);
            mon[m].path = NULL;
        }
    }
}

/* ------------------------------------------------------------------ Horloge SCKI (carte sans quartz) */

/* Carte ADC sans quartz (PCM1802 en maître 256 fs) : le Pi lui fournit son horloge système, SCKI = 256 x la
 * fréquence d'échantillonnage, sur GPIO4 (GPCLK0, broche 7) ; la carte en tire BCK et LRCK, le Pi reste
 * esclave I2S. Horloge programmée ici, directement dans le gestionnaire d'horloges (/dev/mem) : le pilote
 * d'horloges du noyau choisit lui-même la source la plus juste, souvent PLLH, l'horloge HDMI, qui change
 * avec l'écran branché. On impose PLLD (fixe : 500 MHz sur Pi 2 et 3, 750 MHz sur Pi 4), divisée par un
 * diviseur fractionnaire (MASH 1). Pi 2, 3, 4, Zero 2 W, CM3, CM4 ; pas le Pi 5 (horloges sur le RP1). */
#define CM_GP0CTL   (0x70 / 4)                       /* registres GPCLK0, page 0x101000 */
#define CM_GP0DIV   (0x74 / 4)
#define CM_PASSWD   0x5a000000u
#define CM_ENAB     (1u << 4)
#define CM_BUSY     (1u << 7)
#define CM_MASH1    (1u << 9)
#define CM_SRC_PLLD 6u

static volatile uint32_t *cm_regs, *gpio_regs;
static uint32_t mclk_div;                            /* diviseur 12.12 bits */
static double mclk_hz;
static int mclk_running;

static uint32_t dt_cell(const unsigned char *p) { return (uint32_t)p[0] << 24 | p[1] << 16 | p[2] << 8 | p[3]; }

static int read_small(const char *path, unsigned char *buf, int size)
{
    FILE *f = fopen(path, "rb");
    int n;
    if (!f)
        return -1;
    n = (int)fread(buf, 1, size - 1, f);
    fclose(f);
    buf[n < 0 ? 0 : n] = 0;
    return n;
}

/* Prépare SCKI = 256 x rate (registres, diviseur), sans la démarrer. Renvoie 0, ou -1 avec la raison dans why. */
static int mclk_init(unsigned rate, char *why, size_t len)
{
    unsigned char buf[256];
    uint32_t base;
    double plld = 0;
    uint64_t div;
    void *cm, *gp;
    int n, fd, i, bcm2711;

    /* Adresse des périphériques vue du processeur : /soc/ranges, comme bcm_host_get_peripheral_address() */
    n = read_small("/proc/device-tree/soc/ranges", buf, sizeof buf);
    if (n < 12 || dt_cell(buf) != 0x7e000000) {
        snprintf(why, len, "modèle non pris en charge (Raspberry Pi 2, 3 ou 4 seulement, pas le Pi 5)");
        return -1;
    }
    base = dt_cell(buf + 4) ? dt_cell(buf + 4) : dt_cell(buf + 8);
    n = read_small("/proc/device-tree/compatible", buf, sizeof buf);
    for (i = 0, bcm2711 = 0; i < n; i += (int)strlen((char *)buf + i) + 1)
        bcm2711 |= !strcmp((char *)buf + i, "brcm,bcm2711");
    if (read_small("/sys/kernel/debug/clk/plld_per/clk_rate", buf, sizeof buf) > 0)
        plld = strtod((char *)buf, NULL);            /* fréquence exacte, si debugfs est monté */
    if (plld < 1e8)
        plld = bcm2711 ? 750e6 : 500e6;

    div = (uint64_t)(plld * 4096.0 / (256.0 * rate) + 0.5);
    if (div < (2u << 12) || div >= (1u << 24)) {
        snprintf(why, len, "%u Hz impossible", 256 * rate);
        return -1;
    }
    if ((fd = open("/dev/mem", O_RDWR | O_SYNC)) < 0) {
        snprintf(why, len, "/dev/mem : %s (droits root nécessaires)", strerror(errno));
        return -1;
    }
    cm = mmap(NULL, 4096, PROT_READ | PROT_WRITE, MAP_SHARED, fd, base + 0x101000);
    gp = mmap(NULL, 4096, PROT_READ | PROT_WRITE, MAP_SHARED, fd, base + 0x200000);
    close(fd);
    if (cm == MAP_FAILED || gp == MAP_FAILED) {
        snprintf(why, len, "accès aux registres refusé : %s", strerror(errno));
        return -1;
    }
    cm_regs = cm;
    gpio_regs = gp;
    mclk_div = (uint32_t)div;
    mclk_hz = plld * 4096.0 / div;
    return 0;
}

static int mclk_halt(void)                           /* arrêt en fin de cycle ; 0 si arrêtée */
{
    int i;
    cm_regs[CM_GP0CTL] = CM_PASSWD | (cm_regs[CM_GP0CTL] & 0xfff & ~CM_ENAB);
    for (i = 0; i < 100 && (cm_regs[CM_GP0CTL] & CM_BUSY); i++)
        usleep(100);
    return cm_regs[CM_GP0CTL] & CM_BUSY ? -1 : 0;
}

static void mclk_off(void)
{
    if (!cm_regs || !mclk_running)
        return;
    gpio_regs[0] &= ~(7u << 12);                     /* GPIO4 rendu en entrée */
    mclk_halt();
    mclk_running = 0;
}

/* Démarre SCKI sur GPIO4 (ordre du BCM2835 : arrêt, diviseur, source et MASH, puis mise en marche). */
static int mclk_on(void)
{
    if (!cm_regs)
        return -1;
    if (mclk_halt() < 0) {
        logmsg("Horloge SCKI : GPCLK0 ne s'arrête pas");
        return -1;
    }
    cm_regs[CM_GP0DIV] = CM_PASSWD | mclk_div;
    cm_regs[CM_GP0CTL] = CM_PASSWD | CM_MASH1 | CM_SRC_PLLD;
    usleep(10);
    cm_regs[CM_GP0CTL] = CM_PASSWD | CM_MASH1 | CM_SRC_PLLD | CM_ENAB;
    gpio_regs[0] = (gpio_regs[0] & ~(7u << 12)) | (4u << 12);   /* GPIO4 en ALT0 : GPCLK0 */
    mclk_running = 1;
    usleep(50000);                                   /* la carte démarre : remise à zéro, puis BCK et LRCK */
    return 0;
}

/* Ferme et rouvre la capture (horloges de la carte changées : le contrôleur I2S repart d'une trame entière).
 * Mêmes réglages, donc même période et même tampon ; NULL si la carte refuse. */
static snd_pcm_t *reopen_capture(snd_pcm_t *pcm, const char *dev, unsigned rate, unsigned bufsize, unsigned persize,
                                 snd_pcm_format_t fmt, snd_pcm_uframes_t period, snd_pcm_uframes_t buffer)
{
    snd_pcm_format_t f;
    snd_pcm_uframes_t p, b;
    snd_pcm_close(pcm);
    pcm = open_capture(dev, rate, bufsize, persize, &f, &p, &b);
    if (pcm && (f != fmt || p != period || b != buffer)) {
        logmsg("%s : réglages changés à la réouverture : redémarrage de l'émetteur", dev);
        snd_pcm_close(pcm);
        pcm = NULL;
    }
    return pcm;
}

/* ------------------------------------------------------------------ Programme */

static void usage(void)
{
    printf("audiopitx-emitter " VERSION " : émetteur VBAN avec égaliseur\n\n"
           "  -i IP       destination (obligatoire)\n"
           "  -p PORT     port UDP (6980)\n"
           "  -s NOM      nom du flux, 16 caractères max (obligatoire)\n"
           "  -d DEV      périphérique ALSA de capture (hw:CARD=I2SADC,DEV=0)\n"
           "  -r HZ       fréquence (48000)\n"
           "  -n 1|2      canaux transmis (2)\n"
           "  -f 16I|24I  format transmis (16I)\n"
           "  -x TRAMES   tampon ALSA en trames (1024) : marge contre les débordements\n"
           "  -P TRAMES   période ALSA en trames, lue à chaque réveil (0 = auto : 256, au plus tampon / 2) ;\n"
           "              plus petite = moins de retard à la capture\n"
           "  -e FICHIER  réglage d'égaliseur en direct (" RUN_DIR "/eq)\n"
           "  -E FICHIER  réglage d'égaliseur enregistré (/etc/default/audiopitx-eq)\n"
           "  -L FICHIER  niveaux et compteurs, JSON (/dev/shm/audiopitx-level)\n"
           "  -M FICHIER  demande de copie locale du flux, répétable\n"
           "              (" RUN_DIR "/monitor : page web, /dev/shm/audiopitx-monitor-sendspin : Sendspin,\n"
           "               /dev/shm/audiopitx-monitor-dlna : DLNA, " SNAPCAST_MONITOR " : Snapcast)\n"
           "  -V 0|1      flux VBAN arrêté (0) ou en marche (1, défaut) au démarrage ; ensuite, marche / arrêt\n"
           "              en direct par le fichier " VBAN_LIVE " (0 ou 1, écrit par la page web)\n"
           "  -G MOTIF    demandes des plugins, découvertes au fil de l'eau (" PLUGIN_MONITORS ") ;\n"
           "              « - » : aucune\n"
           "  -k auto|0|1 carte ADC : auto (défaut) = détectée ; 0 = à quartz (elle fournit ses horloges) ;\n"
           "              1 = sans quartz (PCM1802 en maître 256 fs) : horloge système SCKI = 256 x fréquence\n"
           "              fournie par le Pi sur GPIO4 (GPCLK0, broche 7) ; Pi 2, 3 et 4\n");
}

int main(int argc, char **argv)
{
    const char *ip = NULL, *stream = NULL, *dev = "hw:CARD=I2SADC,DEV=0";
    const char *eq_live = RUN_DIR "/eq", *eq_saved = "/etc/default/audiopitx-eq", *lvl = "/dev/shm/audiopitx-level";
    const char *port = "6980", *plugin_glob = PLUGIN_MONITORS;
    unsigned rate = 48000, bufsize = 1024, persize = 0;
    int out_ch = 2, bits = 16, mclk = 2, adc = 0, verifying = 0, stall_logged = 0, c, sr_idx = -1, sock, fpp, frame_bytes, pkt_frames = 0;
    struct addrinfo hints, *ai;
    struct sigaction sa;
    snd_pcm_t *pcm;
    snd_pcm_format_t fmt;
    snd_pcm_uframes_t period, buffer;
    uint8_t pkt[VBAN_MAX_PACKET];
    uint32_t nu = 0;
    void *raw;
    int32_t *cap;
    dsp_t dsp;
    meters_t meters;
    stats_t stats = { 0, 0, 0, 0, 0, 1, "default", 0, 0, 0, 0 };
    lrfix_t lrz;
    fwatch_t vwatch;
    eqwatch_t watch;
    monitor_t mon[MAX_MONITORS + MAX_PLUGIN_MONITORS];
    int n_mon = 0, n_all, m;
    eq_t eq;
    long since_eq = 0, level_every, eq_every, scans = 0;
    unsigned i;

    setvbuf(stderr, NULL, _IOLBF, 0);
    while ((c = getopt(argc, argv, "i:p:s:d:r:n:f:x:P:e:E:L:M:G:V:k:l:b:h")) != -1) {
        switch (c) {
        case 'i': ip = optarg; break;
        case 'p': port = optarg; break;
        case 's': stream = optarg; break;
        case 'd': dev = optarg; break;
        case 'r': rate = (unsigned)atoi(optarg); break;
        case 'n': out_ch = atoi(optarg) == 1 ? 1 : 2; break;
        case 'f': bits = !strcmp(optarg, "24I") ? 24 : 16; break;
        case 'x': bufsize = (unsigned)atoi(optarg); break;
        case 'P': persize = (unsigned)atoi(optarg); break;   /* vide ou 0 : automatique */
        case 'e': eq_live = optarg; break;
        case 'E': eq_saved = optarg; break;
        case 'L': lvl = optarg; break;
        case 'M':
            if (n_mon < MAX_MONITORS) mon[n_mon++].path = optarg;
            break;
        case 'V': stats.vban = strcmp(optarg, "0") != 0; break;   /* vide : en marche */
        case 'k': mclk = !strcmp(optarg, "0") ? 0 : !strcmp(optarg, "1") ? 1 : 2; break;   /* 2 : détection */
        case 'G': plugin_glob = strcmp(optarg, "-") ? optarg : NULL; break;
        case 'l': case 'b': break;                   /* compatibilité avec vban_emitter */
        default: usage(); return 2;
        }
    }
    if (!ip || !stream || !*stream) {
        usage();
        return 2;
    }
    if (!n_mon) {
        mon[n_mon++].path = RUN_DIR "/monitor";
        mon[n_mon++].path = "/dev/shm/audiopitx-monitor-sendspin";
        mon[n_mon++].path = "/dev/shm/audiopitx-monitor-dlna";
        mon[n_mon++].path = SNAPCAST_MONITOR;
    }
    n_all = n_mon + (plugin_glob ? MAX_PLUGIN_MONITORS : 0);
    for (m = 0; m < n_all; m++) {
        if (m >= n_mon)
            mon[m].path = NULL;                      /* emplacement de plugin libre */
        mon[m].dyn = m >= n_mon;
        mon[m].sock = -1;
        mon[m].port = 0;
    }
    for (i = 0; i < sizeof SR_LIST / sizeof SR_LIST[0]; i++)
        if (SR_LIST[i] == (long)rate)
            sr_idx = (int)i;
    if (sr_idx < 0) {
        logmsg("Fréquence %u Hz non prévue par VBAN", rate);
        return 2;
    }
    if (bufsize < 256) bufsize = 256;
    if (bufsize > 16384) bufsize = 16384;
    if (!persize) persize = 256;                     /* ~ un paquet VBAN : 2,7 ms à 96 kHz, 5,3 ms à 48 kHz */
    if (persize < 64) persize = 64;
    if (persize > bufsize / 2) persize = bufsize / 2;

    memset(&sa, 0, sizeof sa);
    sa.sa_handler = on_signal;                       /* sans SA_RESTART : interrompt l'attente ALSA */
    sigaction(SIGTERM, &sa, NULL);
    sigaction(SIGINT, &sa, NULL);
    signal(SIGPIPE, SIG_IGN);

    memset(&hints, 0, sizeof hints);
    hints.ai_family = AF_INET;
    hints.ai_socktype = SOCK_DGRAM;
    /* Destination VBAN. Flux arrêté : une adresse introuvable n'empêche pas les autres flux de tourner
     * (remise en marche : l'émetteur redémarre pour la chercher de nouveau). */
    sock = -1;
    if ((c = getaddrinfo(ip, port, &hints, &ai)) != 0) {
        logmsg("Adresse %s:%s introuvable : %s", ip, port, gai_strerror(c));
        if (stats.vban)
            return 1;
    } else {
        sock = socket(ai->ai_family, ai->ai_socktype, ai->ai_protocol);
        if (sock < 0 || connect(sock, ai->ai_addr, ai->ai_addrlen) < 0) {
            logmsg("Socket UDP vers %s:%s : %s", ip, port, strerror(errno));
            if (stats.vban)
                return 1;
            if (sock >= 0)
                close(sock);
            sock = -1;
        }
        freeaddrinfo(ai);
    }
    unlink(VBAN_LIVE);                               /* au démarrage, -V (réglage enregistré) fait foi */
    memset(&vwatch, 0, sizeof vwatch);

    /* Carte ADC. mclk : 0 = à quartz, 1 = sans quartz (SCKI fournie par le Pi), 2 = détection : la capture
     * démarre sans horloge ; pas d'échantillon en 1 s : SCKI sur GPIO4 ; des échantillons arrivent alors :
     * SCKI arrêtée un instant pour vérifier qu'ils viennent bien d'elle (une carte à quartz branchée entre-temps
     * continuerait). adc : 0 = inconnue, 1 = à quartz, 2 = sans quartz. */
    if (mclk) {
        char why[160];
        if (mclk_init(rate, why, sizeof why) < 0) {
            logmsg(mclk == 1 ? "Horloge SCKI (carte sans quartz) : %s" : "Détection d'une carte sans quartz impossible : %s ; carte à quartz attendue", why);
            if (mclk == 1)
                return 1;
            mclk = 0;
        } else if (mclk == 1) {
            if (mclk_on() < 0)
                return 1;
            adc = 2;
            logmsg("Carte ADC sans quartz (réglage) : horloge SCKI %.4f MHz sur GPIO4, PLLD / %.4f", mclk_hz / 1e6, mclk_div / 4096.0);
        }
    }
    if (!mclk)
        adc = 1;
    pcm = open_capture(dev, rate, bufsize, persize, &fmt, &period, &buffer);
    if (!pcm) {
        mclk_off();
        return 1;
    }
    stats.mclk = mclk_running;
    stats.adc = adc;

    frame_bytes = (bits / 8) * out_ch;
    fpp = VBAN_MAX_DATA / frame_bytes;
    if (fpp > VBAN_MAX_SAMPLES)
        fpp = VBAN_MAX_SAMPLES;

    memset(pkt, 0, sizeof pkt);
    memcpy(pkt, "VBAN", 4);
    pkt[4] = (uint8_t)sr_idx;                        /* protocole audio (0) | fréquence */
    pkt[5] = (uint8_t)(fpp - 1);
    pkt[6] = (uint8_t)(out_ch - 1);
    pkt[7] = bits == 24 ? 2 : 1;                     /* PCM, entiers 24 ou 16 bits */
    strncpy((char *)pkt + 8, stream, 16);

    memset(&watch, 0, sizeof watch);
    watch.which = -1;                                /* force la première lecture */
    eq = EQ_DEFAULT;
    eq_poll(&watch, eq_live, eq_saved, rate, &eq, &stats.eq_src);
    dsp_init(&dsp, rate, &eq);
    memset(&meters, 0, sizeof meters);
    level_every = rate / 20;                         /* niveaux : 20 fois par seconde */
    eq_every = rate / 10;                            /* réglages : relus toutes les 100 ms */

    lr_init(&lrz, rate);
    lrz.sim = getenv("AUDIOPITX_TEST_SLIP") && !strcmp(getenv("AUDIOPITX_TEST_SLIP"), "1");
    if (lrz.sim)
        logmsg("Essai : trame I2S décalée simulée (AUDIOPITX_TEST_SLIP=1)");
    raw = malloc(period * 2 * 4);
    cap = malloc(period * 2 * sizeof(int32_t));
    if (!raw || !cap)
        return 1;

    logmsg("audiopitx-emitter " VERSION " : %s %s %u Hz -> %s:%s « %.16s », %d bits, %d canal(aux), "
           "%d trames/paquet, période %lu, tampon %lu, égaliseur %s (%s)%s",
           dev, snd_pcm_format_name(fmt), rate, ip, port, stream, bits, out_ch, fpp,
           (unsigned long)period, (unsigned long)buffer, eq.bypass ? "en bypass" : "actif", stats.eq_src,
           stats.vban ? "" : ", flux VBAN arrêté");

    while (running) {
        snd_pcm_sframes_t got;
        long off = 0;
        int w = snd_pcm_wait(pcm, 1000);
        if (!running)
            break;
        if (w == 0) {                                /* aucune trame en 1 s : pas d'horloge I2S */
            int acted = 0;
            if (mclk == 2 && verifying) {            /* SCKI arrêtée, plus rien : la carte en a besoin */
                verifying = 0;
                adc = 2;
                acted = mclk_on() == 0;
                logmsg("Carte ADC sans quartz détectée (PCM1802) : horloge SCKI %.4f MHz sur GPIO4, PLLD / %.4f",
                       mclk_hz / 1e6, mclk_div / 4096.0);
            } else if (mclk == 2 && !mclk_running) { /* pas d'horloge de la carte : essai avec SCKI */
                acted = mclk_on() == 0;
            }
            if (acted && !(pcm = reopen_capture(pcm, dev, rate, bufsize, persize, fmt, period, buffer)))
                break;
            if (acted)
                lr_reset(&lrz);                      /* nouvelle capture : alignement à revoir */
            if (!acted && !stall_logged) {
                logmsg(mclk == 1 ? "Aucun échantillon reçu depuis 1 s : carte PCM1802 en maître 256 fs (MODE0 et MODE1 à 1), alimentée, POW à 3,3 V, SCKI sur la broche 7 ?"
                       : mclk == 2 ? "Aucun échantillon reçu depuis 1 s, avec ou sans horloge SCKI : carte ADC branchée et alimentée ? (à quartz : mode maître ; PCM1802 : maître 256 fs, POW à 3,3 V, SCKI sur la broche 7)"
                                   : "Aucun échantillon reçu depuis 1 s : la carte ADC fournit-elle les horloges (mode maître) ?");
                stall_logged = 1;
            }
            stats.stall = 1;
            stats.mclk = mclk_running;
            stats.adc = adc;
            memset(&meters, 0, sizeof meters);
            write_levels(lvl, &meters, &dsp, &stats, rate, bits, out_ch, fpp, period, buffer, fmt);
            if (eq_poll(&watch, eq_live, eq_saved, rate, &eq, &stats.eq_src))
                dsp.tgt = eq;
            dsp.bands_on = bands_wanted(BANDS_FLAG);
            if (plugin_glob)                         /* sans signal : réveil chaque seconde */
                monitor_scan(mon + n_mon, MAX_PLUGIN_MONITORS, plugin_glob);
            monitors_poll(mon, n_all);
            if (vban_poll(&vwatch, VBAN_LIVE, &stats.vban)) {
                logmsg(stats.vban ? "Flux VBAN remis en marche" : "Flux VBAN arrêté (écoute, Sendspin, DLNA, Snapcast et plugins continuent)");
                if (stats.vban && sock < 0) {
                    logmsg("Destination VBAN %s introuvable au démarrage : redémarrage de l'émetteur", ip);
                    running = 0;
                }
            }
            continue;
        }
        got = w < 0 ? w : snd_pcm_readi(pcm, raw, period);
        if (got == -EAGAIN || got == -EINTR)
            continue;
        if (got < 0) {
            if (got == -EPIPE && stats.xruns++ % 100 == 0)
                logmsg("Débordement du tampon de capture (%lu) : augmenter le tampon ALSA", stats.xruns);
            if ((c = snd_pcm_recover(pcm, (int)got, 1)) < 0 || (c = snd_pcm_start(pcm)) < 0) {
                logmsg("Capture interrompue : %s", snd_strerror(c));
                break;
            }
            lr_reset(&lrz);                          /* contrôleur I2S relancé : alignement à revoir */
            continue;
        }
        if (mclk == 2 && !mclk_running && (adc != 1 || verifying)) {   /* échantillons sans SCKI : à quartz */
            logmsg("Carte ADC à quartz détectée : elle fournit ses horloges%s", verifying ? " (horloge SCKI arrêtée)" : "");
            adc = 1;
            verifying = 0;
        } else if (mclk == 2 && mclk_running && adc != 2) {   /* échantillons avec SCKI : vérification */
            mclk_off();
            verifying = 1;
            if (!(pcm = reopen_capture(pcm, dev, rate, bufsize, persize, fmt, period, buffer)))
                break;
            lr_reset(&lrz);
            continue;
        }
        if (stall_logged)
            logmsg("Échantillons reçus : émission en cours");
        stall_logged = 0;
        stats.stall = 0;
        stats.mclk = mclk_running;
        stats.adc = adc;
        to_s32(raw, cap, got * 2, fmt);
        if (lr_process(&lrz, cap, got))
            logmsg(lrz.fix ? "Trame I2S décalée d'un échantillon (voies gauche et droite inversées) : corrigée"
                           : "Trame I2S de nouveau alignée : correction arrêtée");
        stats.lr_fix = lrz.fix;
        stats.lr_switches = lrz.switches;

        while (off < got) {
            int take = fpp - pkt_frames;
            if (take > got - off)
                take = (int)(got - off);
            process(&dsp, &meters, cap + off * 2, take, pkt + VBAN_HEADER + pkt_frames * frame_bytes, out_ch, bits);
            pkt_frames += take;
            off += take;
            if (pkt_frames == fpp) {
                pkt[24] = nu & 0xFF; pkt[25] = (nu >> 8) & 0xFF; pkt[26] = (nu >> 16) & 0xFF; pkt[27] = nu >> 24;
                nu++;
                if (!stats.vban)
                    ;                                /* flux VBAN arrêté : copies locales seulement */
                /* Sans attente : réseau saturé (Wi-Fi lent…), le paquet est abandonné et la capture continue.
                 * Avant, l'envoi attendait : le tampon de capture débordait et tous les flux avaient un trou. */
                else if (send(sock, pkt, VBAN_HEADER + fpp * frame_bytes, MSG_DONTWAIT) < 0) {
                    if (errno == EAGAIN || errno == EWOULDBLOCK || errno == ENOBUFS) {
                        if (stats.drops++ % 1000 == 0)
                            logmsg("Réseau saturé : paquets VBAN abandonnés (%lu), la capture et les autres flux continuent",
                                   stats.drops);
                    } else if (stats.send_err++ % 1000 == 0)
                        logmsg("Envoi UDP impossible (%lu) : %s", stats.send_err, strerror(errno));
                } else
                    stats.packets++;
                for (m = 0; m < n_all; m++)          /* copies locales ; erreurs ignorées */
                    if (mon[m].port)
                        sendto(mon[m].sock, pkt, VBAN_HEADER + fpp * frame_bytes, MSG_DONTWAIT,
                               (struct sockaddr *)&mon[m].addr, sizeof mon[m].addr);
                pkt_frames = 0;
            }
            if (meters.frames >= level_every)
                write_levels(lvl, &meters, &dsp, &stats, rate, bits, out_ch, fpp, period, buffer, fmt);
        }
        since_eq += got;
        if (since_eq >= eq_every) {
            since_eq = 0;
            if (eq_poll(&watch, eq_live, eq_saved, rate, &eq, &stats.eq_src))
                dsp.tgt = eq;
            if (scans % 5 == 0) {                    /* indicateurs demandés ? (toutes les 0,5 s) */
                int on = bands_wanted(BANDS_FLAG);
                if (on && !dsp.bands_on) {
                    memset(dsp.ast, 0, sizeof dsp.ast);
                    memset(dsp.pst, 0, sizeof dsp.pst);
                }
                dsp.bands_on = on;
            }
            if (plugin_glob && scans % 5 == 0)       /* toutes les 0,5 s */
                monitor_scan(mon + n_mon, MAX_PLUGIN_MONITORS, plugin_glob);
            monitors_poll(mon, n_all);
            scans++;
            if (vban_poll(&vwatch, VBAN_LIVE, &stats.vban)) {
                logmsg(stats.vban ? "Flux VBAN remis en marche" : "Flux VBAN arrêté (écoute, Sendspin, DLNA, Snapcast et plugins continuent)");
                if (stats.vban && sock < 0) {
                    logmsg("Destination VBAN %s introuvable au démarrage : redémarrage de l'émetteur", ip);
                    running = 0;
                }
            }
        }
    }

    logmsg("Arrêt de l'émetteur (%lu paquets envoyés)", stats.packets);
    if (pcm)
        snd_pcm_close(pcm);
    mclk_off();                                      /* GPIO4 libéré */
    if (sock >= 0)
        close(sock);
    unlink(lvl);
    return 0;
}
