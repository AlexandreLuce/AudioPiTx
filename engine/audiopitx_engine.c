/*
 * audiopitx-engine : moteur audio d'AudioPiTx (Raspberry Pi + ADC I2S), indépendant des protocoles.
 *
 *   ADC (ALSA, S32) -> trame I2S recalée -> gain d'entrée -> égaliseur paramétrique 4 bandes + gain général
 *                   (plugin, ou bypass) -> égaliseur graphique 10 bandes (plugin, ou bypass) -> filtre résonant
 *                   (plugin, ou bypass) -> flux audio commun
 *
 * Le flux commun (audiobus.h) est un anneau en mémoire partagée, /run/audiopitx/audio : stéréo, 24 bits utiles
 * dans des entiers 32 bits, horodaté. Le moteur l'écrit une seule fois ; VBAN (audiopitx-vban), Sendspin, DLNA,
 * Snapcast, l'écoute de la page web et les plugins le lisent chacun de leur côté, à leur rythme, et le
 * convertissent dans leur format. Le moteur n'envoie rien sur le réseau.
 *
 * - Gain d'entrée (-24 à +12 dB) : appliqué avant les vumètres d'entrée et l'égaliseur, même en bypass ; il
 *   rattrape une source trop faible (les cartes ADC n'ont pas de réglage de gain). Le voyant de saturation de
 *   l'entrée s'allume si la carte sature, ou si le gain fait dépasser la pleine échelle.
 * - Égaliseur paramétrique en service tant que le plugin « Égaliseur paramétrique » est activé (EQ_ON, écrit par la
 *   page web ; clé absente : en service, comme avant qu'il soit un plugin).
 * - Chaque bande : gain, fréquence, largeur (Q), « kill » (bande coupée à -40 dB) et bypass
 *   (bande neutre), réglages conservés. Bandes 1 et 4 : plateau ou cloche ; 2 et 3 : cloche.
 * - Lit la carte directement (sans dsnoop ni conversion) par périodes entières : le
 *   processus dort entre deux périodes au lieu de tourner en boucle.
 * - Réglages de l'égaliseur relus à chaud (fichier surveillé toutes les 100 ms), avec
 *   transitions lissées : pas de clic quand on tourne un bouton ou que l'on bascule le bypass.
 * - Égaliseur graphique 10 bandes (31 Hz à 16 kHz, une par octave, ±12 dB), en service tant que le plugin
 *   « Égaliseur 10 bandes » est activé (GEQ_ON, écrit par la page web), avec son propre bypass : les deux
 *   égaliseurs marchent ensemble ou séparément.
 * - Filtre résonant (passe-bas, passe-haut ou passe-bande, 12 ou 24 dB par octave, résonance réglable, gain),
 *   en service tant que le plugin « Filtre résonant » est activé (FLT_ON, écrit par la page web), avec son propre
 *   bypass. Filtre à variables d'état (intégrateurs trapézoïdaux) : il reste stable et sans « zip » quand on balaie
 *   la fréquence ou la résonance (bouton MIDI tourné vite) ; coefficients recalculés toutes les 32 trames.
 * - Niveau de la sortie dans chaque bande des deux égaliseurs (indicateurs), calculé seulement tant qu'une
 *   page l'affiche (fichier témoin rafraîchi par la page web).
 * - Égaliseurs et filtre en bypass, gain d'entrée nul : les 24 bits de la carte passent tels quels, au bit près
 *   (« bitperfect » à 1 dans le relevé des niveaux). Sinon, le résultat (calculé en double) est arrondi à 24 bits.
 * - Trame I2S décalée d'un échantillon par le contrôleur du Pi (voies inversées, droite en avance) : reconnue sur
 *   le signal et corrigée avant tout traitement (voir « Trame I2S décalée »).
 * - Publie 20 fois par seconde les niveaux d'entrée et de sortie et ses compteurs dans un
 *   petit fichier JSON (tmpfs) lu par la page web : plus besoin d'un second lecteur audio.
 *
 * Compilation : gcc -O2 -Wall -o audiopitx-engine audiopitx_engine.c -lasound -lm
 */
#define _GNU_SOURCE
#include <alsa/asoundlib.h>
#include <errno.h>
#include <fcntl.h>
#include <getopt.h>
#include <math.h>
#include <signal.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#include "audiobus.h"

