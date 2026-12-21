/*
 * audiopitx-emitter : émetteur VBAN pour Raspberry Pi + ADC I2S, avec égaliseur.
 *
 *   ADC (ALSA, S32) -> gain d'entrée -> égaliseur paramétrique 4 bandes + gain général (ou bypass) -> paquets VBAN/UDP
 *
 * - Gain d'entrée (-12 à +24 dB) : appliqué avant les vumètres d'entrée et l'égaliseur, même en bypass ; il
 *   rattrape une source trop faible (les cartes ADC n'ont pas de réglage de gain). Le voyant de saturation de
 *   l'entrée s'allume si la carte sature, ou si le gain fait dépasser la pleine échelle.
 * - Chaque bande : gain, fréquence, largeur (Q), « kill » (bande coupée à -40 dB) et bypass
 *   (bande neutre), réglages conservés. Bandes 1 et 4 : plateau ou cloche ; 2 et 3 : cloche.
 * - Lit la carte directement (sans dsnoop ni conversion) par périodes entières : le
 *   processus dort entre deux périodes au lieu de tourner en boucle.
 * - Réglages de l'égaliseur relus à chaud (fichier surveillé toutes les 100 ms), avec
 *   transitions lissées : pas de clic quand on tourne un bouton ou que l'on bascule le bypass.
 * - Bypass : le signal est transmis tel quel, au bit près (stéréo).
 * - Écoute depuis la page web, ponts Sendspin et DLNA : tant qu'un fichier « moniteur » (tmpfs) est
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

#define VERSION          "1.10"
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
} eq_t;

/* Plages de fréquence de chaque bande ; seules les bandes extrêmes peuvent être en plateau. */
static const struct { double fmin, fmax; int can_shelf; } BAND_LIM[NB] = {
    { 20, 2000, 1 }, { 40, 8000, 0 }, { 200, 16000, 0 }, { 1000, 20000, 1 }
};

static const eq_t EQ_DEFAULT = { 0, 0.0, {
    /* plateau, kill, gain, fréquence, Q, bypass */
    { 1, 0, 0.0, 100.0, 0.71, 0 }, { 0, 0, 0.0, 400.0, 1.0, 0 }, { 0, 0, 0.0, 2500.0, 1.0, 0 }, { 1, 0, 0.0, 8000.0, 0.71, 0 }
} };

#define IN_GAIN_MIN (-12.0)
#define IN_GAIN_MAX 24.0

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
}

/* Fichier KEY=VALUE (IN_GAIN, EQ_BYPASS, EQ_GAIN, EQ_B1_GAIN, EQ_B1_FREQ, EQ_B1_Q, EQ_B1_KILL, EQ_B1_BYPASS,
 * EQ_B1_SHELF...).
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
enum { LOWSHELF, PEAK, HIGHSHELF };

/* Filtres du « Audio EQ Cookbook » (R. Bristow-Johnson) ; plateaux réglés par Q (0,71 = pente S 1). */
static coef_t design(int type, double fs, double f, double db, double q)
{
    double A = pow(10.0, db / 40.0), w = 2.0 * M_PI * f / fs, c = cos(w), s = sin(w);
    double b0, b1, b2, a0, a1, a2, al = s / (2.0 * q);
    if (type == PEAK) {
        b0 = 1 + al * A; b1 = -2 * c; b2 = 1 - al * A;
        a0 = 1 + al / A; a1 = -2 * c; a2 = 1 - al / A;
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

typedef struct {
    double fs;
    eq_t   tgt, cur;        /* réglage demandé, réglage appliqué (lissé ; cur.b[].gain inclut le kill) */
    coef_t c[NB];
    bq_t   st[2][NB];
    double gain_lin;        /* gain linéaire appliqué en fin de bloc précédent */
    double in_lin;          /* gain d'entrée linéaire, idem */
    double mix;             /* 0 = bypass, 1 = égaliseur */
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
    }
}

/* Gain que la bande doit atteindre : 0 dB en bypass (filtre neutre), KILL_DB si elle est coupée,
 * sinon celui réglé. */
static double band_target(const band_t *b) { return b->byp ? 0.0 : b->kill ? KILL_DB : b->gain; }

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
    dsp_design(d);
}

/* ------------------------------------------------------------------ Mesures */

typedef struct { double peak, sum; int clip; } meter_t;

typedef struct {
    meter_t in[2], out[2];
    long    frames;
} meters_t;

static double to_db(double x) { return x > 1e-6 ? 20.0 * log10(x) : -120.0; }

/* ------------------------------------------------------------------ Traitement */

