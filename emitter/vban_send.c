/*
 * vban_send : émetteur VBAN pour Raspberry Pi + ADC I2S, avec égaliseur.
 *
 *   ADC (ALSA, S32) -> égaliseur 3 bandes + gain général (ou bypass) -> paquets VBAN/UDP
 *
 * - Lit la carte directement (sans dsnoop ni conversion) par périodes entières : le
 *   processus dort entre deux périodes au lieu de tourner en boucle.
 * - Réglages de l'égaliseur relus à chaud (fichier surveillé toutes les 100 ms), avec
 *   transitions lissées : pas de clic quand on tourne un bouton ou que l'on bascule le bypass.
 * - Bypass : le signal est transmis tel quel, au bit près (stéréo).
 * - Publie 20 fois par seconde les niveaux d'entrée et de sortie et ses compteurs dans un
 *   petit fichier JSON (tmpfs) lu par la page web : plus besoin d'un second lecteur audio.
 *
 * Compilation : gcc -O2 -Wall -o vban_send vban_send.c -lasound -lm
 */
#define _GNU_SOURCE
#include <alsa/asoundlib.h>
#include <errno.h>
#include <getopt.h>
#include <math.h>
#include <netdb.h>
#include <signal.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#define VERSION          "1.0"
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

typedef struct {
    int    bypass;
    double gain;                    /* gain général, dB */
    double low_gain, low_freq;      /* plateau grave */
    double mid_gain, mid_freq, mid_q; /* cloche médium */
    double high_gain, high_freq;    /* plateau aigu */
} eq_t;

static const eq_t EQ_DEFAULT = { 0, 0.0, 0.0, 120.0, 0.0, 1000.0, 0.9, 0.0, 8000.0 };

static double clampd(double v, double lo, double hi) { return v < lo ? lo : v > hi ? hi : v; }

static void eq_sanitize(eq_t *e, double fs)
{
    e->bypass    = e->bypass ? 1 : 0;
    e->gain      = clampd(e->gain, -24.0, 12.0);
    e->low_gain  = clampd(e->low_gain, -12.0, 12.0);
    e->mid_gain  = clampd(e->mid_gain, -12.0, 12.0);
    e->high_gain = clampd(e->high_gain, -12.0, 12.0);
    e->low_freq  = clampd(e->low_freq, 30.0, 500.0);
    e->mid_freq  = clampd(e->mid_freq, 150.0, 8000.0);
    e->mid_q     = clampd(e->mid_q, 0.3, 5.0);
    e->high_freq = clampd(e->high_freq, 1500.0, fmin(16000.0, fs * 0.45));
}

/* Fichier KEY=VALUE (EQ_BYPASS, EQ_GAIN, EQ_LOW_GAIN, ...). Clés absentes : valeurs par défaut. */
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
        if      (!strcmp(k, "EQ_BYPASS"))    e->bypass = d != 0;
        else if (!strcmp(k, "EQ_GAIN"))      e->gain = d;
        else if (!strcmp(k, "EQ_LOW_GAIN"))  e->low_gain = d;
        else if (!strcmp(k, "EQ_LOW_FREQ"))  e->low_freq = d;
        else if (!strcmp(k, "EQ_MID_GAIN"))  e->mid_gain = d;
        else if (!strcmp(k, "EQ_MID_FREQ"))  e->mid_freq = d;
        else if (!strcmp(k, "EQ_MID_Q"))     e->mid_q = d;
        else if (!strcmp(k, "EQ_HIGH_GAIN")) e->high_gain = d;
        else if (!strcmp(k, "EQ_HIGH_FREQ")) e->high_freq = d;
    }
    fclose(f);
    return 0;
}

typedef struct { double b0, b1, b2, a1, a2; } coef_t;
typedef struct { double z1, z2; } bq_t;
enum { LOWSHELF, PEAK, HIGHSHELF };