#define VERSION          "2.2"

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
    int    flt_on;              /* filtre résonant en service : plugin « Filtre résonant » activé (écrit par la page) */
    int    flt_bypass;          /* filtre résonant en bypass */
    int    flt_type;            /* FLT_LP, FLT_HP, FLT_BP */
    int    flt_slope;           /* 0 = 12 dB par octave (un étage), 1 = 24 dB par octave (deux étages) */
    double flt_freq;            /* fréquence de coupure (passe-bas, passe-haut) ou centrale (passe-bande), Hz */
    double flt_res;             /* résonance, 0 à 100 % */
    double flt_gain;            /* gain du filtre, dB (rattrape la bosse de la résonance) */
    int    eq_on;               /* égaliseur paramétrique en service : plugin « Égaliseur paramétrique » activé */
} eq_t;

enum { FLT_LP, FLT_HP, FLT_BP };
#define FLT_QMAX   12.0         /* Q à 100 % de résonance : bosse de +21,6 dB en passe-bas et passe-haut */
#define FLT_SUB    32           /* trames entre deux calculs des coefficients du filtre */

/* Centres des bandes de l'égaliseur graphique (octaves normalisées). */
static const double GEQ_F[NG] = { 31.5, 63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000 };

/* Plages de fréquence de chaque bande ; seules les bandes extrêmes peuvent être en plateau. */
static const struct { double fmin, fmax; int can_shelf; } BAND_LIM[NB] = {
    { 20, 2000, 1 }, { 40, 8000, 0 }, { 200, 16000, 0 }, { 1000, 20000, 1 }
};

static const eq_t EQ_DEFAULT = { 0, 0.0, {
    /* plateau, kill, gain, fréquence, Q, bypass */
    { 1, 0, 0.0, 100.0, 0.71, 0 }, { 0, 0, 0.0, 400.0, 1.0, 0 }, { 0, 0, 0.0, 2500.0, 1.0, 0 }, { 1, 0, 0.0, 8000.0, 0.71, 0 }
}, 0.0, 0, { 0 }, 0,
    /* filtre résonant : hors service, en bypass, passe-bas 12 dB 1 kHz, résonance 25 % */
    0, 1, FLT_LP, 0, 1000.0, 25.0, 0.0,
    1 /* paramétrique : en service si la page ne dit rien (EQ_ON absent) */ };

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
    e->eq_on = e->eq_on ? 1 : 0;
    e->flt_on = e->flt_on ? 1 : 0;
    e->flt_bypass = e->flt_bypass ? 1 : 0;
    e->flt_type = e->flt_type == FLT_HP || e->flt_type == FLT_BP ? e->flt_type : FLT_LP;
    e->flt_slope = e->flt_slope ? 1 : 0;
    e->flt_freq = clampd(e->flt_freq, 20.0, fmin(20000.0, fs * 0.45));
    e->flt_res = clampd(e->flt_res, 0.0, 100.0);
    e->flt_gain = clampd(e->flt_gain, -24.0, 12.0);
}

/* Fichier KEY=VALUE (IN_GAIN, EQ_BYPASS, EQ_GAIN, EQ_B1_GAIN, EQ_B1_FREQ, EQ_B1_Q, EQ_B1_KILL, EQ_B1_BYPASS,
 * EQ_B1_SHELF..., GEQ_ON, GEQ_BYPASS, GEQ_1 à GEQ_10, FLT_ON, FLT_BYPASS, FLT_TYPE, FLT_SLOPE, FLT_FREQ, FLT_RES,
 * FLT_GAIN, EQ_ON).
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
        else if (!strcmp(k, "EQ_ON"))      e->eq_on = d != 0;
        else if (!strcmp(k, "FLT_ON"))     e->flt_on = d != 0;
        else if (!strcmp(k, "FLT_BYPASS")) e->flt_bypass = d != 0;
        else if (!strcmp(k, "FLT_TYPE"))   e->flt_type = (int)lrint(d);
        else if (!strcmp(k, "FLT_SLOPE"))  e->flt_slope = d != 0;
        else if (!strcmp(k, "FLT_FREQ"))   e->flt_freq = d;
        else if (!strcmp(k, "FLT_RES"))    e->flt_res = d;
        else if (!strcmp(k, "FLT_GAIN"))   e->flt_gain = d;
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

/* ------------------------------------------------------------------ Filtre résonant
 *
 * Filtre à variables d'état à intégrateurs trapézoïdaux (A. Simper, « Linear trapezoidal integrated SVF ») : même
 * réponse que les passe-bas, passe-haut et passe-bande du « Audio EQ Cookbook » (transformation bilinéaire avec
 * fréquence corrigée), mais son état reste juste quand les coefficients changent à chaque instant : balayer la
 * fréquence ou la résonance ne fait ni clic ni instabilité, même à Q 12.
 * 24 dB par octave : deux étages, Q de Butterworth pour le premier (0,54), résonance sur le second. */