/* Traite n trames stéréo (entiers 32 bits normalisés) et écrit la charge utile VBAN. */
static void process(dsp_t *d, meters_t *m, const int32_t *in, int n, uint8_t *out, int out_ch, int bits)
{
    const double tau = 0.010 * d->fs;                /* lissage des réglages : ~10 ms */
    const double k = 1.0 - exp(-n / tau);
    const double inv = 1.0 / 2147483648.0;
    double g0, g1, m0, m1, i0, i1;
    int i, ch, exact, changed = 0;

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

    g0 = d->gain_lin;
    g1 = pow(10.0, d->cur.gain / 20.0);
    i0 = d->in_lin;
    i1 = d->cur.in_gain == 0.0 ? 1.0 : pow(10.0, d->cur.in_gain / 20.0);
    m0 = d->mix;                                     /* fondu enchaîné bypass ~20 ms */
    m1 = d->tgt.bypass ? fmax(0.0, m0 - n / (0.020 * d->fs)) : fmin(1.0, m0 + n / (0.020 * d->fs));
    /* bypass établi, gain d'entrée nul : copie au bit près */
    exact = m0 == 0.0 && m1 == 0.0 && out_ch == 2 && i0 == 1.0 && i1 == 1.0;

    for (i = 0; i < n; i++) {
        double t = (i + 1.0) / n, g = g0 + (g1 - g0) * t, mx = m0 + (m1 - m0) * t, gi = i0 + (i1 - i0) * t;
        double y[2];
        for (ch = 0; ch < 2; ch++) {
            double raw = in[2 * i + ch] * inv, x = raw * gi, ax = fabs(x), w;
            meter_t *mi = &m->in[ch];
            if (ax > mi->peak) mi->peak = ax;
            mi->sum += x * x;
            if (ax >= 0.9999 || fabs(raw) >= 0.9999) mi->clip = 1;   /* carte saturée, ou gain trop fort */
            /* les filtres tournent aussi en bypass : leur état reste chaud pour le retour */
            w = x + 1e-18;                           /* évite les nombres dénormalisés */
            w = biquad(&d->c[0], &d->st[ch][0], w);
            w = biquad(&d->c[1], &d->st[ch][1], w);
            w = biquad(&d->c[2], &d->st[ch][2], w);
            w = biquad(&d->c[3], &d->st[ch][3], w);
            y[ch] = x + (w * g - x) * mx;
        }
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
    m->frames += n;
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

/* ------------------------------------------------------------------ Fichiers d'état */

static int write_atomic(const char *path, const char *txt, size_t len)
{
    char tmp[512];
    FILE *f;
    snprintf(tmp, sizeof tmp, "%s.tmp", path);
    if (!(f = fopen(tmp, "w")))
        return -1;
    fwrite(txt, 1, len, f);
    if (fclose(f) != 0)
        return -1;
    return rename(tmp, path);
}

typedef struct {
    unsigned long packets, send_err, xruns, drops;   /* drops : paquets VBAN abandonnés, réseau saturé */
    int stall, vban;                                 /* vban : 1 = paquets envoyés à Music Assistant */
    const char *eq_src;
    int mclk, adc;                                   /* SCKI fournie par le Pi (GPIO4) ; carte : 0 inconnue, 1 à quartz, 2 sans */
} stats_t;

static void write_levels(const char *path, meters_t *m, const dsp_t *d, const stats_t *s,
                         unsigned rate, int bits, int out_ch, int fpp,
                         snd_pcm_uframes_t period, snd_pcm_uframes_t buffer, snd_pcm_format_t fmt)
{
    char buf[2048], eqs[768];
    struct timespec ts;
    const eq_t *e = &d->tgt;
    double v[2][2][2];
    int n, io, ch, i, el;

    el = snprintf(eqs, sizeof eqs, "{\"bypass\":%d,\"gain\":%.2f,\"in_gain\":%.2f", e->bypass, e->gain, e->in_gain);
    for (i = 0; i < NB && el > 0 && el < (int)sizeof eqs; i++) {
        const band_t *b = &e->b[i];
        el += snprintf(eqs + el, sizeof eqs - el, ",\"b%d_gain\":%.2f,\"b%d_freq\":%.1f,\"b%d_q\":%.3f,\"b%d_kill\":%d,\"b%d_byp\":%d",
                       i + 1, b->gain, i + 1, b->freq, i + 1, b->q, i + 1, b->kill, i + 1, b->byp);
        if (BAND_LIM[i].can_shelf && el < (int)sizeof eqs)
            el += snprintf(eqs + el, sizeof eqs - el, ",\"b%d_shelf\":%d", i + 1, b->shelf);
    }
    if (el <= 0 || el + 2 > (int)sizeof eqs)
        return;
    strcpy(eqs + el, "}");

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
        "\"vban\":%d,\"mclk\":%d,\"adc\":%d,\"eq_src\":\"%s\",\"eq\":%s,"
        "\"in\":[[%.1f,%.1f,%d],[%.1f,%.1f,%d]],\"out\":[[%.1f,%.1f,%d],[%.1f,%.1f,%d]]}\n",
        ts.tv_sec + ts.tv_nsec / 1e9, (int)getpid(), rate, bits, out_ch, fpp,
        (unsigned long)period, (unsigned long)buffer, snd_pcm_format_name(fmt),
        s->packets, s->send_err, s->drops, s->xruns, s->stall, d->mix, s->vban, s->mclk, s->adc, s->eq_src, eqs,
        v[0][0][0], v[0][0][1], m->in[0].clip, v[0][1][0], v[0][1][1], m->in[1].clip,
        v[1][0][0], v[1][0][1], m->out[0].clip, v[1][1][0], v[1][1][1], m->out[1].clip);
    if (n > 0 && n < (int)sizeof buf)
        write_atomic(path, buf, n);
    memset(m, 0, sizeof *m);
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
 * Arrêté, l'émetteur continue de capturer et d'égaliser : écoute, Sendspin, DLNA et plugins ne sont pas coupés. */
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

/* Copies locales du flux : écoute depuis la page web, ponts Sendspin et DLNA, plugins. Chaque demandeur écrit
 * dans son fichier (tmpfs) le port UDP local où il attend une copie des paquets, et le rafraîchit
 * chaque seconde tant qu'il en a besoin. Fichier absent ou plus vieux que 3 s : plus de copie.
 * Les fichiers des plugins (audiopitx-monitor-plugin-ID) sont découverts toutes les 0,5 s. */
#define MAX_MONITORS 4
#define VBAN_LIVE "/dev/shm/audiopitx-vban"
#define MAX_PLUGIN_MONITORS 8
#define PLUGIN_MONITORS "/dev/shm/audiopitx-monitor-plugin-*"
typedef struct { const char *path; int sock, port, dyn; struct sockaddr_in addr; } monitor_t;

static void monitor_poll(monitor_t *m)
{
    const char *path = m->path;
    struct stat st;
    int port = 0;
    if (stat(path, &st) == 0 && time(NULL) - st.st_mtime < 3) {
        FILE *f = fopen(path, "r");
        if (f) {
            if (fscanf(f, "%d", &port) != 1 || port < 1 || port > 65535)
                port = 0;
            fclose(f);
        }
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
           "  -e FICHIER  réglage d'égaliseur en direct (/dev/shm/audiopitx-eq)\n"
           "  -E FICHIER  réglage d'égaliseur enregistré (/etc/default/audiopitx-eq)\n"
           "  -L FICHIER  niveaux et compteurs, JSON (/dev/shm/audiopitx-level)\n"
           "  -M FICHIER  demande de copie locale du flux, répétable\n"
           "              (/dev/shm/audiopitx-monitor : page web, /dev/shm/audiopitx-monitor-sendspin : Sendspin,\n"
           "               /dev/shm/audiopitx-monitor-dlna : DLNA)\n"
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
    const char *eq_live = "/dev/shm/audiopitx-eq", *eq_saved = "/etc/default/audiopitx-eq", *lvl = "/dev/shm/audiopitx-level";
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
    stats_t stats = { 0, 0, 0, 0, 0, 1, "default", 0, 0 };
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
        mon[n_mon++].path = "/dev/shm/audiopitx-monitor";
        mon[n_mon++].path = "/dev/shm/audiopitx-monitor-sendspin";
        mon[n_mon++].path = "/dev/shm/audiopitx-monitor-dlna";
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
            if (plugin_glob)                         /* sans signal : réveil chaque seconde */
                monitor_scan(mon + n_mon, MAX_PLUGIN_MONITORS, plugin_glob);
            monitors_poll(mon, n_all);
            if (vban_poll(&vwatch, VBAN_LIVE, &stats.vban)) {
                logmsg(stats.vban ? "Flux VBAN remis en marche" : "Flux VBAN arrêté (écoute, Sendspin, DLNA et plugins continuent)");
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
            continue;
        }
        if (stall_logged)
            logmsg("Échantillons reçus : émission en cours");
        stall_logged = 0;
        stats.stall = 0;
        stats.mclk = mclk_running;
        stats.adc = adc;
        to_s32(raw, cap, got * 2, fmt);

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
            if (plugin_glob && scans++ % 5 == 0)     /* toutes les 0,5 s */
                monitor_scan(mon + n_mon, MAX_PLUGIN_MONITORS, plugin_glob);
            monitors_poll(mon, n_all);
            if (vban_poll(&vwatch, VBAN_LIVE, &stats.vban)) {
                logmsg(stats.vban ? "Flux VBAN remis en marche" : "Flux VBAN arrêté (écoute, Sendspin, DLNA et plugins continuent)");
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