/* Filtres du « Audio EQ Cookbook » (R. Bristow-Johnson), plateaux de pente S = 1. */
static coef_t design(int type, double fs, double f, double db, double q)
{
    double A = pow(10.0, db / 40.0), w = 2.0 * M_PI * f / fs, c = cos(w), s = sin(w);
    double b0, b1, b2, a0, a1, a2;
    if (type == PEAK) {
        double al = s / (2.0 * q);
        b0 = 1 + al * A; b1 = -2 * c; b2 = 1 - al * A;
        a0 = 1 + al / A; a1 = -2 * c; a2 = 1 - al / A;
    } else {
        double sa = 2.0 * sqrt(A) * (s / 2.0 * M_SQRT2);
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
    eq_t   tgt, cur;        /* réglage demandé, réglage appliqué (lissé) */
    coef_t c[3];
    bq_t   st[2][3];
    double gain_lin;        /* gain linéaire appliqué en fin de bloc précédent */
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
    d->c[0] = design(LOWSHELF, d->fs, d->cur.low_freq, d->cur.low_gain, 0);
    d->c[1] = design(PEAK, d->fs, d->cur.mid_freq, d->cur.mid_gain, d->cur.mid_q);
    d->c[2] = design(HIGHSHELF, d->fs, d->cur.high_freq, d->cur.high_gain, 0);
}

static void dsp_init(dsp_t *d, double fs, const eq_t *e)
{
    memset(d, 0, sizeof *d);
    d->fs = fs;
    d->tgt = d->cur = *e;
    d->gain_lin = pow(10.0, e->gain / 20.0);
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
    double g0, g1, m0, m1;
    int i, ch, exact, changed = 0;

    changed |= approach(&d->cur.low_gain, d->tgt.low_gain, k, 0.005);
    changed |= approach(&d->cur.mid_gain, d->tgt.mid_gain, k, 0.005);
    changed |= approach(&d->cur.high_gain, d->tgt.high_gain, k, 0.005);
    changed |= approach_log(&d->cur.low_freq, d->tgt.low_freq, k);
    changed |= approach_log(&d->cur.mid_freq, d->tgt.mid_freq, k);
    changed |= approach_log(&d->cur.mid_q, d->tgt.mid_q, k);
    changed |= approach_log(&d->cur.high_freq, d->tgt.high_freq, k);
    if (changed)
        dsp_design(d);
    approach(&d->cur.gain, d->tgt.gain, k, 0.005);

    g0 = d->gain_lin;
    g1 = pow(10.0, d->cur.gain / 20.0);
    m0 = d->mix;                                     /* fondu enchaîné bypass ~20 ms */
    m1 = d->tgt.bypass ? fmax(0.0, m0 - n / (0.020 * d->fs)) : fmin(1.0, m0 + n / (0.020 * d->fs));
    exact = m0 == 0.0 && m1 == 0.0 && out_ch == 2;   /* bypass établi : copie au bit près */

    for (i = 0; i < n; i++) {
        double t = (i + 1.0) / n, g = g0 + (g1 - g0) * t, mx = m0 + (m1 - m0) * t;
        double y[2];
        for (ch = 0; ch < 2; ch++) {
            double x = in[2 * i + ch] * inv, ax = fabs(x), w;
            meter_t *mi = &m->in[ch];
            if (ax > mi->peak) mi->peak = ax;
            mi->sum += x * x;
            if (ax >= 0.9999) mi->clip = 1;
            /* les filtres tournent aussi en bypass : leur état reste chaud pour le retour */
            w = x + 1e-18;                           /* évite les nombres dénormalisés */
            w = biquad(&d->c[0], &d->st[ch][0], w);
            w = biquad(&d->c[1], &d->st[ch][1], w);
            w = biquad(&d->c[2], &d->st[ch][2], w);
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
    d->mix = m1;
    m->frames += n;
}

/* ------------------------------------------------------------------ ALSA */

static snd_pcm_t *open_capture(const char *dev, unsigned rate, unsigned bufsize,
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
    *period = bufsize / 4;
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
    unsigned long packets, send_err, xruns;
    int stall;
    const char *eq_src;
} stats_t;

static void write_levels(const char *path, meters_t *m, const dsp_t *d, const stats_t *s,
                         unsigned rate, int bits, int out_ch, int fpp,
                         snd_pcm_uframes_t period, snd_pcm_uframes_t buffer, snd_pcm_format_t fmt)
{
    char buf[2048];
    struct timespec ts;
    const eq_t *e = &d->tgt;
    double v[2][2][2];
    int n, io, ch;

    for (io = 0; io < 2; io++)
        for (ch = 0; ch < 2; ch++) {
            meter_t *mt = io ? &m->out[ch] : &m->in[ch];
            v[io][ch][0] = s->stall ? -120.0 : to_db(mt->peak);
            v[io][ch][1] = s->stall || !m->frames ? -120.0 : to_db(sqrt(mt->sum / m->frames));
        }
    clock_gettime(CLOCK_REALTIME, &ts);
    n = snprintf(buf, sizeof buf,
        "{\"t\":%.3f,\"pid\":%d,\"version\":\"" VERSION "\",\"rate\":%u,\"bits\":%d,\"ch\":%d,\"fpp\":%d,"
        "\"period\":%lu,\"buffer\":%lu,\"fmt\":\"%s\",\"pk\":%lu,\"err\":%lu,\"xrun\":%lu,\"stall\":%d,\"mix\":%.3f,"
        "\"eq_src\":\"%s\",\"eq\":{\"bypass\":%d,\"gain\":%.2f,\"low_gain\":%.2f,\"low_freq\":%.1f,\"mid_gain\":%.2f,"
        "\"mid_freq\":%.1f,\"mid_q\":%.3f,\"high_gain\":%.2f,\"high_freq\":%.1f},"
        "\"in\":[[%.1f,%.1f,%d],[%.1f,%.1f,%d]],\"out\":[[%.1f,%.1f,%d],[%.1f,%.1f,%d]]}\n",
        ts.tv_sec + ts.tv_nsec / 1e9, (int)getpid(), rate, bits, out_ch, fpp,
        (unsigned long)period, (unsigned long)buffer, snd_pcm_format_name(fmt),
        s->packets, s->send_err, s->xruns, s->stall, d->mix, s->eq_src,
        e->bypass, e->gain, e->low_gain, e->low_freq, e->mid_gain, e->mid_freq, e->mid_q, e->high_gain, e->high_freq,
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

/* ------------------------------------------------------------------ Programme */

static void usage(void)
{
    printf("vban_send " VERSION " : émetteur VBAN avec égaliseur\n\n"
           "  -i IP       destination (obligatoire)\n"
           "  -p PORT     port UDP (6980)\n"
           "  -s NOM      nom du flux, 16 caractères max (obligatoire)\n"
           "  -d DEV      périphérique ALSA de capture (hw:CARD=I2SADC,DEV=0)\n"
           "  -r HZ       fréquence (48000)\n"
           "  -n 1|2      canaux transmis (2)\n"
           "  -f 16I|24I  format transmis (16I)\n"
           "  -x TRAMES   tampon ALSA en trames (1024) ; période = tampon / 4\n"
           "  -e FICHIER  réglage d'égaliseur en direct (/dev/shm/vban-eq)\n"
           "  -E FICHIER  réglage d'égaliseur enregistré (/etc/default/vban-eq)\n"
           "  -L FICHIER  niveaux et compteurs, JSON (/dev/shm/vban-level)\n");
}

int main(int argc, char **argv)
{
    const char *ip = NULL, *stream = NULL, *dev = "hw:CARD=I2SADC,DEV=0";
    const char *eq_live = "/dev/shm/vban-eq", *eq_saved = "/etc/default/vban-eq", *lvl = "/dev/shm/vban-level";
    const char *port = "6980";
    unsigned rate = 48000, bufsize = 1024;
    int out_ch = 2, bits = 16, c, sr_idx = -1, sock, fpp, frame_bytes, pkt_frames = 0;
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
    stats_t stats = { 0, 0, 0, 0, "default" };
    eqwatch_t watch;
    eq_t eq;
    long since_eq = 0, level_every, eq_every;
    unsigned i;

    setvbuf(stderr, NULL, _IOLBF, 0);
    while ((c = getopt(argc, argv, "i:p:s:d:r:n:f:x:e:E:L:l:b:h")) != -1) {
        switch (c) {
        case 'i': ip = optarg; break;
        case 'p': port = optarg; break;
        case 's': stream = optarg; break;
        case 'd': dev = optarg; break;
        case 'r': rate = (unsigned)atoi(optarg); break;
        case 'n': out_ch = atoi(optarg) == 1 ? 1 : 2; break;
        case 'f': bits = !strcmp(optarg, "24I") ? 24 : 16; break;
        case 'x': bufsize = (unsigned)atoi(optarg); break;
        case 'e': eq_live = optarg; break;
        case 'E': eq_saved = optarg; break;
        case 'L': lvl = optarg; break;
        case 'l': case 'b': break;                   /* compatibilité avec vban_emitter */
        default: usage(); return 2;
        }
    }
    if (!ip || !stream || !*stream) {
        usage();
        return 2;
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

    memset(&sa, 0, sizeof sa);
    sa.sa_handler = on_signal;                       /* sans SA_RESTART : interrompt l'attente ALSA */
    sigaction(SIGTERM, &sa, NULL);
    sigaction(SIGINT, &sa, NULL);
    signal(SIGPIPE, SIG_IGN);

    memset(&hints, 0, sizeof hints);
    hints.ai_family = AF_INET;
    hints.ai_socktype = SOCK_DGRAM;
    if ((c = getaddrinfo(ip, port, &hints, &ai)) != 0) {
        logmsg("Adresse %s:%s introuvable : %s", ip, port, gai_strerror(c));
        return 1;
    }
    sock = socket(ai->ai_family, ai->ai_socktype, ai->ai_protocol);
    if (sock < 0 || connect(sock, ai->ai_addr, ai->ai_addrlen) < 0) {
        logmsg("Socket UDP vers %s:%s : %s", ip, port, strerror(errno));
        return 1;
    }
    freeaddrinfo(ai);

    pcm = open_capture(dev, rate, bufsize, &fmt, &period, &buffer);
    if (!pcm)
        return 1;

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

    logmsg("vban_send " VERSION " : %s %s %u Hz -> %s:%s « %.16s », %d bits, %d canal(aux), "
           "%d trames/paquet, période %lu, tampon %lu, égaliseur %s (%s)",
           dev, snd_pcm_format_name(fmt), rate, ip, port, stream, bits, out_ch, fpp,
           (unsigned long)period, (unsigned long)buffer, eq.bypass ? "en bypass" : "actif", stats.eq_src);

    while (running) {
        snd_pcm_sframes_t got;
        long off = 0;
        int w = snd_pcm_wait(pcm, 1000);
        if (!running)
            break;
        if (w == 0) {                                /* aucune trame en 1 s : pas d'horloge I2S */
            if (!stats.stall)
                logmsg("Aucun échantillon reçu depuis 1 s : la carte ADC fournit-elle les horloges (mode maître) ?");
            stats.stall = 1;
            memset(&meters, 0, sizeof meters);
            write_levels(lvl, &meters, &dsp, &stats, rate, bits, out_ch, fpp, period, buffer, fmt);
            if (eq_poll(&watch, eq_live, eq_saved, rate, &eq, &stats.eq_src))
                dsp.tgt = eq;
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
        if (stats.stall)
            logmsg("Échantillons reçus : émission en cours");
        stats.stall = 0;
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
                if (send(sock, pkt, VBAN_HEADER + fpp * frame_bytes, 0) < 0) {
                    if (stats.send_err++ % 1000 == 0)
                        logmsg("Envoi UDP impossible (%lu) : %s", stats.send_err, strerror(errno));
                } else
                    stats.packets++;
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
        }
    }

    logmsg("Arrêt de l'émetteur (%lu paquets envoyés)", stats.packets);
    snd_pcm_close(pcm);
    close(sock);
    unlink(lvl);
    return 0;
}