typedef struct { double a1, a2, a3, k; } svf_t;
typedef struct { double s1, s2; } svs_t;

static svf_t svf_coef(double fs, double f, double q)
{
    double g = tan(M_PI * f / fs), k = 1.0 / q, a1 = 1.0 / (1.0 + g * (g + k));
    return (svf_t){ a1, g * a1, g * g * a1, k };
}

/* Q de chaque étage pour une résonance r (0 à 100 %) : à 0 %, réponse de Butterworth sans bosse (Q 0,71 pour un
 * étage ; 0,54 et 1,31 pour deux) ; à 100 %, FLT_QMAX. Passe-bande : du plus large (Q 0,71) au plus étroit. */
static void flt_q(int type, int slope, double r, double q[2])
{
    double t = r / 100.0;
    if (type != FLT_BP && slope) {
        q[0] = 0.5411961;
        q[1] = 1.3065630 * pow(FLT_QMAX / 1.3065630, t);
    } else
        q[0] = q[1] = M_SQRT1_2 * pow(FLT_QMAX / M_SQRT1_2, t);
}

/* Un étage sur n trames des deux voies, en place. Passe-bande normalisé (0 dB au centre). */
static void svf_block2(const svf_t *c, int type, svs_t *sl, svs_t *sr, double *xl, double *xr, int n)
{
    const double a1 = c->a1, a2 = c->a2, a3 = c->a3, k = c->k;
    double l1 = sl->s1, l2 = sl->s2, r1 = sr->s1, r2 = sr->s2;
    int i;
    for (i = 0; i < n; i++) {
        double u = xl[i], v = xr[i];
        double lv3 = u - l2, rv3 = v - r2;
        double lv1 = a1 * l1 + a2 * lv3, rv1 = a1 * r1 + a2 * rv3;
        double lv2 = l2 + a2 * l1 + a3 * lv3, rv2 = r2 + a2 * r1 + a3 * rv3;
        l1 = 2 * lv1 - l1; r1 = 2 * rv1 - r1;
        l2 = 2 * lv2 - l2; r2 = 2 * rv2 - r2;
        if (type == FLT_LP)      { xl[i] = lv2; xr[i] = rv2; }
        else if (type == FLT_HP) { xl[i] = u - k * lv1 - lv2; xr[i] = v - k * rv1 - rv2; }
        else                     { xl[i] = k * lv1; xr[i] = k * rv1; }
    }
    sl->s1 = l1; sl->s2 = l2;
    sr->s1 = r1; sr->s2 = r2;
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
    svs_t  fst[2][2];       /* filtre résonant : état [voie][étage] */
    double fmix;            /* 0 = bypass (ou changement de type en cours), 1 = filtre */
    double fgain_lin;       /* gain linéaire du filtre appliqué en fin de tranche précédente */
    svf_t  fc[2];           /* coefficients des deux étages, recalculés quand un réglage bouge */
    int    fdirty;          /* coefficients à recalculer */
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
    d->mix = e->bypass || !e->eq_on ? 0.0 : 1.0;
    d->gmix = e->geq_bypass || !e->geq_on ? 0.0 : 1.0;
    d->fmix = e->flt_bypass || !e->flt_on ? 0.0 : 1.0;
    d->fgain_lin = pow(10.0, e->flt_gain / 20.0);
    d->fdirty = 1;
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
    long    processed;      /* trames calculées (pas recopiées au bit près) : 0 = sortie bit-perfect */
} meters_t;

static double to_db(double x) { return x > 1e-6 ? 20.0 * log10(x) : -120.0; }

/* ------------------------------------------------------------------ Traitement */

/* Traite n trames stéréo (entiers 32 bits normalisés) et écrit le flux commun : stéréo, entiers 32 bits à
 * 24 bits utiles (octet de poids faible nul). */
#define BLOCK 256

/* Traite au plus BLOCK trames, par étapes : chaque filtre passe sur tout le bloc. */
static void process_block(dsp_t *d, meters_t *m, const int32_t *in, int n, int32_t *out)
{
    const double tau = 0.010 * d->fs;                /* lissage des réglages : ~10 ms */
    const double k = 1.0 - exp(-n / tau);
    const double inv = 1.0 / 2147483648.0;
    double g0, g1, m0, m1, i0, i1, q0, q1, f0, f1, xb[2][BLOCK], yb[2][BLOCK];
    int i, j, ch, exact, changed = 0, ga[NG], gn = 0, pon;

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
    m1 = d->tgt.bypass || !d->tgt.eq_on ? fmax(0.0, m0 - n / (0.020 * d->fs)) : fmin(1.0, m0 + n / (0.020 * d->fs));
    q0 = d->gmix;                                    /* idem pour l'égaliseur graphique */
    q1 = d->tgt.geq_bypass || !d->tgt.geq_on ? fmax(0.0, q0 - n / (0.020 * d->fs)) : fmin(1.0, q0 + n / (0.020 * d->fs));
    if (q0 == 0.0 && q1 == 0.0) {                    /* en bypass, ou plugin désactivé : pas calculé, repart de zéro */
        gn = 0;
        memset(d->gst, 0, sizeof d->gst);
    }
    /* filtre résonant : type ou pente changés, il repasse par le bypass (fondu de 20 ms vers le son qui lui arrive),
     * change, puis revient ; sinon fondu vers l'état demandé */
    {
        int want = d->tgt.flt_on && !d->tgt.flt_bypass;
        int retype = d->cur.flt_type != d->tgt.flt_type || d->cur.flt_slope != d->tgt.flt_slope;
        if (retype && d->fmix == 0.0) {
            d->cur.flt_type = d->tgt.flt_type;
            d->cur.flt_slope = d->tgt.flt_slope;
            memset(d->fst, 0, sizeof d->fst);
            d->fdirty = 1;
            retype = 0;
        }
        f0 = d->fmix;
        f1 = want && !retype ? fmin(1.0, f0 + n / (0.020 * d->fs)) : fmax(0.0, f0 - n / (0.020 * d->fs));
        if (f0 == 0.0 && f1 == 0.0) {                /* hors service : réglages suivis sans lissage, état à zéro */
            d->cur.flt_freq = d->tgt.flt_freq;
            d->cur.flt_res = d->tgt.flt_res;
            d->cur.flt_gain = d->tgt.flt_gain;
            d->fgain_lin = pow(10.0, d->cur.flt_gain / 20.0);
            memset(d->fst, 0, sizeof d->fst);
            d->fdirty = 1;
        }
    }
    /* égaliseurs et filtre en bypass (ou le graphique à plat), gain d'entrée nul : copie au bit près */
    exact = m0 == 0.0 && m1 == 0.0 && gn == 0 && i0 == 1.0 && i1 == 1.0 && f0 == 0.0 && f1 == 0.0;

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
    pon = d->tgt.eq_on || m0 != 0.0 || m1 != 0.0;   /* plugin désactivé (fondu fini) : pas calculé, repart de zéro */
    if (pon)
        for (j = 0; j < NB; j++)
            biquad_block2(&d->c[j], &d->st[0][j], &d->st[1][j], yb[0], yb[1], n);
    else
        memset(d->st, 0, sizeof d->st);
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
    /* 3 bis. filtre résonant, par tranches de FLT_SUB trames : fréquence, résonance et gain lissés (~10 ms),
     *        coefficients recalculés à chaque tranche ; fondu avec le son qui lui arrive (bypass) */
    if (f0 != 0.0 || f1 != 0.0) {
        const double ks = 1.0 - exp(-FLT_SUB / tau);
        int s0, two = d->cur.flt_slope, type = d->cur.flt_type;
        for (ch = 0; ch < 2; ch++)
            for (i = 0; i < n; i++)
                xb[ch][i] = yb[ch][i] + 1e-18;
        for (s0 = 0; s0 < n; s0 += FLT_SUB) {
            int len = n - s0 < FLT_SUB ? n - s0 : FLT_SUB;
            double q[2], gl0 = d->fgain_lin, gl1;
            if (approach_log(&d->cur.flt_freq, d->tgt.flt_freq, ks) | approach(&d->cur.flt_res, d->tgt.flt_res, ks, 0.01))
                d->fdirty = 1;
            if (approach(&d->cur.flt_gain, d->tgt.flt_gain, ks, 0.005))
                d->fgain_lin = pow(10.0, d->cur.flt_gain / 20.0);
            gl1 = d->fgain_lin;
            if (d->fdirty) {
                flt_q(type, two, d->cur.flt_res, q);
                d->fc[0] = svf_coef(d->fs, d->cur.flt_freq, q[0]);
                d->fc[1] = svf_coef(d->fs, d->cur.flt_freq, q[1]);
                d->fdirty = 0;
            }
            svf_block2(&d->fc[0], type, &d->fst[0][0], &d->fst[1][0], xb[0] + s0, xb[1] + s0, len);
            if (two)
                svf_block2(&d->fc[1], type, &d->fst[0][1], &d->fst[1][1], xb[0] + s0, xb[1] + s0, len);
            if (gl0 == gl1 && f0 == 1.0 && f1 == 1.0) {      /* cas courant : réglage stable, filtre en service */
                for (ch = 0; ch < 2; ch++)
                    for (i = s0; i < s0 + len; i++)
                        yb[ch][i] = xb[ch][i] * gl1;
            } else
                for (ch = 0; ch < 2; ch++)
                    for (i = s0; i < s0 + len; i++) {
                        double g = gl0 + (gl1 - gl0) * (i - s0 + 1.0) / len, mx = f0 + (f1 - f0) * (i + 1.0) / n;
                        yb[ch][i] += (xb[ch][i] * g - yb[ch][i]) * mx;
                    }
        }
    }
    /* 4. niveau de chaque bande de la sortie (indicateurs), seulement si une page les affiche */
    if (d->bands_on) {
        double dummy = 0;
        for (i = 0; i < n; i++)
            xb[0][i] = 0.5 * (yb[0][i] + yb[1][i]) + 1e-18;
        for (j = 0; d->tgt.eq_on && j < NB; j += 2)  /* NB pair : bandes du paramétrique deux par deux */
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
    /* 5. vumètres de sortie, flux commun (24 bits utiles : chaque protocole en tire 16 ou 24 bits en
     *    gardant les bits de poids fort, sans nouvel arrondi) */
    for (i = 0; i < n; i++) {
        for (ch = 0; ch < 2; ch++) {
            double y = yb[ch][i], ay = fabs(y);
            meter_t *mo = &m->out[ch];
            if (ay > mo->peak) mo->peak = ay;
            mo->sum += y * y;
            if (ay >= 0.99999) mo->clip = 1;
            if (exact)
                out[2 * i + ch] = (int32_t)((uint32_t)in[2 * i + ch] & 0xFFFFFF00u);
            else
                out[2 * i + ch] = (int32_t)((uint32_t)(int32_t)lrint(clampd(y * 8388608.0, -8388608.0, 8388607.0)) << 8);
        }
    }
    d->gain_lin = g1;
    d->in_lin = i1;
    d->mix = m1;
    d->gmix = q1;
    d->fmix = f1;
    m->frames += n;
    if (!exact)
        m->processed += n;
}

static void process(dsp_t *d, meters_t *m, const int32_t *in, int n, int32_t *out)
{
    while (n > 0) {
        int k = n > BLOCK ? BLOCK : n;
        process_block(d, m, in, k, out);
        in += 2 * k;
        out += 2 * k;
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
    unsigned long xruns;
    int stall;
    const char *eq_src;
    int mclk, adc;                                   /* SCKI fournie par le Pi (GPIO4) ; carte : 0 inconnue, 1 à quartz, 2 sans */
    int lr_fix;                                      /* trame I2S décalée, corrigée en ce moment */
    unsigned long lr_switches;                       /* changements d'état de la correction */
    const char *bus;                                 /* flux commun */
    uint32_t frames;                                 /* trames écrites dans le flux commun */
} stats_t;

static void write_levels(const char *path, meters_t *m, const dsp_t *d, const stats_t *s, unsigned rate,
                         snd_pcm_uframes_t period, snd_pcm_uframes_t buffer, snd_pcm_format_t fmt)
{
    char buf[3800], eqs[1600], bands[256], pbands[96];
    struct timespec ts;
    const eq_t *e = &d->tgt;
    double v[2][2][2];
    int n, io, ch, i, el, on;

    el = snprintf(eqs, sizeof eqs, "{\"eq_on\":%d,\"bypass\":%d,\"gain\":%.2f,\"in_gain\":%.2f", e->eq_on, e->bypass, e->gain,
                  e->in_gain);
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
    if (el > 0 && el < (int)sizeof eqs)
        el += snprintf(eqs + el, sizeof eqs - el, ",\"flt_on\":%d,\"flt_bypass\":%d,\"flt_type\":%d,\"flt_slope\":%d,"
                       "\"flt_freq\":%.1f,\"flt_res\":%.1f,\"flt_gain\":%.2f", e->flt_on, e->flt_bypass, e->flt_type,
                       e->flt_slope, e->flt_freq, e->flt_res, e->flt_gain);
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
    on = d->bands_on && e->eq_on;
    el = snprintf(pbands, sizeof pbands, on ? "[" : "null");
    for (i = 0; on && i < NB && el > 0 && el < (int)sizeof pbands; i++)
        el += snprintf(pbands + el, sizeof pbands - el, "%s%.1f", i ? "," : "",
                       s->stall || !m->frames ? -120.0 : to_db(sqrt(m->pband[i] / m->frames)));
    if (el <= 0 || el + 2 > (int)sizeof pbands)
        return;
    if (on)
        strcpy(pbands + el, "]");

    for (io = 0; io < 2; io++)
        for (ch = 0; ch < 2; ch++) {
            meter_t *mt = io ? &m->out[ch] : &m->in[ch];
            v[io][ch][0] = s->stall ? -120.0 : to_db(mt->peak);
            v[io][ch][1] = s->stall || !m->frames ? -120.0 : to_db(sqrt(mt->sum / m->frames));
        }
    clock_gettime(CLOCK_REALTIME, &ts);
    /* rate, bits, ch : format du flux commun (celui que reçoivent les protocoles et les plugins) */
    n = snprintf(buf, sizeof buf,
        "{\"t\":%.3f,\"pid\":%d,\"version\":\"" VERSION "\",\"engine\":1,\"rate\":%u,\"bits\":%d,\"ch\":2,"
        "\"bus\":\"%s\",\"frames\":%lu,"
        "\"period\":%lu,\"buffer\":%lu,\"fmt\":\"%s\",\"xrun\":%lu,\"stall\":%d,\"mix\":%.3f,"
        "\"mclk\":%d,\"adc\":%d,\"lr_fix\":%d,\"lr_switches\":%lu,\"eq_src\":\"%s\",\"eq\":%s,\"gmix\":%.3f,\"fmix\":%.3f,\"bitperfect\":%d,\"bands\":%s,\"pbands\":%s,"
        "\"in\":[[%.1f,%.1f,%d],[%.1f,%.1f,%d]],\"out\":[[%.1f,%.1f,%d],[%.1f,%.1f,%d]]}\n",
        ts.tv_sec + ts.tv_nsec / 1e9, (int)getpid(), rate, BUS_VALID_BITS, s->bus, (unsigned long)s->frames,
        (unsigned long)period, (unsigned long)buffer, snd_pcm_format_name(fmt),
        s->xruns, s->stall, d->mix, s->mclk, s->adc, s->lr_fix, s->lr_switches, s->eq_src, eqs, d->gmix, d->fmix, !s->stall && m->frames && !m->processed, bands, pbands,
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
        logmsg("%s : réglages changés à la réouverture : redémarrage du moteur", dev);
        snd_pcm_close(pcm);
        pcm = NULL;
    }
    return pcm;
}

/* ------------------------------------------------------------------ Programme */

static void usage(void)
{
    printf("audiopitx-engine " VERSION " : moteur audio d'AudioPiTx (capture, gain, égaliseurs, filtre -> flux commun)\n\n"
           "  -d DEV      périphérique ALSA de capture (hw:CARD=I2SADC,DEV=0)\n"
           "  -r HZ       fréquence (48000)\n"
           "  -x TRAMES   tampon ALSA en trames (1024) : marge contre les débordements\n"
           "  -P TRAMES   période ALSA en trames, lue à chaque réveil (0 = auto : 256, au plus tampon / 2) ;\n"
           "              plus petite = moins de retard à la capture\n"
           "  -B FICHIER  flux audio commun, lu par les protocoles et les plugins (" BUS_PATH ")\n"
           "  -e FICHIER  réglage d'égaliseur en direct (" RUN_DIR "/eq)\n"
           "  -E FICHIER  réglage d'égaliseur enregistré (/etc/default/audiopitx-eq)\n"
           "  -L FICHIER  niveaux et compteurs, JSON (/dev/shm/audiopitx-level)\n"
           "  -k auto|0|1 carte ADC : auto (défaut) = détectée ; 0 = à quartz (elle fournit ses horloges) ;\n"
           "              1 = sans quartz (PCM1802 en maître 256 fs) : horloge système SCKI = 256 x fréquence\n"
           "              fournie par le Pi sur GPIO4 (GPCLK0, broche 7) ; Pi 2, 3 et 4\n\n"
           "Le moteur n'envoie rien sur le réseau : VBAN est le service audiopitx-vban, qui lit le flux commun\n"
           "comme Sendspin, DLNA, Snapcast, l'écoute et les plugins.\n");
}

int main(int argc, char **argv)
{
    const char *dev = "hw:CARD=I2SADC,DEV=0", *bus_path = BUS_PATH;
    const char *eq_live = RUN_DIR "/eq", *eq_saved = "/etc/default/audiopitx-eq", *lvl = "/dev/shm/audiopitx-level";
    unsigned rate = 48000, bufsize = 1024, persize = 0;
    int mclk = 2, adc = 0, verifying = 0, stall_logged = 0, c;
    struct sigaction sa;
    snd_pcm_t *pcm;
    snd_pcm_format_t fmt;
    snd_pcm_uframes_t period, buffer;
    void *raw;
    int32_t *cap;
    dsp_t dsp;
    meters_t meters;
    stats_t stats = { 0, 0, "default", 0, 0, 0, 0, BUS_PATH, 0 };
    lrfix_t lrz;
    eqwatch_t watch;
    bus_t bus;
    eq_t eq;
    long since_eq = 0, level_every, eq_every, scans = 0;

    setvbuf(stderr, NULL, _IOLBF, 0);
    /* i, p, s, n, f, M, G, V, l, b : options de l'ancien émetteur (VBAN), acceptées et sans effet */
    while ((c = getopt(argc, argv, "d:r:x:P:B:e:E:L:k:i:p:s:n:f:M:G:V:l:b:h")) != -1) {
        switch (c) {
        case 'd': dev = optarg; break;
        case 'r': rate = (unsigned)atoi(optarg); break;
        case 'x': bufsize = (unsigned)atoi(optarg); break;
        case 'P': persize = (unsigned)atoi(optarg); break;   /* vide ou 0 : automatique */
        case 'B': bus_path = optarg; break;
        case 'e': eq_live = optarg; break;
        case 'E': eq_saved = optarg; break;
        case 'L': lvl = optarg; break;
        case 'k': mclk = !strcmp(optarg, "0") ? 0 : !strcmp(optarg, "1") ? 1 : 2; break;   /* 2 : détection */
        case 'i': case 'p': case 's': case 'n': case 'f': case 'M': case 'G': case 'V': case 'l': case 'b': break;
        default: usage(); return 2;
        }
    }
    if (rate < 8000 || rate > 384000) {
        logmsg("Fréquence %u Hz non prévue", rate);
        return 2;
    }
    if (bufsize < 256) bufsize = 256;
    if (bufsize > 16384) bufsize = 16384;
    if (!persize) persize = 256;                     /* 2,7 ms à 96 kHz, 5,3 ms à 48 kHz */
    if (persize < 64) persize = 64;
    if (persize > bufsize / 2) persize = bufsize / 2;   /* <= 8192 : jamais plus que la garde du flux commun */
    stats.bus = bus_path;

    memset(&sa, 0, sizeof sa);
    sa.sa_handler = on_signal;                       /* sans SA_RESTART : interrompt l'attente ALSA */
    sigaction(SIGTERM, &sa, NULL);
    sigaction(SIGINT, &sa, NULL);
    signal(SIGPIPE, SIG_IGN);

    /* Flux commun : créé dès le démarrage, « pas d'horloge » tant que la carte ne fournit rien */
    if (!strncmp(bus_path, RUN_DIR "/", sizeof RUN_DIR))
        mkdir(RUN_DIR, 0755);
    if (bus_create(&bus, bus_path, rate, 2) < 0) {
        logmsg("Flux audio commun %s impossible à créer : %s", bus_path, strerror(errno));
        return 1;
    }

    /* Carte ADC. mclk : 0 = à quartz, 1 = sans quartz (SCKI fournie par le Pi), 2 = détection : la capture
     * démarre sans horloge ; pas d'échantillon en 1 s : SCKI sur GPIO4 ; des échantillons arrivent alors :
     * SCKI arrêtée un instant pour vérifier qu'ils viennent bien d'elle (une carte à quartz branchée entre-temps
     * continuerait). adc : 0 = inconnue, 1 = à quartz, 2 = sans quartz. */
    if (mclk) {
        char why[160];
        if (mclk_init(rate, why, sizeof why) < 0) {
            logmsg(mclk == 1 ? "Horloge SCKI (carte sans quartz) : %s" : "Détection d'une carte sans quartz impossible : %s ; carte à quartz attendue", why);
            if (mclk == 1) {
                bus_close(&bus);
                return 1;
            }
            mclk = 0;
        } else if (mclk == 1) {
            if (mclk_on() < 0) {
                bus_close(&bus);
                return 1;
            }
            adc = 2;
            logmsg("Carte ADC sans quartz (réglage) : horloge SCKI %.4f MHz sur GPIO4, PLLD / %.4f", mclk_hz / 1e6, mclk_div / 4096.0);
        }
    }
    if (!mclk)
        adc = 1;
    pcm = open_capture(dev, rate, bufsize, persize, &fmt, &period, &buffer);
    if (!pcm) {
        mclk_off();
        bus_close(&bus);
        return 1;
    }
    stats.mclk = mclk_running;
    stats.adc = adc;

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
    if (!raw || !cap) {
        snd_pcm_close(pcm);
        mclk_off();
        bus_close(&bus);
        return 1;
    }

    logmsg("audiopitx-engine " VERSION " : %s %s %u Hz -> flux commun %s (stéréo, %d bits), période %lu, tampon %lu, "
           "égaliseur %s (%s)", dev, snd_pcm_format_name(fmt), rate, bus_path, BUS_VALID_BITS,
           (unsigned long)period, (unsigned long)buffer, eq.bypass ? "en bypass" : "actif", stats.eq_src);

    while (running) {
        snd_pcm_sframes_t got;
        long off = 0;
        int64_t t_cap;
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
            bus_update(&bus, 0, 0, BUS_STALL, acted);   /* lecteurs : moteur en vie, pas de son */
            memset(&meters, 0, sizeof meters);
            write_levels(lvl, &meters, &dsp, &stats, rate, period, buffer, fmt);
            if (eq_poll(&watch, eq_live, eq_saved, rate, &eq, &stats.eq_src))
                dsp.tgt = eq;
            dsp.bands_on = bands_wanted(BANDS_FLAG);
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
            bus_discontinuity(&bus);                 /* son perdu : trou dans le temps pour les lecteurs */
            continue;
        }
        /* fin de la dernière trame lue : capturée à l'instant (la lecture rend la main dès la période complète) */
        t_cap = bus_now_ns(CLOCK_MONOTONIC);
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
            bus_discontinuity(&bus);
            continue;
        }
        if (stall_logged)
            logmsg("Échantillons reçus : flux audio en cours");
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

        /* traitement écrit directement dans l'anneau (en deux fois s'il en atteint la fin), puis publié */
        while (off < got) {
            uint32_t pos = bus.h->wpos + (uint32_t)off;
            long take = got - off;
            if (take > (long)bus_contig(&bus, pos))
                take = bus_contig(&bus, pos);
            process(&dsp, &meters, cap + off * 2, (int)take, bus_slot(&bus, pos));
            off += take;
        }
        bus_publish(&bus, (uint32_t)got, t_cap);
        stats.frames = bus.h->wpos;
        if (meters.frames >= level_every)
            write_levels(lvl, &meters, &dsp, &stats, rate, period, buffer, fmt);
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
            scans++;
        }
    }

    logmsg("Arrêt du moteur audio (%lu trames dans le flux commun)", (unsigned long)bus.h->wpos);
    if (pcm)
        snd_pcm_close(pcm);
    mclk_off();                                      /* GPIO4 libéré */
    bus_close(&bus);
    unlink(lvl);
    return 0;
}
