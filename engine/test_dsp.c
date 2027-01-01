/* Tests du traitement de audiopitx-engine (gain d'entrée, égaliseur 4 bandes, kill, bypass par bande, gain, bypass,
 * égaliseur graphique 10 bandes, son bypass et son plugin, filtre résonant, écho et réverbération, niveaux par bande des deux égaliseurs, trame I2S
 * décalée, sortie 24 bits du flux commun et conversion des protocoles, délai analogique), sans carte son :
 *   gcc -O2 -o test_dsp engine/test_dsp.c -pthread -lasound -lm && ./test_dsp      (FX_ONLY=1 : écho et réverbération seulement ;
 *   DLY_ONLY=1 : délai analogique seulement ; FLT2_ONLY=1 : filtre double, kill et sirène dub seulement ; CHP_ONLY=1 : sons 8 bits seulement ;
 *   EQ_ONLY=1 : courbe des égaliseurs et tramage des sorties en 16 bits seulement ; LIM_ONLY=1 : limiteur seulement ;
 *   MIX_ONLY=1 : mixage, départs et retours d'effets, seulement ; SYN_ONLY=1 : synthé seulement) */
#define main engine_main
#include "audiopitx_engine.c"   /* teste les fonctions internes du moteur */
#undef main

/* Un seul moteur à la fois dans ces tests : la mémoire de l'écho et de la réverbération du précédent est libérée. */
static float *test_fx_mem, *test_dly_mem;
static void test_dsp_init(dsp_t *d, double fs, const eq_t *e)
{
    free(test_fx_mem); free(test_dly_mem);
    dsp_init(d, fs, e);
    test_fx_mem = d->fx.mem; test_dly_mem = d->dly.mem;
}
#define dsp_init test_dsp_init

static bus_dither_t test_dither;
static int low_fails;                                 /* sortie avec un octet de poids faible non nul */

/* Sinus de fréquence f pendant 1 s ; renvoie le gain mesuré (dB) sur la seconde moitié.
 * Si later != NULL, le réglage passe à *later au quart du temps (transition en cours de lecture). */
static double run2(eq_t e, const eq_t *later, double f, int bits, int out_ch, int *exact_ok, int *finite_ok)
{
    dsp_t d; meters_t m; const double fs = 96000; int fpp = 239;
    int total = (int)(fs * 1.0), i, n, ok = 1, fin = 1, lowbyte = 1; double acc = 0; long cnt = 0;
    int32_t in[2 * 256], out[2 * 256]; uint8_t pcm[256 * 6];
    eq_sanitize(&e, fs); dsp_init(&d, fs, &e); memset(&m, 0, sizeof m);
    for (n = 0; n < total; n += fpp) {
        if (later && n >= total / 4 && n < total / 4 + fpp) { eq_t l = *later; eq_sanitize(&l, fs); d.tgt = l; }
        for (i = 0; i < fpp; i++) {
            double s = 0.25 * sin(2 * M_PI * f * (n + i) / fs);
            in[2 * i] = in[2 * i + 1] = (int32_t)lrint(s * 2147483647.0);
        }
        process(&d, &m, in, fpp, out);
        for (i = 0; i < 2 * fpp; i++) if (out[i] & 0xFF) lowbyte = 0;
        bus_to_pcm(out, fpp, out_ch, bits, pcm, &test_dither);   /* comme les protocoles (VBAN) */
        for (i = 0; i < NB; i++) if (!isfinite(d.st[0][i].z1) || !isfinite(d.st[0][i].z2)) fin = 0;
        for (i = 0; i < fpp; i++) {
            int32_t v; uint8_t *p = pcm + i * (bits / 8) * out_ch;
            if (bits == 24) v = (int32_t)((uint32_t)(p[0] | p[1] << 8 | p[2] << 16) << 8) >> 8;
            else v = (int16_t)(p[0] | p[1] << 8);
            if (exact_ok && v != (bits == 24 ? in[2 * i] >> 8 : in[2 * i] >> 16)) ok = 0;
            if (n > total / 2) { double y = v / (bits == 24 ? 8388608.0 : 32768.0); acc += y * y; cnt++; }
        }
    }
    if (exact_ok) *exact_ok = ok;
    if (finite_ok) *finite_ok = fin;
    if (!lowbyte) low_fails++;
    return 20 * log10(fmax(sqrt(acc / cnt), 1e-9) / (0.25 / M_SQRT2));
}
static double run(eq_t e, double f, int bits, int out_ch, int *exact_ok) { return run2(e, NULL, f, bits, out_ch, exact_ok, NULL); }

static int fails;
#define CHECK(name, got, want, tol) do { double g_ = (got); int ok_ = fabs(g_ - (want)) <= (tol); \
    printf("%-50s %+7.2f dB (attendu %+6.2f) %s\n", name, g_, (double)(want), ok_ ? "OK" : "ÉCHEC"); fails += !ok_; } while (0)
#define TRUE(name, cond) do { int ok_ = (cond); printf("%-50s %s\n", name, ok_ ? "OK" : "ÉCHEC"); fails += !ok_; } while (0)

/* 10 bandes en service (plugin activé) */
#define GEQ0 ((eq_t){ .bypass = 0, .gain = 0, .b = { EQ_DEFAULT.b[0], EQ_DEFAULT.b[1], EQ_DEFAULT.b[2], EQ_DEFAULT.b[3] }, .geq_on = 1, .eq_on = 1 })

/* Filtre résonant en service (plugin activé, pas en bypass) */
static eq_t flt(int type, int slope, double f, double res, double gain)
{
    eq_t e = EQ_DEFAULT;
    e.bypass = 1;                                     /* paramétrique en bypass : seul le filtre agit */
    e.flt_on = 1; e.flt_bypass = 0; e.flt_type = type; e.flt_slope = slope; e.flt_freq = f; e.flt_res = res; e.flt_gain = gain;
    return e;
}

/* Réponse théorique : filtres du « Audio EQ Cookbook » (même réponse que le filtre à variables d'état), dB */
static double cb_db(const coef_t *c, double f, double fs)
{
    double w = 2 * M_PI * f / fs, c1 = cos(w), s1 = sin(w), c2 = cos(2 * w), s2 = sin(2 * w);
    double nr = c->b0 + c->b1 * c1 + c->b2 * c2, ni = -(c->b1 * s1 + c->b2 * s2);
    double dr = 1 + c->a1 * c1 + c->a2 * c2, di = -(c->a1 * s1 + c->a2 * s2);
    return 10 * log10((nr * nr + ni * ni) / (dr * dr + di * di));
}
static double flt_theory(const eq_t *e, double f, double fs)
{
    double q[2], db = e->flt_gain;
    int k, kind = e->flt_type == FLT_LP ? LOWPASS : e->flt_type == FLT_HP ? HIGHPASS : BANDPASS;
    flt_q(e->flt_type, e->flt_slope, e->flt_res, q);
    for (k = 0; k < (e->flt_slope ? 2 : 1); k++) {
        coef_t c = design(kind, fs, e->flt_freq, 0.0, q[k]);
        db += cb_db(&c, f, fs);
    }
    return db;
}

static eq_t band(int i, int shelf, double g, double f, double q)
{
    eq_t e = EQ_DEFAULT;
    e.b[i].shelf = shelf; e.b[i].gain = g; e.b[i].freq = f; e.b[i].q = q;
    return e;
}

/* Trame I2S décalée : source stéréo de synthèse, reçue juste (slip 0), décalée (1), ou décalée 45 s puis juste
 * (2, réalignement sans réouverture vue), ou de nouveau décalée après 90 s (3). Renvoie l'instant (s) de la première mise en service de la correction
 * (-1 : jamais) ; *after : après la correction (ou sans elle), la sortie est-elle exactement la source ? */
enum { LR_MUSIC, LR_ANTI, LR_HALF, LR_UNCORR, LR_LEFT, LR_SINE, LR_XTALK20, LR_XTALK12, LR_WIDE, LR_TONES, LR_OLD };
#define LR_NT 40                                     /* sons purs de LR_TONES et LR_OLD */
static uint32_t lr_seed = 12345;
static double lr_noise(void)                         /* à peu près gaussien, écart type ~0,29 */
{
    double s = 0; int i;
    for (i = 0; i < 4; i++) { lr_seed = lr_seed * 1664525u + 1013904223u; s += (lr_seed >> 8) / 16777216.0 - 0.5; }
    return s / 2;
}
static double lr_run(int kind, int slip, int secs, int *after, int *switches)
{
    const unsigned fs = 96000; const long per = 256, total = (long)fs * secs;
    lrfix_t z; int32_t buf[2 * 256], *L, *R; long n, i, fix_at = -1; int ok = 1;
    double c = 0, c1 = 0, a = 0, b = 0, tw[LR_NT], tl[LR_NT][2], tr[LR_NT][2];
    for (i = 0; i < LR_NT; i++) {                    /* 200 Hz à 18 kHz, plus faibles dans l'aigu ; à gauche, le vrai
                                                      * retard d'un enregistrement à un seul convertisseur (11,3 µs) */
        double w = 2 * M_PI * 200.0 * pow(90.0, (i + 0.37 * (i % 3)) / LR_NT) / fs, ph = 2.4 * i * i, g = 3.0 / (1 + i);
        double d = kind == LR_OLD ? fs / 88200.0 : 0.0;
        tw[i] = 2 * cos(w);
        tl[i][0] = g * sin(ph - w * (d + 1)); tl[i][1] = g * sin(ph - w * (d + 2));
        tr[i][0] = g * sin(ph - w); tr[i][1] = g * sin(ph - 2 * w);
    }
    L = malloc((total + 2) * sizeof *L); R = malloc((total + 2) * sizeof *R);
    for (n = 0; n < total + 2; n++) {                /* source (gauche, droite) */
        double l, r;
        c1 = c; c = 0.97 * c + lr_noise();           /* bruit grave, comme une musique */
        a = 0.9 * a + lr_noise(); b = 0.9 * b + lr_noise();
        switch (kind) {
        case LR_ANTI:   l = c + 0.3 * a; r = -c + 0.3 * b; break;
        case LR_HALF:   l = c + 0.3 * a; r = 0.5 * (c + c1) + 0.3 * b; break;
        case LR_UNCORR: l = a; r = b; break;
        case LR_WIDE:   l = c1 + a; r = c + b; break;   /* image large, gauche un échantillon en retard : voies à moitié
                                                      * ressemblantes, comme les morceaux du 2026-12-29 */
        case LR_TONES: case LR_OLD:
            for (l = r = 0, i = 0; i < LR_NT; i++) {
                double y = tw[i] * tl[i][0] - tl[i][1]; tl[i][1] = tl[i][0]; l += tl[i][0] = y;
                y = tw[i] * tr[i][0] - tr[i][1]; tr[i][1] = tr[i][0]; r += tr[i][0] = y;
            }
            break;
        case LR_LEFT:   l = c + 0.3 * a; r = 0; break;
        case LR_SINE:   l = r = 3 * sin(2 * M_PI * 1000.0 * n / fs); break;
        case LR_XTALK20: case LR_XTALK12: {          /* sinus à droite seule (−6 dBFS) ; à gauche, la diaphonie
                                                      * (−70 dB) un échantillon en retard, et un bruit de −85 dBFS */
            double f = kind == LR_XTALK20 ? 20000.0 : 12500.0;
            r = 0.5 / 0.03 * sin(2 * M_PI * f * n / fs);
            l = 0.5 / 0.03 * pow(10, -70 / 20.0) * sin(2 * M_PI * f * (n - 1.0) / fs) + 5.6e-5 / 0.29 / 0.03 * lr_noise();
            break;
        }
        default:        l = c + 0.3 * a; r = c + 0.3 * b;
        }
        L[n] = (int32_t)lrint(l * 0.03 * 2147483647.0); R[n] = (int32_t)lrint(r * 0.03 * 2147483647.0);
    }
    lr_init(&z, fs);
    for (n = 0; n + per <= total; n += per) {
        int s = slip == 1 || (slip >= 2 && n < 45L * (long)fs) || (slip == 3 && n >= 90L * (long)fs);
        for (i = 0; i < per; i++) {                  /* décalée : (droite n, gauche n+1) */
            buf[2 * i] = s ? R[n + i] : L[n + i];
            buf[2 * i + 1] = s ? L[n + i + 1] : R[n + i];
        }
        lr_process(&z, buf, per);
        if (z.fix && fix_at < 0) fix_at = n;
        if (slip == 0 || (slip == 1 && fix_at >= 0 && n > fix_at + (long)fs / 10))
            for (i = 0; i < per; i++)
                if (buf[2 * i] != L[n + i] || buf[2 * i + 1] != R[n + i]) ok = 0;
    }
    if (after) *after = ok;
    if (switches) *switches = (int)z.switches;
    free(L); free(R);
    return fix_at < 0 ? -1.0 : (double)fix_at / fs;
}

/* ---------------------------------------------------------------- écho et réverbération */

static int32_t s24(double v) { return (int32_t)((uint32_t)(int32_t)lrint(clampd(v, -1.0, 1.0) * 8388607.0) << 8); }
static double f24(int32_t v) { return (v >> 8) / 8388608.0; }
static uint32_t fx_seed = 777;
static double fx_noise(void) { fx_seed = fx_seed * 1664525u + 1013904223u; return (fx_seed >> 8) / 8388608.0 - 1.0; }

/* Trames from à to de in (stéréo entrelacée) dans le moteur, par périodes de 256 trames. */
static void fx_proc(dsp_t *d, const int32_t *in, int32_t *out, long from, long to)
{
    meters_t m; long n;
    memset(&m, 0, sizeof m);
    for (n = from; n < to; n += 256)
        process(d, &m, in + 2 * n, to - n < 256 ? (int)(to - n) : 256, out + 2 * n);
}
static void fx_set(dsp_t *d, eq_t e) { eq_sanitize(&e, d->fs); d->tgt = e; }

/* Plugin activé, pas en bypass ; paramétrique hors service : seuls l'écho et la réverbération agissent. */
static eq_t fxs(double elev, double etime, double efb, double etone, int ping, double rlev, double size, double rt,
                double damp, double pre)
{
    eq_t e = EQ_DEFAULT;
    e.eq_on = 0; e.fx_on = 1; e.fx_bypass = 0;
    e.echo_level = elev; e.echo_time = etime; e.echo_fb = efb; e.echo_tone = etone; e.echo_ping = ping;
    e.rev_level = rlev; e.rev_size = size; e.rev_time = rt; e.rev_damp = damp; e.rev_pre = pre;
    return e;
}

/* Réponse du passe-bas trapézoïdal de la tonalité : H(z) = g (1 + z^-1) / ((1 + g) - (1 - g) z^-1) */
static void tone_resp(double fc, double f, double fs, double *mag, double *ph)
{
    double g = tan(M_PI * fc / fs), w = 2 * M_PI * f / fs;
    double nr = g * (1 + cos(w)), ni = -g * sin(w), dr = (1 + g) - (1 - g) * cos(w), di = (1 - g) * sin(w);
    *mag = sqrt((nr * nr + ni * ni) / (dr * dr + di * di));
    *ph = atan2(ni, nr) - atan2(di, dr);
}

/* Projection de la voie ch de out (trames at..at+len) sur la salve de référence (voie gauche de in à ref) */
static double proj(const int32_t *out, int ch, long at, const int32_t *in, long ref, long len)
{
    double s = 0; long t;
    for (t = 0; t < len; t++) s += f24(out[2 * (at + t) + ch]) * f24(in[2 * (ref + t)]);
    return s;
}

/* Réverbération réglée sur e : bruit blanc (voies indépendantes, 0,25 FS) pendant 0,6 s puis silence pendant tail s ;
 * énergie de la traîne (sortie moins son direct, gauche + droite) par tranches de 10 ms après l'arrêt du bruit,
 * filtrée autour de fc si fc > 0 (passe-bande Q 10). Renvoie la RT60 (s) d'après l'intégrale de Schroeder, entre
 * -5 et -35 dB. */
static double rev_rt60(eq_t e, double fs, double tail, double fc)
{
    const long on = (long)(0.6 * fs), total = on + (long)(tail * fs), bin = (long)(0.010 * fs);
    long nb = (total - on) / bin, n, i, b, cnt = 0;
    double *eb = calloc(nb + 1, sizeof *eb), sch = 0, sx = 0, sy = 0, sxx = 0, sxy = 0, ref;
    int32_t in[2 * 256], out[2 * 256];
    coef_t c = design(BANDPASS, fs, fc > 0 ? fc : 1000, 0.0, 10.0);
    bq_t st[2] = { { 0, 0 }, { 0, 0 } };
    dsp_t d; meters_t m;
    eq_sanitize(&e, fs); dsp_init(&d, fs, &e); memset(&m, 0, sizeof m);
    for (n = 0; n < total; n += 256) {
        int k = total - n < 256 ? (int)(total - n) : 256;
        for (i = 0; i < 2 * k; i++) in[i] = n < on ? s24(0.25 * fx_noise()) : 0;
        process(&d, &m, in, k, out);
        for (i = 0; i < k; i++) {
            int ch;
            for (ch = 0; ch < 2; ch++) {
                double w = f24(out[2 * i + ch]) - f24(in[2 * i + ch]), y = w;
                if (fc > 0) {                        /* biquad de mesure (forme directe transposée) */
                    y = c.b0 * w + st[ch].z1;
                    st[ch].z1 = c.b1 * w - c.a1 * y + st[ch].z2;
                    st[ch].z2 = c.b2 * w - c.a2 * y;
                }
                if (n + i >= on && (b = (n + i - on) / bin) < nb) eb[b] += y * y;
            }
        }
    }
    for (b = nb - 1; b >= 0; b--) { sch += eb[b]; eb[b] = sch; }
    ref = eb[0];
    for (b = 0; b < nb; b++) {
        double db = 10 * log10(fmax(eb[b], 1e-300) / ref);
        if (db <= -5 && db >= -35) { double t = b * 0.010; sx += t; sy += db; sxx += t * t; sxy += t * db; cnt++; }
    }
    free(eb);
    if (cnt < 3) return -1;
    return -60.0 / ((cnt * sxy - sx * sy) / (cnt * sxx - sx * sx));
}

/* Énergie de la réponse à une impulsion (0,5 FS dans la voie gauche) : traîne (gauche + droite) / impulsion, dB ;
 * *lr : énergie des 5 premières ms de la traîne, droite / gauche (dB) ; *onset : arrivée de la traîne (ms). */
static double rev_energy(eq_t e, double fs, double secs, double *lr, double *onset)
{
    const long total = (long)(secs * fs), at = (long)(0.1 * fs);
    long n, i, first = -1;
    double el = 0, er = 0, sum = 0;
    int32_t in[2 * 256], out[2 * 256];
    dsp_t d; meters_t m;
    eq_sanitize(&e, fs); dsp_init(&d, fs, &e); memset(&m, 0, sizeof m);
    for (n = 0; n < total; n += 256) {
        int k = total - n < 256 ? (int)(total - n) : 256;
        memset(in, 0, sizeof in);
        if (at >= n && at < n + k) in[2 * (at - n)] = s24(0.5);
        process(&d, &m, in, k, out);
        for (i = 0; i < k; i++) {
            double wl = f24(out[2 * i]) - f24(in[2 * i]), wr = f24(out[2 * i + 1]) - f24(in[2 * i + 1]);
            sum += wl * wl + wr * wr;
            if (first < 0 && (fabs(wl) > 1e-5 || fabs(wr) > 1e-5)) first = n + i;
            if (first >= 0 && n + i < first + (long)(0.005 * fs)) { el += wl * wl; er += wr * wr; }
        }
    }
    if (lr) *lr = 10 * log10(fmax(er, 1e-300) / el);
    if (onset) *onset = first < 0 ? -1 : (first - at) * 1000.0 / fs;
    return 10 * log10(sum / 0.25);
}

static void fx_tests(void)
{
    const double fs = 96000;
    const long D = 9600, t0 = 9600, BL = 960;        /* écho 100 ms ; salve à 0,1 s (envoi établi), 10 ms */
    long N = (long)(fs * 6.5), t;
    int32_t *in = calloc(2 * N, sizeof *in), *out = calloc(2 * N, sizeof *out);
    double b2 = 0, mag, ph, s;
    dsp_t d;
    eq_t e;
    int k, best, ok;
    char name[96];

    printf("\n--- écho et réverbération ---\n");
    for (t = 0; t < BL; t++) {                       /* salve à 1 kHz, fenêtre de Hann, 0,5 FS, dans les deux voies */
        double v = 0.5 * sin(2 * M_PI * 1000 * t / fs) * (0.5 - 0.5 * cos(2 * M_PI * t / BL));
        in[2 * (t0 + t)] = in[2 * (t0 + t) + 1] = s24(v);
        b2 += f24(s24(v)) * f24(s24(v));
    }
    /* ---- écho : temps exact, niveau et répétitions, tonalité ---- */
    e = fxs(50, 100, 50, 20000, 0, 0, 60, 2, 40, 20); eq_sanitize(&e, fs); dsp_init(&d, fs, &e);
    fx_proc(&d, in, out, 0, (long)(fs * 1.0));
    for (best = 0, s = -1, k = -50; k <= 50; k++) {
        double c = proj(out, 0, t0 + D + k, in, t0, BL);
        if (c > s) { s = c; best = k; }
    }
    tone_resp(20000, 1000, fs, &mag, &ph);           /* retard du passe-bas de la tonalité (0,6 trame à 1 kHz) */
    TRUE("écho 100 ms : premier écho à 9 600 trames (+ retard de la tonalité)", best == lrint(-ph / (2 * M_PI * 1000) * fs));
    for (k = 0; k <= 3; k++) {
        double want = k == 0 ? 1 : 0.5 * pow(0.5, k - 1) * pow(mag, k) * cos(k * ph);
        snprintf(name, sizeof name, "écho 50 %%, répétitions 50 %% : passage %d", k);
        CHECK(name, 20 * log10(proj(out, 0, t0 + k * D, in, t0, BL) / b2), 20 * log10(want), 0.05);
    }
    CHECK("  voie droite identique", 20 * log10(proj(out, 1, t0 + 2 * D, in, t0, BL) / b2), 20 * log10(0.25 * mag * mag * cos(2 * ph)), 0.05);
    e = fxs(100, 100, 80, 2000, 0, 0, 60, 2, 40, 20); eq_sanitize(&e, fs); dsp_init(&d, fs, &e);
    fx_proc(&d, in, out, 0, (long)(fs * 0.5));
    tone_resp(2000, 1000, fs, &mag, &ph);
    CHECK("tonalité 2 kHz : premier écho (sinus 1 kHz)", 20 * log10(proj(out, 0, t0 + D, in, t0, BL) / b2), 20 * log10(mag * cos(ph)), 0.1);
    CHECK("tonalité 2 kHz : deuxième écho, plus sombre", 20 * log10(proj(out, 0, t0 + 2 * D, in, t0, BL) / b2),
          20 * log10(0.8 * mag * mag * cos(2 * ph)), 0.15);
    e = fxs(50, 375, 50, 20000, 0, 0, 60, 2, 40, 20); eq_sanitize(&e, 48000); dsp_init(&d, 48000, &e);
    fx_proc(&d, in, out, 0, (long)(48000 * 1.0));
    for (best = 0, s = -1, k = -50; k <= 50; k++) {
        double c = proj(out, 0, t0 + 18000 + k, in, t0, BL);
        if (c > s) { s = c; best = k; }
    }
    tone_resp(20000, 1000, 48000, &mag, &ph);
    TRUE("écho 375 ms à 48 kHz : premier écho à 18 000 trames", best == lrint(-ph / (2 * M_PI * 1000) * 48000));
    /* ---- ping-pong : son mono à gauche, puis répétitions alternées ---- */
    e = fxs(50, 100, 50, 20000, 1, 0, 60, 2, 40, 20); eq_sanitize(&e, fs); dsp_init(&d, fs, &e);
    fx_proc(&d, in, out, 0, (long)(fs * 0.6));
    tone_resp(20000, 1000, fs, &mag, &ph);
    CHECK("ping-pong : premier écho à gauche", 20 * log10(proj(out, 0, t0 + D, in, t0, BL) / b2), 20 * log10(0.5 * mag * cos(ph)), 0.05);
    TRUE("  rien à droite", fabs(proj(out, 1, t0 + D, in, t0, BL)) / b2 < 1e-4);
    CHECK("ping-pong : deuxième écho à droite", 20 * log10(proj(out, 1, t0 + 2 * D, in, t0, BL) / b2),
          20 * log10(0.25 * mag * mag * cos(2 * ph)), 0.05);
    TRUE("  rien à gauche", fabs(proj(out, 0, t0 + 2 * D, in, t0, BL)) / b2 < 1e-4);
    /* ---- bypass : la traîne continue, puis plus rien n'est calculé et la sortie redevient exacte ---- */
    for (t = (long)(4.0 * fs); t < (long)(6.5 * fs); t++) {   /* bruit à partir de 4 s */
        in[2 * t] = s24(0.3 * fx_noise()); in[2 * t + 1] = s24(0.3 * fx_noise());
    }
    e = fxs(50, 100, 50, 20000, 0, 0, 60, 2, 40, 20); eq_sanitize(&e, fs); dsp_init(&d, fs, &e);
    fx_proc(&d, in, out, 0, t0 + D + BL + 960);
    e.fx_bypass = 1; fx_set(&d, e);
    fx_proc(&d, in, out, t0 + D + BL + 960, N);
    tone_resp(20000, 1000, fs, &mag, &ph);
    CHECK("bypass après le premier écho : le troisième passe encore", 20 * log10(proj(out, 0, t0 + 3 * D, in, t0, BL) / b2),
          20 * log10(0.125 * pow(mag, 3) * cos(3 * ph)), 0.05);
    for (ok = 1, t = (long)(4.0 * fs); t < N; t++) ok &= out[2 * t] == in[2 * t] && out[2 * t + 1] == in[2 * t + 1];
    TRUE("  traîne finie : plus calculé, sortie au bit près", ok && !d.fx.eact && !d.fx.ract);
    e = fxs(50, 100, 50, 20000, 0, 0, 60, 2, 40, 20); eq_sanitize(&e, fs); dsp_init(&d, fs, &e);
    fx_proc(&d, in, out, 0, t0 + D + BL + 960);
    e.fx_on = 0; fx_set(&d, e);
    fx_proc(&d, in, out, t0 + D + BL + 960, (long)(4.5 * fs));
    TRUE("plugin désactivé après le premier écho : plus de deuxième écho", fabs(proj(out, 0, t0 + 2 * D, in, t0, BL)) / b2 < 1e-6);
    for (ok = 1, t = t0 + D + BL + 960 + (long)(0.03 * fs); t < (long)(4.5 * fs); t++) ok &= out[2 * t] == in[2 * t];
    TRUE("  sortie au bit près 30 ms après", ok && !d.fx.eact);
    /* ---- niveaux à zéro, ou bypass : rien n'est calculé ---- */
    e = fxs(0, 100, 50, 20000, 0, 0, 60, 2, 40, 20); eq_sanitize(&e, fs); dsp_init(&d, fs, &e);
    fx_proc(&d, in, out, (long)(4.0 * fs), N);
    for (ok = 1, t = (long)(4.0 * fs); t < N; t++) ok &= out[2 * t] == in[2 * t];
    TRUE("plugin activé, niveaux à 0 : au bit près", ok && !d.fx.eact && !d.fx.ract);
    e = fxs(50, 100, 50, 20000, 0, 40, 60, 2, 40, 20); e.fx_bypass = 1; eq_sanitize(&e, fs); dsp_init(&d, fs, &e);
    fx_proc(&d, in, out, (long)(4.0 * fs), N);
    for (ok = 1, t = (long)(4.0 * fs); t < N; t++) ok &= out[2 * t] == in[2 * t];
    TRUE("plugin activé, en bypass : au bit près", ok);
    e.fx_on = 0; e.fx_bypass = 0; eq_sanitize(&e, fs); dsp_init(&d, fs, &e);
    fx_proc(&d, in, out, (long)(4.0 * fs), N);
    for (ok = 1, t = (long)(4.0 * fs); t < N; t++) ok &= out[2 * t] == in[2 * t];
    TRUE("plugin désactivé, réglé : au bit près", ok);
    /* ---- redémarrage après la traîne : l'ancien son resté dans la ligne n'est jamais relu ---- */
    memset(in, 0, 2 * N * sizeof *in);
    for (t = 0; t < (long)(0.5 * fs); t++) { in[2 * t] = s24(0.3 * fx_noise()); in[2 * t + 1] = s24(0.3 * fx_noise()); }
    e = fxs(100, 500, 0, 20000, 0, 0, 60, 2, 40, 20); eq_sanitize(&e, fs); dsp_init(&d, fs, &e);
    fx_proc(&d, in, out, 0, (long)(0.5 * fs));
    e.echo_level = 0; fx_set(&d, e);
    fx_proc(&d, in, out, (long)(0.5 * fs), (long)(1.6 * fs));
    ok = !d.fx.eact;
    e.echo_level = 100; e.echo_time = 1200; fx_set(&d, e);
    fx_proc(&d, in, out, (long)(1.6 * fs), (long)(2.6 * fs));
    for (t = (long)(1.6 * fs); t < (long)(2.6 * fs); t++) ok &= out[2 * t] == 0 && out[2 * t + 1] == 0;
    TRUE("écho éteint puis relancé à 1,2 s : pas d'ancien son relu", ok);
    /* ---- temps tourné : la tête glisse (pas de saut), jusqu'au nouveau retard exact ---- */
    {
        double jump = 0, peak = 0, prev = 0;
        memset(in, 0, 2 * N * sizeof *in);
        for (t = 0; t < N; t++) in[2 * t] = in[2 * t + 1] = s24(0.3 * sin(2 * M_PI * 200 * t / fs));
        e = fxs(100, 300, 0, 20000, 0, 0, 60, 2, 40, 20); eq_sanitize(&e, fs); dsp_init(&d, fs, &e);
        fx_proc(&d, in, out, 0, (long)(0.5 * fs));
        e.echo_time = 120; fx_set(&d, e);
        fx_proc(&d, in, out, (long)(0.5 * fs), (long)(2.0 * fs));
        for (t = (long)(0.4 * fs); t < (long)(2.0 * fs); t++) {
            double y = f24(out[2 * t]) - f24(in[2 * t]);
            if (t > (long)(0.4 * fs)) jump = fmax(jump, fabs(y - prev));
            peak = fmax(peak, fabs(y)); prev = y;
        }
        printf("temps de l'écho tourné de 300 à 120 ms : plus grand saut %.4f (sinus 200 Hz, pente maximale %.4f)\n", jump,
               0.3 * 2 * M_PI * 200 / fs * 1.5);
        TRUE("  glissement sans saut, retard final exact (11 520 trames)", jump < 0.3 * 2 * M_PI * 200 / fs * 1.6
             && d.fx.ed == 11520.0);
    }
    /* ---- réverbération : durée réelle, amortissement, pré-délai, niveau, image stéréo ---- */
    {
        static const double T[] = { 0.5, 2.0, 6.0 };
        double rt, lr, on, en;
        for (k = 0; k < 3; k++) {
            rt = rev_rt60(fxs(0, 100, 0, 20000, 0, 100, 60, T[k], 0, 0), fs, 2.2 * T[k] + 0.3, 0);
            snprintf(name, sizeof name, "réverbération %.1f s (taille 60 %%, sans amortissement) : RT60", T[k]);
            printf("%-50s %.3f s (attendu %.1f) %s\n", name, rt, T[k], fabs(rt / T[k] - 1) < 0.1 ? "OK" : "ÉCHEC");
            fails += !(fabs(rt / T[k] - 1) < 0.1);
        }
        rt = rev_rt60(fxs(0, 100, 0, 20000, 0, 100, 0, 1.0, 0, 0), fs, 2.5, 0);
        printf("%-50s %.3f s (attendu 1,0) %s\n", "taille 0 %, 1 s : RT60", rt, fabs(rt - 1) < 0.1 ? "OK" : "ÉCHEC");
        fails += !(fabs(rt - 1) < 0.1);
        rt = rev_rt60(fxs(0, 100, 0, 20000, 0, 100, 100, 3.0, 0, 0), fs, 7.0, 0);
        printf("%-50s %.3f s (attendu 3,0) %s\n", "taille 100 %, 3 s : RT60", rt, fabs(rt / 3 - 1) < 0.1 ? "OK" : "ÉCHEC");
        fails += !(fabs(rt / 3 - 1) < 0.1);
        rt = rev_rt60(fxs(0, 100, 0, 20000, 0, 100, 60, 2.0, 50, 0), fs, 4.6, 4000);
        printf("%-50s %.3f s (attendu %.2f) %s\n", "amortissement 50 %, 2 s : RT60 à 4 kHz", rt, 2 * (1 - 0.46),
               fabs(rt / (2 * (1 - 0.46)) - 1) < 0.12 ? "OK" : "ÉCHEC");
        fails += !(fabs(rt / (2 * (1 - 0.46)) - 1) < 0.12);
        rt = rev_rt60(fxs(0, 100, 0, 20000, 0, 100, 60, 2.0, 50, 0), fs, 4.6, 250);
        printf("%-50s %.3f s (attendu 2,0) %s\n", "amortissement 50 %, 2 s : RT60 à 250 Hz", rt, fabs(rt / 2 - 1) < 0.1 ? "OK" : "ÉCHEC");
        fails += !(fabs(rt / 2 - 1) < 0.1);
        rt = rev_rt60(fxs(0, 100, 0, 20000, 0, 100, 60, 2.0, 0, 0), 48000, 4.6, 0);
        printf("%-50s %.3f s (attendu 2,0) %s\n", "à 48 kHz, 2 s : RT60", rt, fabs(rt / 2 - 1) < 0.1 ? "OK" : "ÉCHEC");
        fails += !(fabs(rt / 2 - 1) < 0.1);
        rt = rev_rt60(fxs(0, 100, 0, 20000, 0, 100, 60, 2.0, 0, 0), 192000, 4.6, 0);
        printf("%-50s %.3f s (attendu 2,0) %s\n", "à 192 kHz, 2 s : RT60", rt, fabs(rt / 2 - 1) < 0.1 ? "OK" : "ÉCHEC");
        fails += !(fabs(rt / 2 - 1) < 0.1);
        for (k = 0; k < 3; k++) {
            en = rev_energy(fxs(0, 100, 0, 20000, 0, 100, 60, T[k], 0, 0), fs, 3 * T[k] + 0.2, NULL, NULL);
            snprintf(name, sizeof name, "niveau 100 %%, %.1f s : énergie de la traîne", T[k]);
            CHECK(name, en, 0, 1.5);
        }
        en = rev_energy(fxs(0, 100, 0, 20000, 0, 100, 0, 2.0, 0, 0), fs, 6.2, NULL, NULL);
        CHECK("niveau 100 %, taille 0 % : énergie de la traîne", en, 0, 1.5);
        en = rev_energy(fxs(0, 100, 0, 20000, 0, 100, 100, 2.0, 0, 0), fs, 6.2, NULL, NULL);
        CHECK("niveau 100 %, taille 100 % : énergie de la traîne", en, 0, 1.5);
        en = rev_energy(fxs(0, 100, 0, 20000, 0, 25, 60, 2.0, 0, 0), fs, 6.2, NULL, NULL);
        CHECK("niveau 25 % : énergie de la traîne", en, 20 * log10(0.25), 1.5);
        rev_energy(fxs(0, 100, 0, 20000, 0, 100, 0, 2.0, 40, 100), fs, 0.5, &lr, &on);
        printf("pré-délai 100 ms, taille 0 %% : traîne à %.2f ms, droite / gauche au début %.1f dB\n", on, lr);
        TRUE("  arrivée après pré-délai + première ligne (107,5 ms ± 0,5)", on > 107.0 && on < 108.0);
        TRUE("  impulsion à gauche : début de traîne à gauche (droite < -30 dB)", lr < -30);
    }
    {   /* bypass de la réverbération : traîne qui s'éteint, puis sortie exacte */
        double tailE = 0;
        memset(in, 0, 2 * N * sizeof *in);
        for (t = 0; t < (long)(0.3 * fs); t++) { in[2 * t] = s24(0.3 * fx_noise()); in[2 * t + 1] = s24(0.3 * fx_noise()); }
        for (t = (long)(4.0 * fs); t < N; t++) { in[2 * t] = s24(0.3 * fx_noise()); in[2 * t + 1] = s24(0.3 * fx_noise()); }
        e = fxs(0, 100, 0, 20000, 0, 50, 60, 0.5, 40, 10); eq_sanitize(&e, fs); dsp_init(&d, fs, &e);
        fx_proc(&d, in, out, 0, (long)(0.3 * fs));
        e.fx_bypass = 1; fx_set(&d, e);
        fx_proc(&d, in, out, (long)(0.3 * fs), N);
        for (t = (long)(0.35 * fs); t < (long)(0.45 * fs); t++) tailE += f24(out[2 * t]) * f24(out[2 * t]);
        printf("réverbération mise en bypass : traîne de 50 à 150 ms après, %.1f dBFS RMS\n", 10 * log10(tailE / (0.1 * fs)));
        TRUE("  la traîne continue après le bypass", 10 * log10(tailE / (0.1 * fs)) > -50);
        for (ok = 1, t = (long)(4.0 * fs); t < N; t++) ok &= out[2 * t] == in[2 * t] && out[2 * t + 1] == in[2 * t + 1];
        TRUE("  traîne finie : plus calculée, sortie au bit près", ok && !d.fx.ract);
    }
    {   /* tous les réglages tournés au hasard toutes les 10 ms, répétitions jusqu'à 95 % : stable, valeurs finies */
        double peak = 0; long n; int fin = 1, i;
        e = fxs(50, 300, 50, 6000, 0, 50, 60, 2, 40, 20); eq_sanitize(&e, fs); dsp_init(&d, fs, &e);
        srand(42);
        for (n = 0; n + 960 <= N; n += 960) {
            eq_t r = e;
            for (t = n; t < n + 960; t++) { in[2 * t] = s24(0.3 * fx_noise()); in[2 * t + 1] = s24(0.3 * fx_noise()); }
            r.echo_level = rand() % 101; r.echo_time = 10 + rand() % 1991; r.echo_fb = rand() % 96;
            r.echo_tone = 500 + rand() % 19501; r.echo_ping = rand() % 2; r.rev_level = rand() % 101;
            r.rev_size = rand() % 101; r.rev_time = 0.2 + (rand() % 981) / 100.0; r.rev_damp = rand() % 101;
            r.rev_pre = rand() % 251; r.fx_bypass = rand() % 20 == 0;
            fx_set(&d, r);
            fx_proc(&d, in, out, n, n + 960);
            for (i = 0; i < REV_N; i++) { fin &= isfinite(d.fx.rs[i]); peak = fmax(peak, fabs(d.fx.rs[i])); }
            fin &= isfinite(d.fx.es[0]) && isfinite(d.fx.es[1]) && isfinite(d.fx.ed) && isfinite(d.fx.rpre);
        }
        printf("réglages tournés au hasard pendant 6,5 s : état de la réverbération jusqu'à %.2f\n", peak);
        TRUE("  stable, valeurs finies", fin && peak < 50);
    }
    {   /* charge : 10 s de bruit à 96 kHz, effets en service ou en bypass (temps processeur d'un cœur) */
        struct timespec a, b; double cpu[3]; int pass; long n;
        for (t = 0; t < N; t++) { in[2 * t] = s24(0.3 * fx_noise()); in[2 * t + 1] = s24(0.3 * fx_noise()); }
        for (pass = 0; pass < 3; pass++) {
            e = fxs(pass == 1 || pass == 2 ? 30 : 0, 350, 40, 6000, 0, pass == 2 ? 30 : 0, 60, 2, 40, 20);
            if (pass == 0) e.fx_on = 0;
            eq_sanitize(&e, fs); dsp_init(&d, fs, &e);
            clock_gettime(CLOCK_PROCESS_CPUTIME_ID, &a);
            for (n = 0; n < 10; n++) fx_proc(&d, in, out, (long)(0.5 * fs) * 0, (long)fs);
            clock_gettime(CLOCK_PROCESS_CPUTIME_ID, &b);
            cpu[pass] = ((b.tv_sec - a.tv_sec) + (b.tv_nsec - a.tv_nsec) / 1e9) / 10.0 * 100.0;
        }
        printf("charge à 96 kHz (calcul seul, %% d'un cœur) : tout en bypass %.1f, écho %.1f, écho + réverbération %.1f\n",
               cpu[0], cpu[1], cpu[2]);
    }
    {   /* bornes et lecture du fichier */
        const char *p = "/tmp/test_audiopitx_fx";
        FILE *f;
        e = fxs(500, 5, 120, 30000, 7, -3, 150, 50, -2, 900); e.fx_bypass = 3; eq_sanitize(&e, 44100);
        TRUE("bornes : 100 %, 10 ms, 95 %, 0,45 fs, 0 %, 100 %, 10 s, 0 %, 250 ms", e.echo_level == 100 && e.echo_time == 10
             && e.echo_fb == 95 && fabs(e.echo_tone - 19845) < 0.01 && e.echo_ping == 1 && e.rev_level == 0 && e.rev_size == 100
             && e.rev_time == 10 && e.rev_damp == 0 && e.rev_pre == 250 && e.fx_bypass == 1);
        e = fxs(-5, 9000, -1, 10, 0, 300, -9, 0.01, 300, -4); eq_sanitize(&e, 96000);
        TRUE("bornes basses et hautes : 0, 2 s, 0, 500 Hz, 100 %, 0, 0,2 s, 100 %, 0", e.echo_level == 0 && e.echo_time == 2000
             && e.echo_fb == 0 && e.echo_tone == 500 && e.rev_level == 100 && e.rev_size == 0 && e.rev_time == 0.2
             && e.rev_damp == 100 && e.rev_pre == 0);
        f = fopen(p, "w");
        fputs("FX_ON=1\nFX_BYPASS=0\nECHO_LEVEL=33\nECHO_TIME=480.5\nECHO_FB=61\nECHO_TONE=3500\nECHO_PING=1\n"
              "REV_LEVEL=12.5\nREV_SIZE=80\nREV_TIME=4.25\nREV_DAMP=70\nREV_PRE=45\n", f);
        fclose(f);
        eq_load(p, &e);
        unlink(p);
        TRUE("lecture du fichier (écho et réverbération)", e.fx_on == 1 && e.fx_bypass == 0 && e.echo_level == 33
             && e.echo_time == 480.5 && e.echo_fb == 61 && e.echo_tone == 3500 && e.echo_ping == 1 && e.rev_level == 12.5
             && e.rev_size == 80 && e.rev_time == 4.25 && e.rev_damp == 70 && e.rev_pre == 45);
        e = EQ_DEFAULT;
        TRUE("par défaut : hors service, en bypass", e.fx_on == 0 && e.fx_bypass == 1 && e.echo_level == 20 && e.rev_level == 25);
    }
    free(in); free(out);
}

/* ------------------------------------------------------------------ Délai analogique */

/* Plugin activé, pas en bypass ; paramétrique hors service : seul le délai agit. */
static eq_t dls(int mode, double time, double fb, double mix, double tone, double low, double drive, double mod)
{
    eq_t e = EQ_DEFAULT;
    e.eq_on = 0; e.dly_on = 1; e.dly_bypass = 0; e.dly_mode = mode;
    e.dly_time = time; e.dly_fb = fb; e.dly_mix = mix; e.dly_tone = tone; e.dly_low = low; e.dly_drive = drive;
    e.dly_mod = mod;
    return e;
}

/* Gain (dB) du son retardé seul (mélange 100 %) pour un sinus d'amplitude 0,05 à f, mesuré de 1,5 à 2,5 s. */
static double dly_gain(eq_t e, double f, double fs)
{
    const long N = (long)(2.5 * fs);
    int32_t in[2 * 256], out[2 * 256];
    double si = 0, so = 0; long n; int i;
    dsp_t d; meters_t m;
    eq_sanitize(&e, fs); dsp_init(&d, fs, &e); memset(&m, 0, sizeof m);
    for (n = 0; n < N; n += 256) {
        for (i = 0; i < 256; i++) in[2 * i] = in[2 * i + 1] = s24(0.05 * sin(2 * M_PI * f * (n + i) / fs));
        process(&d, &m, in, 256, out);
        if (n >= (long)(1.5 * fs))
            for (i = 0; i < 256; i++) { si += pow(f24(in[2 * i]), 2); so += pow(f24(out[2 * i]), 2); }
    }
    return 10 * log10(so / si);
}

static void dly_tests(void)
{
    const double fs = 96000;
    const long N = (long)(8 * fs);
    int32_t *in = calloc(2 * N, sizeof *in), *out = calloc(2 * N, sizeof *out);
    dsp_t d; eq_t e; long t, best; int ok; double v, b;

    /* ---- temps exact, son direct absent à 100 % ---- */
    in[2 * (long)(0.1 * fs)] = s24(0.1);
    e = dls(DLY_TAPE, 100, 0, 100, 20000, 20, 0, 0); eq_sanitize(&e, fs); dsp_init(&d, fs, &e);
    fx_proc(&d, in, out, 0, (long)(0.5 * fs));
    for (best = 0, v = 0, t = 0; t < (long)(0.5 * fs); t++) if (fabs(f24(out[2 * t])) > v) { v = fabs(f24(out[2 * t])); best = t; }
    printf("délai 100 ms, mélange 100 %% : pic à %ld trames de l'impulsion, son direct %.2g\n", best - (long)(0.1 * fs),
           fabs(f24(out[2 * (long)(0.1 * fs)])));
    TRUE("  pic à 9 600 trames (+ 2 au plus, passe-bas), direct absent", best - (long)(0.1 * fs) >= 9600
         && best - (long)(0.1 * fs) <= 9602 && fabs(f24(out[2 * (long)(0.1 * fs)])) < 1e-6);
    /* ---- mélange : 50 % = -3 dB chacun ; 0 % = son direct au bit près ---- */
    e.dly_mix = 50; eq_sanitize(&e, fs); dsp_init(&d, fs, &e);
    fx_proc(&d, in, out, 0, (long)(0.5 * fs));
    CHECK("mélange 50 % : son direct (impulsion 0,1)", f24(out[2 * (long)(0.1 * fs)]), 0.1 * M_SQRT1_2, 2e-6);
    memset(in, 0, 2 * N * sizeof *in);
    for (t = 0; t < (long)(2 * fs); t++) in[2 * t] = in[2 * t + 1] = s24(0.3 * fx_noise());
    e = dls(DLY_TAPE, 250, 60, 0, 6000, 80, 50, 50); eq_sanitize(&e, fs); dsp_init(&d, fs, &e);
    fx_proc(&d, in, out, 0, (long)(2 * fs));
    for (ok = 1, t = 0; t < (long)(2 * fs); t++) ok &= out[2 * t] == in[2 * t] && out[2 * t + 1] == in[2 * t + 1];
    TRUE("mélange 0 % : son direct seul, au bit près", ok && d.dly.act);
    /* ---- répétitions : salve de 1 kHz (10 ms, faible niveau), projetée sur chaque répétition ---- */
    {
        const long t0 = (long)(0.1 * fs), BL = (long)(0.01 * fs), D = (long)(0.2 * fs);
        double p1, p2, p3, b2 = 0;
        memset(in, 0, 2 * N * sizeof *in);
        for (t = 0; t < BL; t++) {
            v = 0.05 * sin(2 * M_PI * 1000 * t / fs) * (0.5 - 0.5 * cos(2 * M_PI * t / BL));
            in[2 * (t0 + t)] = in[2 * (t0 + t) + 1] = s24(v);
            b2 += pow(f24(in[2 * (t0 + t)]), 2);
        }
        e = dls(DLY_TAPE, 200, 50, 100, 20000, 20, 0, 0); eq_sanitize(&e, fs); dsp_init(&d, fs, &e);
        fx_proc(&d, in, out, 0, (long)(1.0 * fs));
        p1 = proj(out, 0, t0 + D, in, t0, BL) / b2;
        p2 = proj(out, 0, t0 + 2 * D, in, t0, BL) / b2;
        p3 = proj(out, 0, t0 + 3 * D, in, t0, BL) / b2;
        printf("répétitions 50 %% : 1re %.4f, 2e / 1re %.4f, 3e / 2e %.4f\n", p1, p2 / p1, p3 / p2);
        TRUE("  1re répétition au niveau du son, puis divisées par 2", fabs(p1 - 1) < 0.01 && fabs(p2 / p1 - 0.5) < 0.01
             && fabs(p3 / p2 - 0.5) < 0.01);
    }
    /* ---- filtres de la boucle ---- */
    v = dly_gain(dls(DLY_TAPE, 50, 0, 100, 1000, 20, 0, 0), 4000, fs);
    printf("bande, tonalité 1 kHz (12 dB par octave), sinus 4 kHz : %.2f dB (Butterworth : -24,1)\n", v);
    TRUE("  -24,1 dB ± 0,6", fabs(v + 24.1) < 0.6);
    v = dly_gain(dls(DLY_TAPE, 50, 0, 100, 20000, 200, 0, 0), 200, fs);
    CHECK("coupe-bas 200 Hz, sinus 200 Hz (dB)", v, -3.01, 0.15);
    v = dly_gain(dls(DLY_TAPE, 50, 0, 100, 20000, 20, 0, 0), 1000, fs);
    CHECK("tout ouvert, 1 kHz (dB)", v, 0, 0.05);
    b = 0.8 * DLY_STAGES / (4 * 0.3);
    v = dly_gain(dls(DLY_BBD, 300, 0, 100, 20000, 20, 0, 0), b, fs);
    printf("BBD 300 ms : bande passante %.0f Hz (24 dB par octave), sinus à cette fréquence : %.2f dB\n", b, v);
    TRUE("  -3,0 dB ± 0,2", fabs(v + 3.01) < 0.2);
    v = dly_gain(dls(DLY_BBD, 300, 0, 100, 20000, 20, 0, 0), 2 * b, fs);
    CHECK("  une octave au-dessus (dB, Butterworth 4 pôles : -24,1)", v, -24.1, 0.6);
    v = dly_gain(dls(DLY_BBD, 60, 0, 100, 20000, 20, 0, 0), b, fs);
    CHECK("BBD 60 ms, même fréquence : presque rien (dB)", v, 0, 0.1);
    /* ---- saturation : petit signal tel quel, fort signal plafonné ---- */
    v = dly_gain(dls(DLY_TAPE, 50, 0, 100, 20000, 20, 100, 0), 1000, fs);
    CHECK("saturation 100 %, bande, petit signal (dB)", v, 0, 0.1);
    /* ---- temps tourné : la lecture glisse jusqu'au nouveau retard, sans saut ---- */
    {
        double jump = 0, prev = 0, y;
        for (t = 0; t < N; t++) in[2 * t] = in[2 * t + 1] = s24(0.05 * sin(2 * M_PI * 200 * t / fs));
        e = dls(DLY_TAPE, 300, 0, 100, 20000, 20, 0, 0); eq_sanitize(&e, fs); dsp_init(&d, fs, &e);
        fx_proc(&d, in, out, 0, (long)(0.5 * fs));
        e.dly_time = 120; fx_set(&d, e);
        fx_proc(&d, in, out, (long)(0.5 * fs), (long)(2.0 * fs));
        for (t = (long)(0.4 * fs); t < (long)(2.0 * fs); t++) {
            y = f24(out[2 * t]);
            if (t > (long)(0.4 * fs)) jump = fmax(jump, fabs(y - prev));
            prev = y;
        }
        printf("temps tourné de 300 à 120 ms : plus grand saut %.5f (pente maximale x 1,5 : %.5f)\n", jump,
               0.05 * 2 * M_PI * 200 / fs * 1.5);
        TRUE("  glissement sans saut, retard final exact (11 520 trames)", jump < 0.05 * 2 * M_PI * 200 / fs * 1.6
             && d.dly.dd == 11520.0);
    }
    /* ---- modulation : écart de lecture attendu, voies décalées en BBD ---- */
    {
        double m0 = 0, m1 = 0, cross = 1e9;
        int mode;
        for (mode = 0; mode < 2; mode++) {
            e = dls(mode, 350, 0, 100, 20000, 20, 0, 100); eq_sanitize(&e, fs); dsp_init(&d, fs, &e);
            m0 = m1 = 0; cross = 1e9;
            for (t = 0; t < (long)(6 * fs); t += 256) {
                fx_proc(&d, in, out, t % (long)fs, t % (long)fs + 256);
                m0 = fmax(m0, fabs(d.dly.m[0]));
                m1 = fmax(m1, fabs(d.dly.m[1]));
                if (fabs(d.dly.m[0]) > 0.98 * 1.35 * 96) cross = fmin(cross, fabs(d.dly.m[1]));
            }
            printf("modulation 100 %%, %s 350 ms : écart jusqu'à %.2f ms (gauche), %.2f ms (droite)\n",
                   mode ? "BBD" : "bande", m0 / 96, m1 / 96);
            if (mode == DLY_TAPE)
                TRUE("  bande : 1 à 2,3 ms, voies identiques", m0 / 96 > 1.0 && m0 / 96 < 2.3 && m0 == m1);
            else
                TRUE("  BBD : 1,35 ms, droite décalée d'un quart de tour", fabs(m0 / 96 - 1.35) < 0.02
                     && fabs(m1 / 96 - 1.35) < 0.02 && cross < 0.1 * 1.35 * 96);
        }
    }
    /* ---- répétitions à 110 % : la boucle monte puis se tient au plafond, valeurs finies ---- */
    {
        double peak = 0; int fin = 1;
        memset(in, 0, 2 * N * sizeof *in);
        for (t = 0; t < (long)(0.3 * fs); t++) { in[2 * t] = s24(0.3 * fx_noise()); in[2 * t + 1] = s24(0.3 * fx_noise()); }
        e = dls(DLY_TAPE, 150, 110, 100, 6000, 80, 0, 30); eq_sanitize(&e, fs); dsp_init(&d, fs, &e);
        fx_proc(&d, in, out, 0, N);
        for (t = (long)(6 * fs); t < N; t++) { v = f24(out[2 * t]); fin &= isfinite(v); peak = fmax(peak, fabs(v)); }
        printf("répétitions 110 %%, saturation 0 : niveau tenu %.3f après 6 s\n", peak);
        TRUE("  auto-oscillation tenue, bornée", fin && peak > 0.05 && peak < 1.05);
        e.dly_drive = 100; e.dly_mode = DLY_BBD; fx_set(&d, e);
        fx_proc(&d, in, out, 0, (long)(4 * fs));
        for (peak = 0, t = (long)(3 * fs); t < (long)(4 * fs); t++) peak = fmax(peak, fabs(f24(out[2 * t])));
        printf("  BBD, saturation 100 %% : niveau tenu %.3f (plafond 1/3)\n", peak);
        TRUE("  plafonné par la saturation (sous 0,36)", peak < 0.36);
        /* bypass : l'auto-oscillation continue, puis est coupée au bout de 30 s ; ensuite au bit près */
        e.dly_bypass = 1; fx_set(&d, e);
        memset(in, 0, 2 * N * sizeof *in);
        for (t = 0; t < N; t++) in[2 * t] = in[2 * t + 1] = s24(0.01 * sin(2 * M_PI * 440 * t / fs));
        for (t = 0; t < 4; t++) fx_proc(&d, in, out, 0, N);              /* 32 s */
        fx_proc(&d, in, out, 0, (long)(1 * fs));
        for (ok = 1, t = (long)(0.5 * fs); t < (long)(1 * fs); t++) ok &= out[2 * t] == in[2 * t];
        TRUE("  bypass : coupée au bout de 30 s, puis au bit près", ok && !d.dly.act);
    }
    /* ---- bypass : son direct revenu, répétitions qui s'éteignent, puis au bit près ---- */
    {
        const long t0 = (long)(0.1 * fs), BL = (long)(0.01 * fs), D = (long)(0.1 * fs);
        double b2 = 0, p1, p3;
        memset(in, 0, 2 * N * sizeof *in);
        for (t = 0; t < BL; t++) {
            v = 0.05 * sin(2 * M_PI * 1000 * t / fs) * (0.5 - 0.5 * cos(2 * M_PI * t / BL));
            in[2 * (t0 + t)] = in[2 * (t0 + t) + 1] = s24(v);
            b2 += pow(f24(in[2 * (t0 + t)]), 2);
        }
        for (t = (long)(0.15 * fs); t < N; t++) in[2 * t] = in[2 * t + 1] = s24(0.02 * sin(2 * M_PI * 300 * t / fs));
        e = dls(DLY_TAPE, 100, 60, 50, 20000, 20, 0, 0); eq_sanitize(&e, fs); dsp_init(&d, fs, &e);
        fx_proc(&d, in, out, 0, (long)(0.15 * fs));
        e.dly_bypass = 1; fx_set(&d, e);
        fx_proc(&d, in, out, (long)(0.15 * fs), N);
        p1 = proj(out, 0, t0 + D, in, t0, BL) / b2;
        p3 = proj(out, 0, t0 + 3 * D, in, t0, BL) / b2;
        printf("bypass après la salve : 1re répétition %.3f, 3e %.3f (attendu %.3f et %.3f)\n", p1, p3, M_SQRT1_2,
               M_SQRT1_2 * 0.36);
        TRUE("  les répétitions continuent", fabs(p1 - M_SQRT1_2) < 0.02 && fabs(p3 - M_SQRT1_2 * 0.36) < 0.02);
        for (ok = 1, t = (long)(7 * fs); t < N; t++) ok &= out[2 * t] == in[2 * t] && out[2 * t + 1] == in[2 * t + 1];
        TRUE("  éteintes : plus calculé, sortie au bit près", ok && !d.dly.act);
        e.dly_bypass = 0; fx_set(&d, e);                                  /* relancé : rien de l'ancien son */
        memset(in, 0, 2 * N * sizeof *in);
        fx_proc(&d, in, out, 0, (long)(1 * fs));
        for (ok = 1, t = 0; t < (long)(1 * fs); t++) ok &= out[2 * t] == 0 && out[2 * t + 1] == 0;
        TRUE("  relancé sur du silence : aucun ancien son relu", ok);
    }
    /* ---- plugin désactivé : retour coupé en 20 ms ; en bypass ou désactivé : au bit près ---- */
    for (t = 0; t < N; t++) { in[2 * t] = s24(0.3 * fx_noise()); in[2 * t + 1] = s24(0.3 * fx_noise()); }
    e = dls(DLY_BBD, 200, 80, 40, 5000, 80, 30, 30); eq_sanitize(&e, fs); dsp_init(&d, fs, &e);
    fx_proc(&d, in, out, 0, (long)(1 * fs));
    e.dly_on = 0; fx_set(&d, e);
    fx_proc(&d, in, out, (long)(1 * fs), (long)(1.2 * fs));
    for (ok = 1, t = (long)(1.03 * fs); t < (long)(1.2 * fs); t++) ok &= out[2 * t] == in[2 * t];
    TRUE("plugin désactivé : au bit près 30 ms après", ok && !d.dly.act);
    e = dls(DLY_TAPE, 200, 80, 40, 5000, 80, 30, 30); e.dly_bypass = 1; eq_sanitize(&e, fs); dsp_init(&d, fs, &e);
    fx_proc(&d, in, out, 0, (long)(1 * fs));
    for (ok = 1, t = 0; t < (long)(1 * fs); t++) ok &= out[2 * t] == in[2 * t];
    TRUE("plugin activé, en bypass : au bit près", ok && !d.dly.act);
    /* ---- réglages tournés au hasard toutes les 10 ms : stable, valeurs finies ---- */
    {
        double peak = 0; long n; int fin = 1, c, s;
        e = dls(DLY_TAPE, 300, 50, 50, 6000, 80, 20, 20); eq_sanitize(&e, fs); dsp_init(&d, fs, &e);
        srand(7);
        for (n = 0; n + 960 <= N; n += 960) {
            eq_t r = e;
            r.dly_mode = rand() % 2; r.dly_time = 10 + rand() % 1991; r.dly_fb = rand() % 111; r.dly_mix = rand() % 101;
            r.dly_tone = 500 + rand() % 19501; r.dly_low = 20 + rand() % 981; r.dly_drive = rand() % 101;
            r.dly_mod = rand() % 101; r.dly_bypass = rand() % 20 == 0;
            fx_set(&d, r);
            fx_proc(&d, in, out, n, n + 960);
            for (c = 0; c < 2; c++) {
                fin &= isfinite(d.dly.hs[c]);
                for (s = 0; s < 2; s++) fin &= isfinite(d.dly.ls[c][s].s1) && isfinite(d.dly.ls[c][s].s2);
            }
            for (t = n; t < n + 960; t++) peak = fmax(peak, fabs(f24(out[2 * t])));
        }
        printf("réglages tournés au hasard pendant 8 s : sortie jusqu'à %.2f\n", peak);
        TRUE("  stable, valeurs finies", fin);
    }
    /* ---- charge : 10 s de bruit à 96 kHz (temps processeur d'un cœur) ---- */
    {
        struct timespec a, c; double cpu[3]; int pass, k;
        for (pass = 0; pass < 3; pass++) {
            e = dls(pass == 2 ? DLY_BBD : DLY_TAPE, 350, 40, 30, 4500, 80, 20, 20);
            if (pass == 0) e.dly_bypass = 1;
            eq_sanitize(&e, fs); dsp_init(&d, fs, &e);
            clock_gettime(CLOCK_PROCESS_CPUTIME_ID, &a);
            for (k = 0; k < 10; k++) fx_proc(&d, in, out, 0, (long)fs);
            clock_gettime(CLOCK_PROCESS_CPUTIME_ID, &c);
            cpu[pass] = ((c.tv_sec - a.tv_sec) + (c.tv_nsec - a.tv_nsec) / 1e9) / 10.0 * 100.0;
        }
        printf("charge à 96 kHz (calcul seul, %% d'un cœur) : bypass %.1f, bande %.1f, BBD %.1f\n", cpu[0], cpu[1], cpu[2]);
    }
    /* ---- bornes, lecture du fichier, défaut ---- */
    {
        const char *path = "/tmp/test_audiopitx_dly";
        FILE *f;
        e = dls(7, 1, 500, 300, 99999, 1, 300, 300); e.dly_bypass = 5; eq_sanitize(&e, 44100);
        TRUE("bornes hautes : bande, 10 ms, 110 %, 100 %, 0,45 fs, 20 Hz, 100 %, 100 %", e.dly_mode == DLY_TAPE
             && e.dly_time == 10 && e.dly_fb == 110 && e.dly_mix == 100 && fabs(e.dly_tone - 19845) < 0.01
             && e.dly_low == 20 && e.dly_drive == 100 && e.dly_mod == 100 && e.dly_bypass == 1);
        e = dls(1, 9000, -3, -3, 10, 5000, -1, -1); eq_sanitize(&e, 96000);
        TRUE("bornes : BBD, 2 s, 0, 0, 500 Hz, 1 kHz, 0, 0", e.dly_mode == DLY_BBD && e.dly_time == 2000 && e.dly_fb == 0
             && e.dly_mix == 0 && e.dly_tone == 500 && e.dly_low == 1000 && e.dly_drive == 0 && e.dly_mod == 0);
        f = fopen(path, "w");
        fputs("DLY_ON=1\nDLY_BYPASS=0\nDLY_MODE=1\nDLY_TIME=480.5\nDLY_FB=61\nDLY_MIX=42\nDLY_TONE=3500\nDLY_LOW=150\n"
              "DLY_DRIVE=33\nDLY_MOD=12.5\n", f);
        fclose(f);
        eq_load(path, &e);
        unlink(path);
        TRUE("lecture du fichier (délai)", e.dly_on == 1 && e.dly_bypass == 0 && e.dly_mode == 1 && e.dly_time == 480.5
             && e.dly_fb == 61 && e.dly_mix == 42 && e.dly_tone == 3500 && e.dly_low == 150 && e.dly_drive == 33
             && e.dly_mod == 12.5);
        e = EQ_DEFAULT;
        TRUE("par défaut : hors service, en bypass, bande 350 ms", e.dly_on == 0 && e.dly_bypass == 1 && e.dly_mode == DLY_TAPE
             && e.dly_time == 350 && e.dly_mix == 30);
    }
    free(in); free(out);
}

/* ------------------------------------------------------------------ Filtre double, kill, sirène dub */
static eq_t flt2(int type, int slope, double f, double res, double gain)
{
    eq_t e = EQ_DEFAULT;
    e.bypass = 1;
    e.flt_on = 1; e.flt_bypass = 1;
    e.flt2_bypass = 0; e.flt2_type = type; e.flt2_slope = slope; e.flt2_freq = f; e.flt2_res = res; e.flt2_gain = gain;
    return e;
}
static double fth(int type, int slope, double fc, double res, double f)
{
    eq_t t = EQ_DEFAULT;
    t.flt_type = type; t.flt_slope = slope; t.flt_freq = fc; t.flt_res = res; t.flt_gain = 0;
    return flt_theory(&t, f, 96000);
}
/* Plus grand saut d'un échantillon au suivant (sinus 0,25 à f) quand le réglage passe à *later au quart du temps,
 * sur 20 ms autour du changement */
static double switch_jump(eq_t e, eq_t later, double f)
{
    dsp_t d; meters_t m; const double fs = 96000; int32_t in[2 * 240], out[2 * 240]; int n, i; double prev = 0, jmax = 0;
    eq_sanitize(&e, fs); eq_sanitize(&later, fs); dsp_init(&d, fs, &e); memset(&m, 0, sizeof m);
    for (n = 0; n < 400; n++) {
        if (n == 100) d.tgt = later;
        for (i = 0; i < 240; i++) {
            double x = 0.25 * sin(2 * M_PI * f * (n * 240 + i) / fs);
            in[2 * i] = in[2 * i + 1] = (int32_t)lrint(x * 2147483647.0);
        }
        process(&d, &m, in, 240, out);
        for (i = 0; i < 240; i++) {
            double y = (out[2 * i] >> 8) / 8388608.0;
            if (n >= 95 && n < 110) jmax = fmax(jmax, fabs(y - prev));
            prev = y;
        }
    }
    return jmax;
}
static void flt2_sir_tests(void)
{
    eq_t e, l; int ex, i;
    printf("\n--- filtre double et kill ---\n");
    e = flt2(FLT_HP, 0, 1000, 0, 0);
    CHECK("filtre 2 seul : passe-haut 12 dB 1 kHz (1 kHz)", run(e, 1000, 24, 2, NULL), -3.01, 0.05);
    CHECK("filtre 2 seul : passe-haut 12 dB 1 kHz (250 Hz)", run(e, 250, 24, 2, NULL), fth(FLT_HP, 0, 1000, 0, 250), 0.05);
    e.flt_bypass = 0; e.flt_type = FLT_LP; e.flt_slope = 0; e.flt_freq = 1000; e.flt_res = 0; e.flt_gain = 0;
    CHECK("filtres 1 et 2 en série : passe-bas + passe-haut 1 kHz (1 kHz)", run(e, 1000, 24, 2, NULL), -6.02, 0.05);
    e.flt2_gain = -6; e.flt_gain = 3;
    CHECK("  gains des deux filtres additionnés (-3 dB)", run(e, 1000, 24, 2, NULL), -9.02, 0.05);
    e = flt(FLT_LP, 0, 1000, 60, 0); e.flt_kill = 1;
    CHECK("kill du passe-bas 12 dB 1 kHz : passe-haut Butterworth (100 Hz)", run(e, 100, 24, 2, NULL), fth(FLT_HP, 0, 1000, 0, 100), 0.1);
    CHECK("  (5 kHz)", run(e, 5000, 24, 2, NULL), fth(FLT_HP, 0, 1000, 0, 5000), 0.05);
    e = flt(FLT_LP, 1, 300, 80, 0); e.flt_kill = 1;
    CHECK("kill du passe-bas 24 dB 300 Hz : passe-haut 24 dB (100 Hz)", run(e, 100, 24, 2, NULL), fth(FLT_HP, 1, 300, 0, 100), 0.1);
    e = flt(FLT_HP, 1, 4000, 30, 0); e.flt_kill = 1;
    CHECK("kill du passe-haut 24 dB 4 kHz : passe-bas 24 dB (12 kHz)", run(e, 12000, 24, 2, NULL), fth(FLT_LP, 1, 4000, 0, 12000), 0.2);
    e = flt(FLT_BP, 0, 1000, 60, 0); e.flt_kill = 1;
    TRUE("kill du passe-bande 1 kHz : réjecteur, -40 dB au moins au centre", run(e, 1000, 24, 2, NULL) < -40);
    CHECK("  loin du centre (100 Hz) : presque intact", run(e, 100, 24, 2, NULL), 0, 0.1);
    e = flt(FLT_LP, 0, 1000, 0, 0); e.flt_kill = 1; e.flt_bypass = 1; run(e, 2000, 24, 2, &ex);
    TRUE("kill d'un filtre en bypass : sans effet, au bit près", ex);
    e = flt2(FLT_HP, 0, 1000, 0, 0); e.flt2_kill = 1;
    CHECK("kill du filtre 2 (passe-haut 1 kHz -> passe-bas, 100 Hz)", run(e, 100, 24, 2, NULL), fth(FLT_LP, 0, 1000, 0, 100), 0.05);
    e = flt(FLT_LP, 0, 1000, 40, 0); l = e; l.flt_kill = 1;
    CHECK("kill enclenché en cours de lecture (100 Hz)", run2(e, &l, 100, 24, 2, NULL, NULL), fth(FLT_HP, 0, 1000, 0, 100), 0.1);
    {
        double j = switch_jump(e, l, 100), nat = 2 * M_PI * 100 / 96000 * 0.25 * 1.2;
        printf("kill enclenché : plus grand saut %.5f (sinus seul : %.5f)\n", j, nat);
        TRUE("  sans clic (saut au plus celui du sinus)", j <= nat * 1.5);
        j = switch_jump(l, e, 100);
        TRUE("  relâché sans clic", j <= nat * 1.5);
    }
    e = flt(FLT_LP, 0, 1000, 0, 0); l = e; l.flt_kill = 1; e.flt_bypass = 1; e.flt2_bypass = 1; l.flt_bypass = 1; l.flt2_bypass = 1;
    run(e, 1000, 24, 2, &ex);
    TRUE("deux filtres en bypass : au bit près", ex);
    e = flt2(9, 4, 1e9, 500, 99); eq_sanitize(&e, 48000);
    TRUE("filtre 2 : bornes (type, pente, 0,45 x fs, résonance, gain)", e.flt2_type == FLT_HP && e.flt2_slope == 1
         && fabs(e.flt2_freq - 20000) < 0.01 && e.flt2_res == 100 && e.flt2_gain == 12);
    {
        const char *path = "/tmp/test_dsp_flt2.txt";
        FILE *f = fopen(path, "w");
        fputs("FLT_KILL=1\nFLT2_BYPASS=0\nFLT2_TYPE=2\nFLT2_SLOPE=1\nFLT2_FREQ=2500\nFLT2_RES=40\nFLT2_GAIN=-3\nFLT2_KILL=1\n"
              "SIR_ON=1\nSIR_WAVE=3\nSIR_PITCH=880\nSIR_LFO=4\nSIR_RATE=7.5\nSIR_DEPTH=12\nSIR_SWEEP=-24\nSIR_ATTACK=20\n"
              "SIR_RELEASE=1500\nSIR_TONE=3000\nSIR_LEVEL=-12\n", f);
        fclose(f);
        eq_load(path, &e); eq_sanitize(&e, 96000);
        TRUE("lecture du filtre 2 et des kills", e.flt_kill == 1 && e.flt2_bypass == 0 && e.flt2_type == FLT_BP
             && e.flt2_slope == 1 && e.flt2_freq == 2500 && e.flt2_res == 40 && e.flt2_gain == -3 && e.flt2_kill == 1);
        TRUE("lecture de la sirène", e.sir_on == 1 && e.sir_wave == SIR_SAW && e.sir_pitch == 880 && e.sir_lfo == LFO_DOWN
             && e.sir_rate == 7.5 && e.sir_depth == 12 && e.sir_sweep == -24 && e.sir_attack == 20 && e.sir_release == 1500
             && e.sir_tone == 3000 && e.sir_level == -12);
        remove(path);
    }

    printf("\n--- sirène dub ---\n");
    {
        dsp_t d; meters_t m; int32_t in[2 * 256], out[2 * 256]; int n, okx = 1, cross = 0, lastpos = 0, act_end = 1;
        double y[2][BLOCK], peak = 0, jmax = 0, prev = 0;
        e = EQ_DEFAULT; e.sir_on = 1; e.sir_depth = 0; e.sir_level = -18; e.sir_tone = 20000; e.sir_wave = SIR_SQUARE;
        e.sir_pitch = 600; e.sir_attack = 5; e.sir_release = 300; e.sir_sweep = 0;
        eq_sanitize(&e, 96000); dsp_init(&d, 96000, &e); memset(&m, 0, sizeof m);
        memset(in, 0, sizeof in);
        for (i = 0; i < 2 * 256; i++) in[i] = (int32_t)((i * 7919) % 65536 - 32768) * 256;
        for (n = 0; n < 40; n++) {                   /* sirène en service, pas déclenchée : au bit près */
            process(&d, &m, in, 256, out);
            for (i = 0; i < 2 * 256; i++) if (out[i] != (int32_t)((uint32_t)in[i] & 0xFFFFFF00u)) okx = 0;
        }
        TRUE("sirène en service, muette : son au bit près", okx);
        memset(in, 0, sizeof in);
        d.sir.gate = 1;
        for (n = 0; n < 375; n++) {                  /* 1 s déclenchée, sur un silence */
            process(&d, &m, in, 256, out);
            for (i = 0; i < 256; i++) {
                double v = (out[2 * i] >> 8) / 8388608.0;
                if (n > 0 && n * 256 + i > 9600) peak = fmax(peak, fabs(v));
                jmax = fmax(jmax, fabs(v - prev));
                if (n >= 187 && prev <= 0 && v > 0) cross++;
                if (out[2 * i] != out[2 * i + 1]) okx = 0;
                prev = v;
            }
        }
        printf("sirène carrée 600 Hz, -18 dBFS : crête %.4f, %d passages par zéro en 0,5 s\n", peak, cross);
        CHECK("  niveau de crête (-18 dBFS, ondulation du carré : +1,1 dB)", 20 * log10(peak), -16.9, 0.3);
        TRUE("  hauteur : 600 Hz (±1 %)", abs(cross - 300) <= 3);
        TRUE("  même son sur les deux voies", okx);
        d.sir.gate = 0;
        for (n = 0; n < 375; n++) {                  /* relâchement 300 ms : éteinte en moins de 1 s */
            process(&d, &m, in, 256, out);
            for (i = 0; i < 256; i++) {
                double v = (out[2 * i] >> 8) / 8388608.0;
                jmax = fmax(jmax, fabs(v - prev));
                prev = v;
                if (v != 0) lastpos = n;
            }
        }
        act_end = d.sir.act;
        printf("relâchement : dernier son au bloc %d (%.0f ms), plus grand saut %.4f\n", lastpos, lastpos * 256 / 96.0, jmax);
        TRUE("  éteinte, plus calculée, en moins de 0,4 s (relâchement 300 ms)", !act_end && lastpos * 256 / 96000.0 < 0.4);
        okx = 1; for (i = 0; i < 2 * 256; i++) in[i] = (int32_t)((i * 7919) % 65536 - 32768) * 256;
        process(&d, &m, in, 256, out);
        for (i = 0; i < 2 * 256; i++) if (out[i] != (int32_t)((uint32_t)in[i] & 0xFFFFFF00u)) okx = 0;
        TRUE("  ensuite : au bit près", okx);
        /* plugin désactivé : déclenchement sans effet */
        e.sir_on = 0; eq_sanitize(&e, 96000); d.tgt = e; d.sir.gate = 1;
        process(&d, &m, in, 256, out); okx = 1;
        for (i = 0; i < 2 * 256; i++) if (out[i] != (int32_t)((uint32_t)in[i] & 0xFFFFFF00u)) okx = 0;
        TRUE("plugin désactivé : déclenchement sans effet", okx && !d.sir.act);
        /* glissé : relâchement 1 s vers -12 demi-tons, hauteur divisée par deux à la fin */
        e = EQ_DEFAULT; e.sir_on = 1; e.sir_depth = 0; e.sir_wave = SIR_SINE; e.sir_pitch = 800; e.sir_release = 1000;
        e.sir_sweep = -12; e.sir_level = -6; e.sir_tone = 20000; eq_sanitize(&e, 96000);
        sir_init(&d.sir); d.tgt = e; d.sir.gate = 1;
        for (n = 0; n < 40; n++) { memset(y, 0, sizeof y); sir_block(&d.sir, &e, 96000, y, BLOCK); }
        d.sir.gate = 0; cross = 0; prev = 0;
        for (n = 0; n < 375; n++) {
            memset(y, 0, sizeof y); sir_block(&d.sir, &e, 96000, y, BLOCK);
            for (i = 0; i < BLOCK; i++) { if (n >= 375 - 37 && prev <= 0 && y[0][i] > 0) cross++; prev = y[0][i]; }
        }
        printf("glissé -12 demi-tons : %d passages par zéro dans les derniers 0,1 s (400 Hz attendus : 40)\n", cross);
        TRUE("  hauteur à la fin du relâchement : 400 Hz (±5 %)", abs(cross - 40) <= 2);
        /* modulation carrée ± 12 demi-tons à 2 Hz : alternance 1 600 Hz / 400 Hz */
        e.sir_depth = 12; e.sir_lfo = LFO_SQUARE; e.sir_rate = 2; e.sir_release = 300; eq_sanitize(&e, 96000);
        sir_init(&d.sir); d.sir.gate = 1; cross = 0; prev = 0;
        for (n = 0; n < 94; n++) {                   /* 0,25 s : première moitié de la période, en haut */
            memset(y, 0, sizeof y); sir_block(&d.sir, &e, 96000, y, BLOCK);
            for (i = 0; i < BLOCK; i++) { if (n >= 10 && prev <= 0 && y[0][i] > 0) cross++; prev = y[0][i]; }
        }
        printf("modulation carrée +12 demi-tons : %d passages en %.3f s (1 600 Hz : %.0f)\n", cross, 84 * 256 / 96000.0, 84 * 256 / 96000.0 * 1600);
        TRUE("  hauteur haute : 1 600 Hz (±2 %)", fabs(cross - 84 * 256 / 96000.0 * 1600) <= 8);
        /* niveau borné : -3 dBFS au plus, dent de scie sans repliement (énergie au-dessus de 20 kHz négligeable) */
        e.sir_level = 20; eq_sanitize(&e, 96000);
        TRUE("niveau de la sirène borné à -3 dBFS", e.sir_level == SIR_LEVEL_MAX);
    }
    {   /* fichier de déclenchement */
        const char *path = "/tmp/test_dsp_siren";
        sirwatch_t w = { 0 }; struct timespec now; long long t; FILE *f;
        clock_gettime(CLOCK_MONOTONIC, &now); t = (long long)now.tv_sec * 1000000000LL + now.tv_nsec;
        remove(path);
        TRUE("déclenchement : fichier absent -> muette", sir_poll(&w, path) == 0);
        f = fopen(path, "w"); fputs("1 0\n", f); fclose(f);
        TRUE("déclenchement maintenu (1 0)", sir_poll(&w, path) == 1);
        usleep(20000); f = fopen(path, "w"); fprintf(f, "1 %lld\n", t + 5000000000LL); fclose(f);
        TRUE("déclenchement avec échéance à venir", sir_poll(&w, path) == 1);
        usleep(20000); f = fopen(path, "w"); fprintf(f, "1 %lld\n", t - 1000); fclose(f);
        TRUE("échéance passée (client disparu) -> relâchée", sir_poll(&w, path) == 0);
        usleep(20000); f = fopen(path, "w"); fputs("0\n", f); fclose(f);
        TRUE("relâchée (0)", sir_poll(&w, path) == 0);
        usleep(20000); f = fopen(path, "w"); fputs("n'importe quoi\n", f); fclose(f);
        TRUE("contenu invalide -> muette", sir_poll(&w, path) == 0);
        remove(path);
    }
}

/* ------------------------------------------------------------------ Sons 8 bits (plugin « Sirène dub ») */

typedef struct { double peak, mean, jump, ms, hz[2]; int finite, same; } chp_res_t;

/* Joue le son réglé dans e, sur un silence : crête, moyenne, plus grand saut entre deux trames, durée (dernière trame non
 * nulle) et hauteur (passages par zéro montants) dans deux fenêtres d0-d1 et d2-d3, en ms. */
static chp_res_t chp_play(eq_t e, double fs, const double *win)
{
    static double y[2][BLOCK];
    chp_res_t r = { 0 }; sir_t s; double prev = 0, first[2] = { -1, -1 }, last[2] = { 0, 0 }; long n = 0, end = 0, cnt[2] = { 0, 0 }; int i, w;
    e.sir_on = 1; eq_sanitize(&e, fs); sir_init(&s); chp_start(&s, &e, fs);
    r.finite = r.same = 1;
    while (s.act && n < (long)(4 * fs)) {
        memset(y, 0, sizeof y);
        sir_block(&s, &e, fs, y, BLOCK);
        for (i = 0; i < BLOCK; i++, n++) {
            double v = y[0][i], t = n * 1000.0 / fs;
            if (!isfinite(v)) r.finite = 0;
            if (v != y[1][i]) r.same = 0;
            r.peak = fmax(r.peak, fabs(v)); r.mean += v; r.jump = fmax(r.jump, fabs(v - prev));
            if (fabs(v) > 1e-5) end = n;
            for (w = 0; win && w < 2; w++)
                if (t >= win[2 * w] && t < win[2 * w + 1] && prev <= 0 && v > 0) {
                    if (first[w] < 0) first[w] = n; else cnt[w]++;
                    last[w] = n;
                }
            prev = v;
        }
    }
    for (w = 0; w < 2; w++) if (cnt[w]) r.hz[w] = cnt[w] * fs / (last[w] - first[w]);
    r.mean /= fmax(1, end); r.ms = end * 1000.0 / fs;
    if (s.act) r.finite = 0;
    return r;
}

static void chp_tests(void)
{
    static const char *const WN[CHP_NWAVE] = { "impulsion 12,5 %", "impulsion 25 %", "carré", "triangle", "bruit", "bruit métallique" };
    static const double RATES[] = { 44100, 48000, 96000, 192000 };
    const double fs = 96000, lvl = pow(10, -18 / 20.0);
    eq_t e, l; chp_res_t r; char name[96]; int i, k, q, ok, fin;

    printf("\n--- sons 8 bits ---\n");
    {
        FILE *f = fopen("/tmp/test_dsp_chp.conf", "w");
        fputs("SIR_ON=1\nCHP_WAVE=4\nCHP_PITCH=900\nCHP_SLIDE=-30\nCHP_SEQ=3\nCHP_RATE=8.5\nCHP_LEN=1200\nCHP_HOLD=5\nCHP_LEVEL=-12\nCHP_SEL=4\n", f);
        fclose(f); ok = eq_load("/tmp/test_dsp_chp.conf", &l) == 0; remove("/tmp/test_dsp_chp.conf"); eq_sanitize(&l, fs);
        TRUE("lecture des réglages", ok && l.chp_wave == CHP_NOISE && l.chp_pitch == 900 && l.chp_slide == -30 && l.chp_seq == 3
             && l.chp_rate == 8.5 && l.chp_len == 1200 && l.chp_hold == 5 && l.chp_level == -12 && l.chp_sel == 4);
        l.chp_wave = 9; l.chp_pitch = 1e9; l.chp_slide = -99; l.chp_seq = -1; l.chp_rate = 0; l.chp_len = 1e9; l.chp_hold = 200; l.chp_level = 20; l.chp_sel = 12;
        eq_sanitize(&l, fs);
        TRUE("réglages bornés", l.chp_wave == CHP_P50 && l.chp_pitch == 5000 && l.chp_slide == -48 && l.chp_seq == 0 && l.chp_rate == 1
             && l.chp_len == 3000 && l.chp_hold == 100 && l.chp_level == SIR_LEVEL_MAX && l.chp_sel == 0);
    }
    {   /* deux notes : 880 puis 1 318,5 Hz (une quinte) */
        const double win[4] = { 5, 65, 80, 400 };
        r = chp_play(EQ_DEFAULT, fs, win);
        printf("deux notes : %.1f puis %.1f Hz, %.0f ms, crête %.4f\n", r.hz[0], r.hz[1], r.ms, r.peak);
        TRUE("  première note : 880 Hz (±0,5 %)", fabs(r.hz[0] / 880 - 1) < 0.005);
        TRUE("  seconde note : 1 318,5 Hz (±0,5 %)", fabs(r.hz[1] / 1318.51 - 1) < 0.005);
        TRUE("  durée : 450 ms (±10)", fabs(r.ms - 450) < 10);
        TRUE("  même son sur les deux voies", r.same && r.finite);
    }
    for (i = 0; i < CHP_NWAVE; i++) {                /* crête au niveau réglé, pas de composante continue */
        e = EQ_DEFAULT; e.chp_wave = i; e.chp_seq = 0; e.chp_pitch = 440; e.chp_len = 1000; e.chp_hold = 100;
        r = chp_play(e, fs, NULL);
        snprintf(name, sizeof name, "%s : crête à -18 dBFS", WN[i]);
        CHECK(name, 20 * log10(r.peak), -18, 0.1);
        snprintf(name, sizeof name, "%s : pas de composante continue", WN[i]);
        TRUE(name, fabs(r.mean) < 0.05 * lvl);
    }
    for (k = ok = 1; k <= 100; k++) {                /* début de la descente : un arrondi ne doit pas ajouter un pas de volume */
        e = EQ_DEFAULT; e.chp_seq = 0; e.chp_len = 150; e.chp_hold = k;
        if (chp_play(e, 48000, NULL).peak > lvl * 1.0001) ok = 0;
    }
    TRUE("tenue de 1 à 100 % : jamais au-dessus du niveau", ok);
    {   /* glissé d'une octave vers le grave */
        const double win[4] = { 5, 30, 960, 995 };
        e = EQ_DEFAULT; e.chp_seq = 0; e.chp_pitch = 1000; e.chp_slide = -12; e.chp_len = 1000; e.chp_hold = 100;
        r = chp_play(e, fs, win);
        printf("glissé -12 demi-tons : %.0f Hz au début, %.0f Hz à la fin\n", r.hz[0], r.hz[1]);
        TRUE("  de 1 000 à 500 Hz (±3 %)", fabs(r.hz[0] / 1000 - 1) < 0.03 && fabs(r.hz[1] / 500 - 1) < 0.03);
    }
    for (ok = fin = 1, k = 0; k < 4; k++)            /* tous les motifs et toutes les ondes, réglages extrêmes */
        for (i = 0; i < CHP_NWAVE; i++)
            for (q = 0; q < CHP_NSEQ; q++) {
                e = EQ_DEFAULT; e.chp_wave = i; e.chp_seq = q; e.chp_rate = 40; e.chp_len = 60; e.chp_hold = 50 * (q % 3);
                e.chp_pitch = q & 1 ? 5000 : 30; e.chp_slide = q & 2 ? 48 : -48; e.chp_level = -3;
                r = chp_play(e, RATES[k], NULL);
                if (!r.finite) fin = 0;
                if (r.peak > pow(10, -3 / 20.0) * 1.001 || r.peak < 0.3) ok = 0;
            }
    TRUE("réglages extrêmes, 44,1 à 192 kHz : fini, terminé", fin);
    TRUE("réglages extrêmes : jamais au-dessus du niveau", ok);
    {   /* dans la chaîne : son au bit près avant et après, plugin désactivé, second son pendant le premier */
        static int32_t in[2 * 256], out[2 * 256]; dsp_t d; meters_t m; double prev = 0, jump = 0; int ex = 1, snd = 0, n;
        for (i = 0; i < 2 * 256; i++) in[i] = (int32_t)((i * 7919) % 65536 - 32768) * 256;
        e = EQ_DEFAULT; e.sir_on = 1; e.chp_len = 100; eq_sanitize(&e, fs); dsp_init(&d, fs, &e); memset(&m, 0, sizeof m);
        process(&d, &m, in, 256, out);
        TRUE("en service, sans demande : au bit près", !memcmp(in, out, sizeof in));
        chp_start(&d.sir, &d.tgt, fs);
        for (n = 0; n < 50; n++) {
            process(&d, &m, in, 256, out);
            if (n < 30 && memcmp(in, out, sizeof in)) snd = 1;
            if (n >= 45 && memcmp(in, out, sizeof in)) ex = 0;
        }
        TRUE("son joué, puis de nouveau au bit près", snd && ex && !d.sir.act);
        d.tgt.sir_on = 0; chp_start(&d.sir, &d.tgt, fs); process(&d, &m, in, 256, out);
        TRUE("plugin désactivé : demande sans effet", !memcmp(in, out, sizeof in) && !d.sir.act);
        d.tgt.sir_on = 1; d.tgt.chp_len = 3000; chp_start(&d.sir, &d.tgt, fs); process(&d, &m, in, 256, out);
        d.tgt.sir_on = 0;
        for (n = 0; n < 8; n++) process(&d, &m, in, 256, out);
        TRUE("plugin désactivé pendant un son : arrêté en 20 ms", !d.sir.act);
        d.tgt.sir_on = 1; d.tgt.chp_wave = CHP_TRI; d.tgt.chp_pitch = 110; d.tgt.chp_seq = 0; memset(in, 0, sizeof in);
        for (n = 0; n < 60; n++) {
            if (n % 7 == 0) chp_start(&d.sir, &d.tgt, fs);
            process(&d, &m, in, 256, out);
            for (i = 0; i < 256; i++) { double v = out[2 * i] / 2147483648.0; jump = fmax(jump, fabs(v - prev)); prev = v; }
        }
        printf("triangle 110 Hz relancé toutes les 19 ms : plus grand saut %.4f (crête %.4f)\n", jump, lvl);
        TRUE("son relancé : sans claquement", jump < 0.12 * lvl);
        d.sir.gate = 1; process(&d, &m, in, 256, out);
        TRUE("sirène et son 8 bits ensemble", d.sir.osc && d.sir.chp.act && d.sir.act);
    }
    {   /* maintenu : rejoué sans silence ni claquement, réglages suivis, arrêt court, puis de nouveau au bit près */
        static double y[2][BLOCK]; sir_t s; double prev = 0, jump = 0, peak = 0, rms = 1, sum; long n, blocks = (long)(2.0 * fs / BLOCK); int up = 0;
        e = EQ_DEFAULT; e.sir_on = 1; e.chp_wave = CHP_TRI; e.chp_seq = 0; e.chp_pitch = 110; e.chp_len = 70; e.chp_hold = 100;
        eq_sanitize(&e, fs); sir_init(&s); chp_start(&s, &e, fs); s.chp.loop = 1;
        for (n = 0; n < blocks; n++) {               /* 28 fois 70 ms */
            memset(y, 0, sizeof y); sir_block(&s, &e, fs, y, BLOCK);
            for (i = 0; i < BLOCK; i++) { jump = fmax(jump, fabs(y[0][i] - prev)); up += prev <= 0 && y[0][i] > 0; prev = y[0][i]; peak = fmax(peak, fabs(prev)); }
        }
        printf("triangle 110 Hz maintenu 2 s : %d périodes, plus grand saut %.4f, crête %.4f\n", up, jump, peak);
        TRUE("maintenu : hauteur continue d'un tour à l'autre", s.act && abs(up - 220) <= 2);
        TRUE("maintenu : sans claquement, au niveau", jump < 0.12 * lvl && fabs(peak / lvl - 1) < 0.01);
        for (n = 0; n < 400; n++) {                  /* durée, tenue et hauteur changées pendant la boucle : ni silence, ni dépassement */
            e.chp_pitch = 110 + n; e.chp_len = 20 + (n * 37) % 300; eq_sanitize(&e, fs);
            memset(y, 0, sizeof y); sir_block(&s, &e, fs, y, BLOCK);
            for (i = 0, sum = 0; i < BLOCK; i++) { jump = fmax(jump, fabs(y[0][i] - prev)); prev = y[0][i]; peak = fmax(peak, fabs(prev)); sum += prev * prev; }
            if (BLOCK >= 256) rms = fmin(rms, sqrt(sum / BLOCK));
        }
        TRUE("maintenu : réglages suivis sans coupure ni claquement", s.act && jump < 0.2 * lvl && peak < 1.01 * lvl && rms > 0.2 * lvl && s.chp.pitch == e.chp_pitch);
        e.chp_wave = CHP_P25;
        for (n = 0; n < (long)(0.05 * fs / BLOCK); n++) { memset(y, 0, sizeof y); sir_block(&s, &e, fs, y, BLOCK); }
        TRUE("maintenu : nouvelle onde prise en moins de 50 ms", s.chp.wave == CHP_P25 && s.act);
        for (k = 0, q = 0, ok = 1; k < CHP_NSEQ; k++)    /* tous les motifs de 3 s et de 20 ms tournent sans fin */
            for (i = 0; i < 2; i++) {
                e.chp_seq = k; e.chp_len = i ? 20 : 3000; eq_sanitize(&e, fs); chp_start(&s, &e, fs); s.chp.loop = 1;
                for (n = 0; n < (long)(4 * fs / BLOCK); n++) { memset(y, 0, sizeof y); sir_block(&s, &e, fs, y, BLOCK); for (q = 0; q < BLOCK; q++) if (!isfinite(y[0][q])) ok = 0; }
                if (!s.act || s.chp.pos >= s.chp.len) ok = 0;
            }
        TRUE("maintenu : chaque motif, 4 s, toujours là", ok);
        chp_stop(&s.chp);
        for (n = 0; s.act && n < 1000; n++) { memset(y, 0, sizeof y); sir_block(&s, &e, fs, y, BLOCK); }
        printf("arrêt : fini en %.1f ms\n", n * BLOCK * 1000.0 / fs);
        TRUE("arrêt d'un son maintenu : fini en 20 ms", !s.act && n * BLOCK <= 0.020 * fs);
        chp_start(&s, &e, fs); s.chp.loop = 1; e.sir_on = 0;
        for (n = 0; s.act && n < 1000; n++) { memset(y, 0, sizeof y); sir_block(&s, &e, fs, y, BLOCK); }
        TRUE("plugin désactivé pendant un son maintenu : arrêté", !s.act && !s.chp.loop);
        e.sir_on = 1; chp_start(&s, &e, fs); s.chp.loop = 1; chp_start(&s, &e, fs);
        TRUE("son joué une fois : le son maintenu ne reprend pas", !s.chp.loop);
    }
    {   /* relevé : toutes les valeurs les plus longues tiennent dans le fichier */
        static char buf[8192]; dsp_t d; meters_t m; stats_t st = { 0 }; static tb3_t t3; static tr8_t t8; static smp_t sm; static smp_bankf_t sb; FILE *f; size_t len = 0;
        e = EQ_DEFAULT; e.gain = e.in_gain = -24; e.eq_on = e.geq_on = e.flt_on = e.fx_on = e.dly_on = e.sir_on = 1;
        for (i = 0; i < NB; i++) { e.b[i].gain = -12; e.b[i].freq = 20000; }
        for (i = 0; i < NG; i++) e.geq[i] = -12;
        e.flt_freq = e.flt2_freq = e.echo_tone = e.dly_tone = e.sir_tone = 20000; e.flt_gain = e.flt2_gain = -24; e.flt_res = e.flt2_res = 100;
        e.echo_time = e.dly_time = 2000; e.echo_level = e.rev_level = e.rev_size = e.rev_damp = e.dly_mix = e.dly_drive = e.dly_mod = 100; e.rev_pre = 250;
        e.dly_fb = 110; e.dly_low = 1000; e.sir_pitch = e.chp_pitch = 5000; e.sir_rate = e.chp_rate = 40; e.sir_depth = 24; e.sir_sweep = -36;
        e.sir_attack = 2000; e.sir_release = 8000; e.sir_level = e.chp_level = -60; e.chp_slide = -48; e.chp_len = 3000; e.chp_hold = 100;
        eq_sanitize(&e, fs); dsp_init(&d, fs, &e); memset(&m, 0, sizeof m); d.bands_on = 1;
        st.eq_src = "default"; st.bus = BUS_PATH; st.xruns = st.lr_switches = st.blown = 0xFFFFFFFFul; st.frames = 0xFFFFFFFFu;
        t3.act = 1; t3.at_pos = 1e10; t3.pat = 0xFFFFFFFFu; t3.at = t3.first = INT64_MIN; st.tb3 = &t3;
        t8.act = 1; t8.pos = 1e10; t8.pat = t8.pat0 = 0xFFFFFFFFu; t8.now = INT64_MIN; st.tr8 = &t8;
        sm.act = SMP_VOICES; sm.pos = 1e10; sm.pat = sm.pat0 = sb.id = 0xFFFFFFFFu; sm.now = INT64_MIN; sm.bank[0].f = &sb; st.smp = &sm;
        write_levels("/tmp/test_dsp_level", &m, &d, &st, 192000, 1024, 4096, SND_PCM_FORMAT_S32_LE);
        if ((f = fopen("/tmp/test_dsp_level", "r"))) { len = fread(buf, 1, sizeof buf - 1, f); fclose(f); }
        remove("/tmp/test_dsp_level");
        printf("relevé le plus long : %zu octets\n", len);
        TRUE("relevé complet, réglages les plus longs", len > 0 && strstr(buf, "\"chp_sel\":1") && strstr(buf, "\"out\":") && buf[len - 2] == '}');
    }
    {   /* fichier de déclenchement */
        const char *path = "/tmp/test_dsp_chip"; sirwatch_t w = { 0 }; struct timespec now; long long t; FILE *f;
        clock_gettime(CLOCK_MONOTONIC, &now); t = (long long)now.tv_sec * 1000000000LL + now.tv_nsec;
        remove(path);
        TRUE("demande : fichier absent -> rien", !chp_poll(&w, path));
        f = fopen(path, "w"); fprintf(f, "%lld\n", t); fclose(f);
        TRUE("demande à l'instant -> son", chp_poll(&w, path) == 1);
        TRUE("même demande relue -> un seul son", !chp_poll(&w, path));
        usleep(20000); f = fopen(path, "w"); fprintf(f, "%lld\n", t + 1000); fclose(f);
        TRUE("nouvelle demande -> son", chp_poll(&w, path) == 1);
        usleep(20000); f = fopen(path, "w"); fprintf(f, "%lld\n", t > 5000000000LL ? t - 5000000000LL : 1); fclose(f);
        TRUE("demande vieille de 5 s -> rien", !chp_poll(&w, path));
        usleep(20000); f = fopen(path, "w"); fputs("abc\n", f); fclose(f);
        TRUE("contenu invalide -> rien", !chp_poll(&w, path));
#define ASK(...) do { usleep(20000); f = fopen(path, "w"); fprintf(f, __VA_ARGS__); fclose(f); clock_gettime(CLOCK_MONOTONIC, &now); t = (long long)now.tv_sec * 1000000000LL + now.tv_nsec; } while (0)
        ASK("%lld %lld\n", t, t + 600000000000LL);
        TRUE("demande maintenue -> une fois, puis rien", chp_poll(&w, path) == CHP_HELD && !chp_poll(&w, path));
        ASK("0\n");
        TRUE("arrêt demandé -> arrêt, une fois", chp_poll(&w, path) == CHP_STOP && !chp_poll(&w, path));
        ASK("%lld %lld\n", t, t + 150000000LL);
        k = chp_poll(&w, path); usleep(200000);
        TRUE("échéance passée -> arrêt, une fois", k == CHP_HELD && chp_poll(&w, path) == CHP_STOP && !chp_poll(&w, path));
        ASK("%lld %lld\n", t, t + 600000000000LL);
        k = chp_poll(&w, path); remove(path);
        TRUE("fichier disparu -> arrêt", k == CHP_HELD && chp_poll(&w, path) == CHP_STOP && !chp_poll(&w, path));
        ASK("%lld %lld\n", t, t + 600000000000LL);
        k = chp_poll(&w, path); ASK("abc\n");
        TRUE("maintenu, puis contenu invalide -> arrêt", k == CHP_HELD && chp_poll(&w, path) == CHP_STOP);
        ASK("%lld %lld\n", t > 5000000000LL ? t - 5000000000LL : 1, t + 600000000000LL);
        memset(&w, 0, sizeof w);
        TRUE("moteur redémarré pendant un son maintenu -> reprend", chp_poll(&w, path) == CHP_HELD);
        ASK("%lld %lld\n", t > 5000000000LL ? t - 5000000000LL : 1, t - 1);
        memset(&w, 0, sizeof w);
        TRUE("moteur redémarré après l'échéance -> rien", !chp_poll(&w, path));
#undef ASK
        remove(path);
    }
}

/* Égaliseurs : écart entre le filtre calculé et sa courbe analogique, sur tous les réglages permis ; sens inverses exacts. */
static void eq_tests(void)
{
    static const double RATES[] = { 44100, 48000, 88200, 96000, 192000 }, DB[] = { -40, -12, -6, -1.5, -0.01, 0.01, 1.5, 6, 12 };
    static const char *const NAME[] = { "plateau grave", "cloche", "plateau aigu" };
    const double maxi[2] = { 0.5, 0.03 };          /* en 44,1 et 48 kHz ; au-delà */
    unsigned i, k, t, n = 0; char name[96]; coef_t c, o;

    printf("\n--- égaliseurs : courbe ---\n");
    for (i = 0; i < sizeof RATES / sizeof RATES[0]; i++)
        for (t = LOWSHELF; t <= HIGHSHELF; t++) {
            const double fs = RATES[i], f0 = t == HIGHSHELF ? 1000 : 20, f1 = fmin(t == LOWSHELF ? 2000 : 20000, 0.45 * fs);
            double worst = 0, wf = 0, wq = 0, wdb = 0, kill = 0, inv = 0, old = 0, f, q, x;
            int stable = 1;
            for (f = f0; ; f = fmin(f * 1.11, f1)) {
                for (q = 0.3; q <= (t == PEAK ? 5.0 : 2.0); q *= 1.25)
                    for (k = 0; k < sizeof DB / sizeof DB[0]; k++) {
                        const double A = pow(10, DB[k] / 40);
                        c = design_eq(t, fs, f, DB[k], q);
                        o = design(t, fs, f, DB[k], q);
                        n++;
                        stable &= isfinite(c.b0) && c.a2 < 1 && fabs(c.a1) < 1 + c.a2;
                        for (x = 20; x <= fmin(20000, 0.49 * fs); x *= 1.17) {
                            double want = 10 * log10(eq_h2(t, A, q, x / f)), err = fabs(cb_db(&c, x, fs) - want);
                            if (DB[k] == -40)
                                kill = fmax(kill, want < -36 ? 0 : err);
                            else {
                                if (err > worst) { worst = err; wf = f; wq = q; wdb = DB[k]; }
                                old = fmax(old, fabs(cb_db(&o, x, fs) - want));
                            }
                        }
                        if (DB[k] > 1) {             /* +N dB puis -N dB : rien */
                            o = design_eq(t, fs, f, -DB[k], q);
                            for (x = 25; x < 20000 && x < 0.49 * fs; x *= 3)
                                inv = fmax(inv, fabs(cb_db(&c, x, fs) + cb_db(&o, x, fs)));
                        }
                    }
                if (f >= f1)
                    break;
            }
            printf("%-14s %6.0f Hz : %.3f dB au plus (%.0f Hz, Q %.2f, %+g dB) ; transformation bilinéaire : %.2f dB ; "
                   "coupure : %.2f dB\n", NAME[t], fs, worst, wf, wq, wdb, old, kill);
            snprintf(name, sizeof name, "%s à %.0f Hz : au plus près de sa courbe", NAME[t], fs);
            TRUE(name, worst < maxi[fs > 50000]);
            snprintf(name, sizeof name, "%s à %.0f Hz : stable, inverse exact", NAME[t], fs);
            TRUE(name, stable && inv < 1e-3);
        }
    printf("%u filtres calculés\n", n);
    {   /* même son réglé en vrai, par tout le moteur */
        eq_t e = GEQ0;
        e.geq[9] = 12;
        CHECK("10 bandes, 16 kHz +12 dB : à 16 kHz", run(e, 16000, 24, 2, NULL), 12, 0.03);
        CHECK("  à 20 kHz (courbe analogique)", run(e, 20000, 24, 2, NULL), 10 * log10(eq_h2(PEAK, pow(10, 0.3), GEQ_Q, 1.25)), 0.03);
    }
}

/* Amplitude du sinus de fréquence f dans x, dBFS (fenêtre de Hann). */
static double tone_db(const double *x, int n, double f, double fs)
{
    double re = 0, im = 0; int i;
    for (i = 0; i < n; i++) {
        double w = 1 - cos(2 * M_PI * i / n), p = 2 * M_PI * fmod(f * i / fs, 1.0);
        re += w * x[i] * cos(p); im += w * x[i] * sin(p);
    }
    return 20 * log10(2 * hypot(re, im) / n + 1e-12);
}

/* Sorties en 16 bits : un son faible n'y laisse ni distorsion ni composante continue. */
static void dither_tests(void)
{
    enum { N = 96000 };
    static int32_t in[2 * N]; static uint8_t o[4 * N]; static double x[N], z[N];
    const double amp = pow(10, -80 / 20.0);
    double worst = -200, tr = -200, dc = 0, lo = 0, hi = 0, prev = 0, noise = 0; int i, k, ok = 1;
    bus_dither_t dt = { 0 };

    printf("\n--- sorties en 16 bits : tramage ---\n");
    for (i = 0; i < N; i++)
        in[2 * i] = in[2 * i + 1] = (int32_t)((uint32_t)(int32_t)lrint(amp * sin(2 * M_PI * fmod(1000.0 * i / N, 1.0)) * 8388607) << 8);
    for (i = 0; i < N; i += 239)                     /* par paquets, comme VBAN */
        bus_to_pcm(in + 2 * i, i + 239 > N ? N - i : 239, 2, 16, o + 4 * i, &dt);
    for (i = 0; i < N; i++) {
        x[i] = (int16_t)(o[4 * i] | o[4 * i + 1] << 8) / 32768.0;
        z[i] = (in[2 * i] >> 16) / 32768.0;          /* troncature, comme avant */
        dc += x[i] / N;
    }
    for (k = 2; k <= 9; k++) {
        worst = fmax(worst, tone_db(x, N, 1000 * k, N));
        tr = fmax(tr, tone_db(z, N, 1000 * k, N));
    }
    for (i = 0; i < N; i++) {                        /* bruit : total, et part des graves et médiums (passe-bas grossier) */
        double e = x[i] - in[2 * i] / 2147483648.0;
        noise += e * e / N;
        prev += (e - prev) * 0.05;
        lo += prev * prev / N;
        hi += e * e / N;
    }
    printf("1 kHz à -80 dBFS : harmoniques à %.1f dBFS au plus (tronqué : %.1f) ; continu %.2e ; bruit %.1f dBFS\n", worst, tr, dc,
           10 * log10(noise));
    CHECK("tramage : niveau du son gardé", tone_db(x, N, 1000, N), -80, 0.1);
    TRUE("tramage : pas d'harmoniques", worst < -122 && tr > -112);
    TRUE("tramage : pas de composante continue", fabs(dc) < 1e-6);
    CHECK("tramage : bruit total (un quart de pas²)", 10 * log10(noise), -96.33, 0.1);
    TRUE("tramage : bruit repoussé vers les ultrasons", 10 * log10(lo / hi) < -20);
    for (i = 0; i < 2 * 239; i++) in[i] = i & 1 ? (int32_t)0x80000000 : 0x7FFFFF00;
    for (ok = 1, k = 0; k < 200; k++) {
        bus_to_pcm(in, 239, 2, 16, o, &dt);
        for (i = 0; i < 2 * 239; i++) {
            int v = (int16_t)(o[2 * i] | o[2 * i + 1] << 8);
            ok &= i & 1 ? v <= -32766 : v >= 32766;
        }
    }
    TRUE("tramage à pleine échelle : borné, jamais de tour complet", ok);
    memset(in, 0, 2 * 239 * sizeof in[0]);
    bus_to_pcm(in, 239, 2, 16, o, &dt);
    for (ok = 1, i = 0; i < 4 * 239; i++) ok &= o[i] == 0;
    TRUE("silence numérique : reste nul", ok);
}

/* Limiteur : son in[] (deux voies, 1 = pleine échelle) poussé de gain dB, limiteur allumé (on) ou basculé en route. */
enum { LIM_N = 96000 };
static double lim_x[2][LIM_N], lim_y[2][LIM_N];
static int lim_step = 239;                            /* trames par appel, 256 au plus */
static double lim_run(double fs, double gain, int on, const long *flip, int nflip)
{
    static dsp_t d; meters_t m; int32_t in[2 * 256], out[2 * 256]; eq_t e = EQ_DEFAULT; long i; int j, k = 0;
    double red = 0;
    e.bypass = 1; e.gain = gain; e.lim_on = on;
    eq_sanitize(&e, fs); dsp_init(&d, fs, &e); memset(&m, 0, sizeof m);
    for (i = 0; i + lim_step <= LIM_N; i += lim_step) {
        if (k < nflip && i >= flip[k]) { d.tgt.lim_on ^= 1; k++; }
        for (j = 0; j < lim_step; j++) {
            in[2 * j] = (int32_t)((uint32_t)(int32_t)lrint(clampd(lim_x[0][i + j], -1, 0.9999999) * 8388608) << 8);
            in[2 * j + 1] = (int32_t)((uint32_t)(int32_t)lrint(clampd(lim_x[1][i + j], -1, 0.9999999) * 8388608) << 8);
        }
        process(&d, &m, in, lim_step, out);
        for (j = 0; j < lim_step; j++) {
            lim_y[0][i + j] = out[2 * j] / 2147483648.0;
            lim_y[1][i + j] = out[2 * j + 1] / 2147483648.0;
        }
    }
    red = -20 * log10(1 - m.lim);
    return red;
}

/* Crête vraie d'une voie, mesurée à part du moteur : 16 points entre deux échantillons, sinus cardinal de 64 trames sous une
 * fenêtre de Hann. n trames à partir de x + 32 (32 trames lisibles de chaque côté). */
static double true_peak(const double *x, long n)
{
    static double h[16][64]; double top = 0; long i; int k, p;
    if (h[0][31] == 0)
        for (p = 0; p < 16; p++)
            for (k = 0; k < 64; k++) {
                const double t = k - 31 - p / 16.0;
                h[p][k] = (t == 0 ? 1 : sin(M_PI * t) / (M_PI * t)) * (0.5 + 0.5 * cos(M_PI * t / 32.5));
            }
    for (i = 32; i < n - 33; i++)
        for (p = 0; p < 16; p++) {
            double v = 0;
            for (k = 0; k < 64; k++) v += h[p][k] * x[i - 31 + k];
            top = fmax(top, fabs(v));
        }
    return top;
}

static double lim_rms(const double *x, long n)
{
    double s = 0; long i;
    for (i = 0; i < n; i++) s += x[i] * x[i];
    return sqrt(s / n);
}

/* Sons où la crête vraie dépasse les échantillons, poussés de 6 dB ; facteur de crête avant et après. */
static void lim_true_peak_tests(void)
{
    static const double RATES[] = { 44100, 48000, 96000, 192000 };
    static const char *const NAME[] = { "sinus à fs/4, entre les échantillons", "19 et 20 kHz", "carré de 997 Hz sous 20 kHz", "60 sons purs au hasard" };
    char name[120]; unsigned k; int t, j, f; long i; uint32_t s = 7;
    for (k = 0; k < sizeof RATES / sizeof RATES[0]; k++)
        for (t = 0; t < 4; t++) {
            const double fs = RATES[k]; const long at = 20000, len = 5000;
            double fr[60], ph[60], am[60], top = 0, in, out, held, cin, cout, sp = 0, before = 0; int n = 0;
            if (t == 0) { fr[0] = fmin(fs / 4, 20000); ph[0] = M_PI / 4; am[0] = 1; n = 1; }
            if (t == 1) { fr[0] = 19000; fr[1] = 20000; ph[0] = ph[1] = 0; am[0] = am[1] = 1; n = 2; }
            if (t == 2) for (j = 1; 997 * j < 20000; j += 2) { fr[n] = 997 * j; ph[n] = 0; am[n++] = 1.0 / j; }
            if (t == 3) for (; n < 60; n++) {
                s ^= s << 13; s ^= s >> 17; s ^= s << 5;
                fr[n] = 40 * pow(500, (s & 0xffff) / 65536.0); ph[n] = (s >> 16) / 65536.0 * 2 * M_PI; am[n] = 1;
            }
            memset(lim_x, 0, sizeof lim_x);
            for (i = 0; i < at + len; i++) {
                double v = 0;
                for (f = 0; f < n; f++) v += am[f] * sin(2 * M_PI * fmod(fr[f] * i / fs, 1.0) + ph[f]);
                lim_x[0][i] = v; top = fmax(top, fabs(v));
            }
            for (i = 0; i < at + len; i++) lim_x[1][i] = -0.5 * (lim_x[0][i] *= 0.7 / top);
            in = true_peak(lim_x[0] + at, len); cin = in / lim_rms(lim_x[0] + at, len);
            lim_run(fs, 6, 1, NULL, 0);
            out = true_peak(lim_y[0] + at, len); cout = out / lim_rms(lim_y[0] + at, len);
            for (i = at; i < at + len; i++) sp = fmax(sp, fabs(lim_y[0][i]));
            held = 20 * log10(out);
            before = 20 * log10(out / sp);
            printf("%6.0f Hz, %s : entrée %+.2f dBTP, sortie %+.2f dBTP (échantillons %.2f dB plus bas), facteur de crête %.1f -> %.1f dB\n",
                   fs, NAME[t], 20 * log10(in) + 6, held, before, 20 * log10(cin), 20 * log10(cout));
            snprintf(name, sizeof name, "%.0f Hz, %s : crête vraie à -1 dBTP", fs, NAME[t]);
            TRUE(name, held < -0.85 && (t == 3 || held > -1.2) && cout < cin * 1.02);   /* au hasard : le gain peut encore remonter */
        }
    {   /* même son, quel que soit le découpage en blocs */
        static double ref[LIM_N]; static const int STEP[] = { 1, 7, 64, 256 }; int ok = 1;
        for (i = 0; i < LIM_N; i++) {
            s ^= s << 13; s ^= s >> 17; s ^= s << 5;
            lim_x[0][i] = i < 12000 && (i / 1500) % 2 == 0 ? s / 4294967296.0 * 2 - 1 : 0; lim_x[1][i] = 0.3 * lim_x[0][i];
        }
        lim_run(48000, 6, 1, NULL, 0);
        memcpy(ref, lim_y[0], sizeof ref);
        for (k = 0; k < sizeof STEP / sizeof STEP[0]; k++) {
            lim_step = STEP[k]; lim_run(48000, 6, 1, NULL, 0);
            for (i = 0; i < 20000; i++) ok &= fabs(ref[i] - lim_y[0][i]) < 3e-7;
        }
        lim_step = 239;
        TRUE("même son par blocs de 1, 7, 64, 239 ou 256 trames", ok);
    }
    {   /* intermodulation : 60 Hz et 7 kHz (4:1), 9 dB trop fort */
        double lv, im = -200, cut = -200; const double IM[] = { 6880, 6940, 7060, 7120 };
        for (i = 0; i < LIM_N; i++)
            lim_x[0][i] = lim_x[1][i] = 0.56 * sin(2 * M_PI * fmod(60.0 * i / 96000, 1.0)) + 0.14 * sin(2 * M_PI * fmod(7000.0 * i / 96000, 1.0));
        lim_run(96000, 12, 1, NULL, 0);
        lv = tone_db(lim_y[0] + 47000, 48000, 7000, 96000);
        for (j = 0; j < 4; j++) im = fmax(im, tone_db(lim_y[0] + 47000, 48000, IM[j], 96000) - lv);
        lim_run(96000, 12, 0, NULL, 0);
        lv = tone_db(lim_y[0] + 47000, 48000, 7000, 96000);
        for (j = 0; j < 4; j++) cut = fmax(cut, tone_db(lim_y[0] + 47000, 48000, IM[j], 96000) - lv);
        printf("60 Hz + 7 kHz : intermodulation %.0f dB (coupé net : %.0f dB)\n", im, cut);
        TRUE("60 Hz + 7 kHz, 9 dB trop fort : pas d'intermodulation", im < -90 && cut > -30);
    }
}

/* Crêtes cherchées seulement là où elles comptent : à chaque trame, la plus haute de la fenêtre du minimum (dès qu'elle dépasse
 * le plafond) est exactement celle du calcul complet. Le son sorti ne suffit pas à le voir : après une crête, le gain qui
 * remonte cache les plus petites. */
static double lim_between(long n, long per)          /* pics espacés de per trames ; au milieu, bouffée entre les échantillons */
{
    const long a = n % per;
    return a == 0 ? 3.0 : labs(a - per / 2) < 8 ? 1.5 * sin(M_PI / 2 * (double)(n % 4) + M_PI / 4) : 0.0;
}
static void lim_partial_tests(void)
{
    enum { PN = 400000 };
    static const double RATES[] = { 44100, 48000, 96000, 192000 };
    static lim_t part, full;
    static float pk[2][PN + 2 * BLOCK + 4];
    static double x[2][BLOCK];
    char name[120]; unsigned r; uint32_t s = 11;
    for (r = 0; r < sizeof RATES / sizeof RATES[0]; r++) {
        double low[2] = { 0, 0 }, gain = 1.0; long n, bad = 0, over = 0, spared = 0; int i, k;
        lim_init(&part, RATES[r], 1);
        lim_init(&full, RATES[r], 1);
        full.quiet = 0.0;                             /* aucune économie : filtre calculé pour chaque trame */
        full.w2 = 1e9;
        for (n = 0; n < PN; ) {
            const int kind = (int)(n / 5000) % 6; int len = BLOCK;
            s ^= s << 13; s ^= s >> 17; s ^= s << 5;
            if (s % 3 == 0) len = 1 + (int)(s / 3 % BLOCK);
            if (kind == 5) gain = 1.0;
            else if ((s >> 12) % 8 == 0) gain = pow(10.0, (s >> 16) / 65536.0 * 0.8 - 0.1);
            for (i = 0; i < len; i++)
                for (k = 0; k < 2; k++) {
                    const double u = 2 * M_PI * (double)(n + i) / RATES[r]; double w;
                    s ^= s << 13; s ^= s >> 17; s ^= s << 5;
                    w = s / 4294967296.0 * 2 - 1;
                    x[k][i] = gain * (kind == 0 ? w : kind == 1 ? 0.6 * sin(80 * u) + 0.4 * sin(440.3 * u) :
                                      kind == 2 ? 0.5 * sin(9000 * u + k) + 0.5 * sin(15300.7 * u) :
                                      kind == 3 ? (fabs(w) > 0.997 ? w : 0.02 * w) :
                                      kind == 5 ? lim_between(n + i, part.win + 6) : (low[k] = 0.98 * low[k] + 0.1 * w) + 0.05 * w);
                }
            lim_peaks(&part, x, len, pk[0] + n);
            lim_peaks(&full, x, len, pk[1] + n);
            n += len;
        }
        for (n = part.win; n < PN; n++) {
            float a = (float)LIM_CEIL, c = a;
            for (i = 0; i < (int)part.win; i++) { a = fmaxf(a, pk[0][n - i]); c = fmaxf(c, pk[1][n - i]); }
            bad += a != c;
            over += c > (float)LIM_CEIL;
            spared += pk[0][n] != pk[1][n];
        }
        snprintf(name, sizeof name, "%.0f Hz : recherche des crêtes allégée, mêmes crêtes retenues que le calcul complet", RATES[r]);
        printf("%s : %ld trames fausses, %ld au-dessus du plafond, %ld crêtes épargnées\n", name, bad, over, spared);
        TRUE(name, bad == 0 && over > PN / 4 && spared > PN / 10);
    }
}

/* Pi 2 : limiteur sans crête vraie */
static void lim_simple_tests(void)
{
    static const double RATES[] = { 44100, 48000, 96000, 192000 }; static const int DELAY[] = { 62, 62, 126, 254 };
    static const struct { const char *model; int pi2; } M[] = { { "Raspberry Pi 2 Model B Rev 1.1", 1 }, { "Raspberry Pi 2 Model B Rev 1.2", 1 },
        { "Raspberry Pi 3 Model B Rev 1.2", 0 }, { "Raspberry Pi Zero 2 W Rev 1.0", 0 }, { "Raspberry Pi 4 Model B Rev 1.5", 0 }, { "", 0 } };
    const long top = LIM_N - LIM_N % 239; char name[128]; unsigned k; long i; uint32_t s = 1; int ok = 1;
    for (k = 0; k < sizeof M / sizeof M[0]; k++) {
        FILE *f = fopen("test_dsp_model.txt", "wb"); fwrite(M[k].model, 1, strlen(M[k].model) + 1, f); fclose(f);
        ok &= is_pi2("test_dsp_model.txt") == M[k].pi2;
    }
    remove("test_dsp_model.txt");
    TRUE("Pi 2 reconnu, pas les autres modèles", ok && !is_pi2("test_dsp_absent.txt"));
    lim_simple = 1;
    for (k = 0; k < 4; k++) {
        static lim_t l; double red, peak = 0; long bad = 0;
        lim_init(&l, RATES[k], 1);
        for (i = 0; i < LIM_N; i++) {                /* bruit fort, puis petit son */
            s ^= s << 13; s ^= s >> 17; s ^= s << 5;
            lim_x[0][i] = (i < 30000 ? 1.0 : 0.0) * (s / 4294967296.0 * 2 - 1); lim_x[1][i] = -0.5 * lim_x[0][i];
        }
        red = lim_run(RATES[k], 12, 1, NULL, 0);
        for (i = 0; i < top; i++) peak = fmax(peak, fmax(fabs(lim_y[0][i]), fabs(lim_y[1][i])));
        for (i = 0; i < LIM_N; i++) lim_x[0][i] = lim_x[1][i] = 0.8 * sin((double)i * i * 1e-6);
        lim_run(RATES[k], 0, 1, NULL, 0);
        for (i = DELAY[k]; i < top; i++) bad += lim_y[0][i] != lrint(lim_x[0][i - DELAY[k]] * 8388608) / 8388608.0;
        printf("%6.0f Hz, Pi 2 : crête %.4f dBFS, réduction %.1f dB, retard %u trames, %ld trames changées sous le plafond\n", RATES[k], 20 * log10(peak), red, l.delay, bad);
        snprintf(name, sizeof name, "%.0f Hz, Pi 2 : échantillons sous -1 dBFS, son faible intact", RATES[k]);
        TRUE(name, peak <= LIM_CEIL + 1.3e-7 && peak > 0.99 * LIM_CEIL && red > 12 && red < 13.1 && l.delay == (uint32_t)DELAY[k] && l.np == 0 && bad == 0);
    }
    lim_simple = 0;
}

static void lim_tests(void)
{
    static const double RATES[] = { 44100, 48000, 96000, 192000 };
    const long top = LIM_N - LIM_N % 239;
    char name[96]; unsigned k; long i; int ch, ok; uint32_t s = 1; double red;

    printf("\n--- limiteur ---\n");
    for (k = 0; k < sizeof RATES / sizeof RATES[0]; k++) {
        const double fs = RATES[k]; const int D = fs > 150000 ? 262 : fs > 70000 ? 134 : 78;
        double peak = 0, y;
        for (i = 0; i < LIM_N; i++)                  /* son faible, fréquences sans rapport entre les voies */
            for (ch = 0; ch < 2; ch++)
                lim_x[ch][i] = 0.6 * sin(2 * M_PI * fmod((ch ? 3301.0 : 997.0) * i / fs, 1.0));
        red = lim_run(fs, 0, 1, NULL, 0);
        for (ok = red == 0, i = D; i < top; i++)
            for (ch = 0; ch < 2; ch++)
                ok &= lim_y[ch][i] == lrint(lim_x[ch][i - D] * 8388608) / 8388608.0;
        snprintf(name, sizeof name, "%.0f Hz, rien à retenir : son retardé de %.2f ms, au bit près", fs, D / fs * 1000);
        TRUE(name, ok);
        for (i = 0; i < LIM_N; i++)                  /* bruit, bouffées et impulsions isolées, voies indépendantes */
            for (ch = 0; ch < 2; ch++) {
                double v;
                s ^= s << 13; s ^= s >> 17; s ^= s << 5;
                v = s / 4294967296.0 * 2 - 1;
                lim_x[ch][i] = (i / 4000) % 3 == 0 ? v : (i / 4000) % 3 == 1 ? 0.02 * v : s % 997 == 0 ? v : 0;
            }
        red = lim_run(fs, 12, 1, NULL, 0);
        for (i = 0; i < top; i++)
            for (ch = 0; ch < 2; ch++)
                if ((y = fabs(lim_y[ch][i])) > peak) peak = y;
        printf("bruit et impulsions +12 dB : crête %.6f dBFS, réduction %.2f dB\n", 20 * log10(peak), red);
        snprintf(name, sizeof name, "%.0f Hz, +12 dB : aucun échantillon au-dessus de -1 dBFS", fs);
        TRUE(name, peak <= LIM_CEIL + 1.3e-7 && peak > 0.99 * LIM_CEIL && red > 12 && red < 20);    /* bruit blanc : crêtes vraies jusqu'à 6 dB au-dessus */
    }
    {   /* sons purs poussés de 9 dB au-dessus : propres, là où l'écrêtage déforme */
        static const double F[] = { 40, 100, 1000, 6000 };
        for (k = 0; k < 4; k++) {
            double h = -200, c = -200, lv; int j;
            for (i = 0; i < LIM_N; i++)
                lim_x[0][i] = lim_x[1][i] = 0.7079458 * sin(2 * M_PI * fmod(F[k] * i / 96000, 1.0));
            lim_run(96000, 12, 1, NULL, 0);
            lv = tone_db(lim_y[0] + 47000, 48000, F[k], 96000);
            for (j = 2; j <= 5; j++) h = fmax(h, tone_db(lim_y[0] + 47000, 48000, j * F[k], 96000) - lv);
            lim_run(96000, 12, 0, NULL, 0);
            for (j = 2; j <= 5; j++) c = fmax(c, tone_db(lim_y[0] + 47000, 48000, j * F[k], 96000) - lv);
            printf("%4.0f Hz poussé 9 dB trop fort : %.2f dBFS, harmoniques %.0f dB (coupé net : %.0f dB)\n", F[k], lv, h, c);
            snprintf(name, sizeof name, "%.0f Hz : niveau au plafond, sans distorsion", F[k]);
            TRUE(name, fabs(lv + 1) < 0.05 && h < -90 && c > -20);
        }
    }
    {   /* crête brève dans un son tenu : descente et remontée sans marche, puis retour exact */
        const long flips[] = { 24000, 24500, 48000, 72000 }; double jump = 0, dg = 0, prev = 1; long at = 0;
        for (i = 0; i < LIM_N; i++)
            lim_x[0][i] = lim_x[1][i] = (i > 20000 && i < 20200 ? 0.95 : 0.12) * sin(2 * M_PI * fmod(1000.0 * i / 96000, 1.0));
        lim_run(96000, 6, 1, NULL, 0);
        for (i = 19000; i < top; i++) {
            const double x = lim_x[0][i - 134] * 1.9952623;
            if (fabs(x) > 0.1) {                     /* gain appliqué, vu de l'extérieur */
                const double g = lim_y[0][i] / x;
                if (i > 19200) dg = fmax(dg, fabs(g - prev) / (double)(i - at));
                prev = g;
                at = i;
            }
        }
        printf("crête de 2 ms à +4,6 dB : plus grand pas du gain %.4f par trame\n", dg);
        TRUE("crête brève : gain sans marche", dg < 0.012);
        for (k = 0; k < 2; k++) {                    /* 2,5 s après la crête : gain revenu à 1, son au bit près, calcul du gain arrêté */
            static dsp_t d; meters_t m; static int32_t in[2 * 256], out[2 * 256], past[1024]; const double fs = k ? 96000 : 48000;
            eq_t e = EQ_DEFAULT; long n, bad = 0, seen = 0; int j;
            e.bypass = 1; e.lim_on = 1; e.gain = 12; eq_sanitize(&e, fs); dsp_init(&d, fs, &e); e.gain = 0;
            for (n = 0; n < (long)(3 * fs); n += 256) {
                if (n >= (long)(0.4 * fs)) { d.tgt.gain = 0; memset(&m, 0, sizeof m); }
                for (j = 0; j < 256; j++)            /* fort pendant 0,3 s, puis petit son */
                    in[2 * j] = in[2 * j + 1] = past[(n + j) & 1023] =
                        (int32_t)((uint32_t)(int32_t)lrint((n < (long)(0.3 * fs) ? 0.9 : 0.05) * sin((double)(n + j) * (n + j) * 1e-6) * 8388608) << 8);
                process(&d, &m, in, 256, out);
                for (j = 0; j < 256 && n > (long)(2.9 * fs); j++, seen++)
                    bad += out[2 * j] != past[(n + j - d.lim.delay) & 1023] || out[2 * j + 1] != out[2 * j];
            }
            printf("%.0f Hz, 2,5 s après une crête : gain %.6f, %ld trames différentes sur %ld\n", fs, d.lim.r, bad, seen);
            snprintf(name, sizeof name, "%.0f Hz : après une crête, retour exact au son d'origine", fs);
            TRUE(name, bad == 0 && seen > 1000 && d.lim.r == 1.0 && d.lim.busy == 0);
        }
        for (i = 0; i < LIM_N; i++)                  /* allumé et éteint en pleine lecture (dont deux fois en 5 ms) */
            lim_x[0][i] = lim_x[1][i] = 0.4 * sin(2 * M_PI * fmod(200.0 * i / 96000, 1.0));
        lim_run(96000, 0, 0, flips, 4);
        for (i = 1; i < top; i++) jump = fmax(jump, fabs(lim_y[0][i] - lim_y[0][i - 1]));
        TRUE("allumé et éteint en cours de lecture : pas de clic", jump < 1.1 * 0.4 * 2 * M_PI * 200 / 96000);
        for (ok = 1, i = 80000; i < top; i++) ok &= lim_y[0][i] == lrint(lim_x[0][i] * 8388608) / 8388608.0;
        TRUE("éteint : au bit près, sans retard", ok);
    }
    {
        eq_t e; FILE *f = fopen("test_dsp_lim.txt", "w");
        fputs("LIM_ON=1\n", f); fclose(f);
        eq_load("test_dsp_lim.txt", &e); eq_sanitize(&e, 96000); remove("test_dsp_lim.txt");
        TRUE("réglage lu, éteint par défaut", e.lim_on == 1 && EQ_DEFAULT.lim_on == 0);
    }
    lim_true_peak_tests();
    lim_partial_tests();
    lim_simple_tests();
}

/* ------------------------------------------------------------------ Mixage : voies, départs et retours d'effets */

/* Mixage en service, faders et retours à 0 dB, tous les départs fermés ; effets et sirène en service, sans bypass. */
static eq_t mxe(void)
{
    eq_t e = EQ_DEFAULT;
    int c, f;
    e.eq_on = 0; e.mix_on = 1; e.mix_bypass = 0;
    for (c = 0; c < MX_CH; c++) for (f = 0; f < MX_FX; f++) e.mix_send[c][f] = 0;
    e.fx_on = 1; e.fx_bypass = 0; e.echo_time = 100; e.echo_fb = 0; e.echo_tone = 20000; e.rev_time = 0.5; e.rev_pre = 0;
    e.dly_on = 1; e.dly_bypass = 0; e.dly_time = 100; e.dly_fb = 0; e.dly_tone = 20000; e.dly_low = 20; e.dly_drive = 0; e.dly_mod = 0;
    e.flt_on = 1; e.flt_bypass = 0; e.flt_type = FLT_LP; e.flt_freq = 1000; e.flt_res = 0;
    e.sir_on = 1; e.sir_wave = SIR_SINE; e.sir_depth = 0; e.sir_pitch = 500; e.sir_level = -12; e.sir_tone = 20000; e.sir_release = 50;
    e.sir_sweep = 0;
    return e;
}

#define MXN 96000                                    /* 2 s à 48 kHz */
static int32_t mx_in[2 * MXN], mx_out[2 * MXN];
static double mx_rms(const int32_t *x, long a, long b)
{
    double s = 0; long i;
    for (i = 2 * a; i < 2 * b; i++) s += f24(x[i]) * f24(x[i]);
    return sqrt(s / (2.0 * (b - a)));
}
static double mx_db(long a, long b) { return 20 * log10(fmax(mx_rms(mx_out, a, b) / fmax(mx_rms(mx_in, a, b), 1e-9), 1e-9)); }
static void mx_sine(double f, double amp, long a, long b)
{
    long i;
    memset(mx_in, 0, sizeof mx_in);
    for (i = a; i < b; i++) mx_in[2 * i] = mx_in[2 * i + 1] = s24(amp * sin(2 * M_PI * f * i / 48000));
}
/* Sinus continu de fréquence f dans le réglage e : gain mesuré sur la dernière seconde, dB. gate : sirène déclenchée. */
static double mx_gain(eq_t e, double f, int gate)
{
    dsp_t d;
    eq_sanitize(&e, 48000); dsp_init(&d, 48000, &e); d.sir.gate = gate;
    mx_sine(f, 0.1, 0, MXN);
    fx_proc(&d, mx_in, mx_out, 0, MXN);
    return mx_db(48000, MXN);
}
static int mx_exact(long a, long b)
{
    long i;
    for (i = 2 * a; i < 2 * b; i++) if (mx_out[i] != (int32_t)((uint32_t)mx_in[i] & 0xFFFFFF00u)) return 0;
    return 1;
}
/* Plus grand écart entre trois trames de suite (courbure) : un clic y ressort bien plus qu'un son grave. */
static double mx_click(long a, long b)
{
    double j = 0; long i;
    for (i = a + 1; i < b - 1; i++) j = fmax(j, fabs(f24(mx_out[2 * i - 2]) - 2 * f24(mx_out[2 * i]) + f24(mx_out[2 * i + 2])));
    return j;
}

static void mix_tests(void)
{
    static dsp_t d, r; meters_t m; eq_t e, l; long i, n; int k, ok;
    printf("\n--- mixage : voies, départs et retours ---\n");
    fx_seed = 777;

    e = mxe(); eq_sanitize(&e, 48000); dsp_init(&d, 48000, &e);
    for (i = 0; i < 2 * MXN; i++) mx_in[i] = (int32_t)((uint32_t)s24(0.5 * fx_noise()) | 0x5A);
    memset(&m, 0, sizeof m);
    for (n = 0; n < MXN; n += 256) process(&d, &m, mx_in + 2 * n, 256, mx_out + 2 * n);
    TRUE("mixage en service, entrée à 0 dB, départs fermés : au bit près", mx_exact(9600, MXN));
    TRUE("  aucun effet calculé sans rien y envoyer", !d.fx.eact && !d.fx.ract && !d.dly.act);
    TRUE("  niveau des voies publié (entrée seule)", m.mix[MX_IN] > 0.45 && m.mix[MX_SIR] == 0 && m.mix[MX_CH + MX_ECHO] == 0);
    e.mix_bypass = 1; e.echo_level = 0; e.rev_level = 0; e.dly_bypass = 1; e.flt_bypass = 1;
    eq_sanitize(&e, 48000); dsp_init(&d, 48000, &e); fx_proc(&d, mx_in, mx_out, 0, MXN);
    TRUE("mixage en bypass : au bit près", mx_exact(0, MXN) && !d.mx.act);

    e = mxe(); e.mix_level[MX_IN] = -6;
    CHECK("fader de l'entrée à -6 dB", mx_gain(e, 1000, 0), -6, 0.01);
    e.mix_level[MX_IN] = 6;  CHECK("fader de l'entrée à +6 dB", mx_gain(e, 1000, 0), 6, 0.01);
    e.mix_level[MX_IN] = MIX_OFF; TRUE("fader tout en bas : silence", mx_gain(e, 1000, 0) < -150);
    e = mxe(); e.mix_mute[MX_IN] = 1; e.mix_send[MX_IN][MX_ECHO] = e.mix_send[MX_IN][MX_REV] = 100; e.mix_pre[MX_IN] = 1;
    TRUE("entrée coupée : départs coupés aussi, même avant fader", mx_gain(e, 1000, 0) < -150);

    /* écho : impulsion de 1 ms, répétition à 100 ms */
    e = mxe(); e.mix_send[MX_IN][MX_ECHO] = 50; eq_sanitize(&e, 48000); dsp_init(&d, 48000, &e);
    mx_sine(1000, 0.5, 24000, 24480); fx_proc(&d, mx_in, mx_out, 0, MXN);
    CHECK("départ écho 50 % : son direct", mx_db(24000, 24480), 0, 0.01);
    CHECK("  répétition 100 ms après", 20 * log10(mx_rms(mx_out, 28800, 29280) / mx_rms(mx_in, 24000, 24480)), -6.02, 0.05);
    e.mix_ret[MX_ECHO] = -10; eq_sanitize(&e, 48000); dsp_init(&d, 48000, &e); fx_proc(&d, mx_in, mx_out, 0, MXN);
    CHECK("  retour de l'écho à -10 dB", 20 * log10(mx_rms(mx_out, 28800, 29280) / mx_rms(mx_in, 24000, 24480)), -16.02, 0.05);
    e.mix_rmute[MX_ECHO] = 1; eq_sanitize(&e, 48000); dsp_init(&d, 48000, &e); fx_proc(&d, mx_in, mx_out, 0, MXN);
    TRUE("  retour coupé : plus de répétition", mx_rms(mx_out, 28800, 29280) == 0);
    TRUE("  niveau propre de l'écho (ECHO_LEVEL) sans effet ici", e.echo_level == 20);
    e = mxe(); e.mix_send[MX_IN][MX_ECHO] = 100; e.mix_level[MX_IN] = MIX_OFF; eq_sanitize(&e, 48000); dsp_init(&d, 48000, &e);
    fx_proc(&d, mx_in, mx_out, 0, MXN);
    TRUE("départ après fader, fader fermé : rien", mx_rms(mx_out, 28800, 29280) == 0);
    e.mix_pre[MX_IN] = 1; eq_sanitize(&e, 48000); dsp_init(&d, 48000, &e); fx_proc(&d, mx_in, mx_out, 0, MXN);
    CHECK("départ avant fader, fader fermé : l'écho seul", 20 * log10(mx_rms(mx_out, 28800, 29280) / mx_rms(mx_in, 24000, 24480)), 0, 0.05);
    TRUE("  sans son direct", mx_rms(mx_out, 24000, 24480) == 0);

    /* délai : son retardé seul, à son niveau, sans doubler le son direct (son faible : la boucle sature en douceur) */
    mx_sine(1000, 0.02, 24000, 24480);
    e = mxe(); e.mix_send[MX_IN][MX_DLY] = 100; eq_sanitize(&e, 48000); dsp_init(&d, 48000, &e); fx_proc(&d, mx_in, mx_out, 0, MXN);
    CHECK("départ délai 100 % : son direct", mx_db(24000, 24480), 0, 0.01);
    CHECK("  son retardé au même niveau", 20 * log10(mx_rms(mx_out, 28800, 29280) / mx_rms(mx_in, 24000, 24480)), 0, 0.15);

    /* réverbération seule : niveau et extinction */
    mx_sine(1000, 0.5, 24000, 24480);
    e = mxe(); e.mix_send[MX_IN][MX_REV] = 100; eq_sanitize(&e, 48000); dsp_init(&d, 48000, &e); fx_proc(&d, mx_in, mx_out, 0, MXN);
    TRUE("départ réverbération : une traîne après le son", mx_rms(mx_out, 26000, 30000) > 1e-3 && d.fx.eact == 0);
    e = mxe(); e.mix_send[MX_IN][MX_ECHO] = 100; eq_sanitize(&e, 48000); dsp_init(&d, 48000, &e); fx_proc(&d, mx_in, mx_out, 0, MXN);
    TRUE("écho sans le routage vers la réverbération : pas de traîne", mx_rms(mx_out, 30000, 40000) < 1e-6);
    e.mix_feed[MX_ECHO][MX_REV] = 1; eq_sanitize(&e, 48000); dsp_init(&d, 48000, &e); fx_proc(&d, mx_in, mx_out, 0, MXN);
    TRUE("retour de l'écho dans la réverbération : traîne après la répétition", mx_rms(mx_out, 30000, 34000) > 1e-3
         && mx_rms(mx_out, 25000, 28700) < 1e-6);

    /* filtre : en départ et retour, puis en série */
    e = mxe(); e.mix_level[MX_IN] = MIX_OFF; e.mix_pre[MX_IN] = 1; e.mix_send[MX_IN][MX_FLT] = 100;
    CHECK("filtre en départ et retour, son filtré seul (1 kHz)", mx_gain(e, 1000, 0), -3.01, 0.05);
    CHECK("  (4 kHz)", mx_gain(e, 4000, 0), fth(FLT_LP, 0, 1000, 0, 4000 * 1.0), 0.6);
    l = e; l.flt_bypass = 1;
    TRUE("  filtre en bypass : son retour se tait", mx_gain(l, 1000, 0) < -150);
    l = e; l.mix_flt = MXF_IN; l.mix_level[MX_IN] = 0;
    CHECK("filtre en série sur l'entrée (1 kHz)", mx_gain(l, 1000, 0), -3.01, 0.05);
    l.flt_bypass = 1; CHECK("  filtre en bypass : son direct", mx_gain(l, 1000, 0), 0, 0.01);
    l = e; l.mix_flt = MXF_SIR; l.mix_level[MX_IN] = 0;
    CHECK("filtre en série sur la sirène : entrée intacte", mx_gain(l, 1000, 0), 0, 0.001);

    /* sirène : sa voie, ses départs, sans toucher à l'entrée */
    memset(mx_in, 0, sizeof mx_in);
    e = mxe(); eq_sanitize(&e, 48000); dsp_init(&d, 48000, &e); d.sir.gate = 1; fx_proc(&d, mx_in, mx_out, 0, MXN);
    CHECK("sirène à -12 dBFS, fader à 0 dB (RMS)", 20 * log10(mx_rms(mx_out, 24000, MXN)), -15.05, 0.1);
    e.mix_level[MX_SIR] = -10; eq_sanitize(&e, 48000); dsp_init(&d, 48000, &e); d.sir.gate = 1; fx_proc(&d, mx_in, mx_out, 0, MXN);
    CHECK("  fader de la sirène à -10 dB", 20 * log10(mx_rms(mx_out, 24000, MXN)), -25.05, 0.1);
    e.mix_flt = MXF_SIR; e.flt_type = FLT_HP; e.flt_freq = 500; eq_sanitize(&e, 48000); dsp_init(&d, 48000, &e); d.sir.gate = 1;
    fx_proc(&d, mx_in, mx_out, 0, MXN);
    CHECK("  et passe-haut 500 Hz en série sur elle", 20 * log10(mx_rms(mx_out, 24000, MXN)), -28.06, 0.1);
    e = mxe(); e.mix_send[MX_SIR][MX_ECHO] = 100; e.mix_level[MX_SIR] = MIX_OFF; e.mix_pre[MX_SIR] = 1; e.echo_fb = 50;
    eq_sanitize(&e, 48000); dsp_init(&d, 48000, &e); mx_sine(1000, 0.1, 0, MXN);
    fx_proc(&d, mx_in, mx_out, 0, 24000); d.sir.gate = 1; fx_proc(&d, mx_in, mx_out, 24000, 28800);
    TRUE("départ de la sirène vers l'écho : entrée sans écho, au bit près avant elle", mx_exact(0, 24000));
    d.sir.gate = 0; fx_proc(&d, mx_in, mx_out, 28800, MXN);
    TRUE("  répétitions de la sirène après elle", !mx_exact(28800, 36000) && d.fx.eact);
    for (k = 0; k < 3; k++) fx_proc(&d, mx_in, mx_out, 0, MXN);
    TRUE("  puis éteintes : plus calculé, de nouveau au bit près", !d.fx.eact && mx_exact(48000, MXN));

    /* effets en série rejoués par la matrice : même son que la chaîne habituelle, sur des réglages au hasard */
    for (ok = 1, k = 0; k < 6 && ok; k++) {
        double worst = 0;
        static int32_t o2[2 * MXN];
        e = mxe(); e.mix_on = 0; e.echo_level = 10 + 15 * k; e.rev_level = 60 - 10 * k; e.dly_mix = 20 * k; e.dly_fb = 60; e.echo_fb = 50;
        e.flt_type = k % 3; e.flt2_bypass = k & 1; e.dly_mode = k & 1; e.echo_ping = k > 2;
        eq_sanitize(&e, 48000); dsp_init(&d, 48000, &e);
        for (i = 0; i < 2 * MXN; i++) mx_in[i] = i < 2 * 60000 ? s24(0.2 * fx_noise()) : 0;
        d.sir.gate = 1; fx_proc(&d, mx_in, mx_out, 0, MXN);
        dsp_free(&d); test_fx_mem = test_dly_mem = NULL;
        dsp_init(&r, 48000, &e); r.sir.gate = 1; memset(&m, 0, sizeof m);
        for (n = 0; n < MXN; n += 256) {             /* matrice gardée de force, avec les gains des effets en série */
            if (!r.mx.act) { r.mx.act = 1; r.mx.place = MXF_IN; mx_gains(&r.tgt, 0, r.mx.g); }
            process(&r, &m, mx_in + 2 * n, 256, o2 + 2 * n);
        }
        for (i = 0; i < 2 * MXN; i++) worst = fmax(worst, fabs(f24(o2[i]) - f24(mx_out[i])));
        ok = worst < 3e-7;                           /* 2 à 3 derniers bits des 24 : arrondis des lignes en simple précision */
        if (!ok) printf("  réglage %d : écart %.3g\n", k, worst);
    }
    TRUE("effets en série rejoués par la matrice : même son", ok);

    /* mise en service, routage et retour en pleine lecture, effets chargés : pas de clic */
    {
        const char *nm[5] = { "mis en service", "filtre en série sur l'entrée", "filtre en départ et retour", "coupures basculées", "retour aux effets en série" };
        e = mxe(); e.mix_bypass = 1; e.flt_type = FLT_LP; e.flt_freq = 4000; e.echo_level = 40; e.rev_level = 30; e.dly_mix = 40;
        e.echo_tone = 2000; e.dly_tone = 2000;
        eq_sanitize(&e, 48000); dsp_init(&d, 48000, &e);
        mx_sine(100, 0.2, 0, MXN);
        fx_proc(&d, mx_in, mx_out, 0, MXN);
        for (k = 0; k < 5; k++) {
            double c;
            l = e; l.mix_bypass = k == 4; l.mix_flt = k == 1 ? MXF_IN : MXF_SEND; l.mix_send[MX_IN][MX_FLT] = 60;
            l.mix_send[MX_IN][MX_ECHO] = 30; l.mix_send[MX_IN][MX_REV] = 40; l.mix_send[MX_IN][MX_DLY] = 50; l.mix_level[MX_IN] = -3;
            l.mix_feed[MX_FLT][MX_REV] = 1; if (k == 3) { l.mix_rmute[MX_DLY] = l.mix_rmute[MX_FLT] = l.mix_mute[MX_SIR] = 1; }
            fx_set(&d, l);
            fx_proc(&d, mx_in, mx_out, 0, MXN);      /* 2 s = 200 périodes : le sinus se raccorde */
            c = mx_click(0, 24000);
            printf("%-34s : plus grande courbure %.2e\n", nm[k], c);
            TRUE("  sans clic", c < 6e-4);
        }
        TRUE("revenu à la chaîne habituelle", !d.mx.act);
    }

    e = mxe(); e.mix_level[0] = -99; e.mix_level[1] = 99; e.mix_send[0][0] = 500; e.mix_ret[3] = 50; e.mix_flt = 7; e.mix_mute[1] = 5;
    e.mix_feed[MX_REV][MX_ECHO] = 1; e.mix_feed[MX_ECHO][MX_ECHO] = 1; e.mix_feed[MX_FLT][MX_REV] = 4; eq_sanitize(&e, 48000);
    TRUE("bornes ; jamais d'effet vers lui-même ni en arrière", e.mix_level[0] == MIX_OFF && e.mix_level[1] == MIX_MAX && e.mix_send[0][0] == 100
         && e.mix_ret[3] == MIX_MAX && e.mix_flt == MXF_SEND && e.mix_mute[1] == 1 && !e.mix_feed[MX_REV][MX_ECHO]
         && !e.mix_feed[MX_ECHO][MX_ECHO] && e.mix_feed[MX_FLT][MX_REV] == 1);
    {
        const char *path = "/tmp/test_dsp_mix.txt";
        FILE *f = fopen(path, "w");
        fputs("MIX_ON=1\nMIX_BYPASS=0\nMIX_IN_LEVEL=-3.5\nMIX_IN_MUTE=1\nMIX_IN_PRE=1\nMIX_IN_FLT=11\nMIX_IN_DLY=12\nMIX_IN_ECHO=13\nMIX_IN_REV=14\n"
              "MIX_SIR_LEVEL=2\nMIX_SIR_FLT=21\nMIX_SIR_DLY=22\nMIX_SIR_ECHO=23\nMIX_SIR_REV=24\nMIX_FLT_RET=-1\nMIX_DLY_RET=-2\nMIX_ECHO_RET=-3\n"
              "MIX_REV_RET=-4\nMIX_REV_MUTE=1\nMIX_FLT_POS=2\nMIX_FLT_DLY=1\nMIX_DLY_REV=1\nMIX_ECHO_REV=1\nMIX_=1\nMIX_IN=1\nMIX_XX_YY=1\n"
              "MIX_IN_=1\nMIX_REV_ECHO=1\n", f);
        fclose(f);
        eq_load(path, &e); eq_sanitize(&e, 96000);
        TRUE("lecture des voies", e.mix_on && !e.mix_bypass && e.mix_level[0] == -3.5 && e.mix_mute[0] && e.mix_pre[0] && e.mix_level[1] == 2
             && !e.mix_mute[1] && !e.mix_pre[1]);
        for (ok = 1, k = 0; k < 8; k++) ok &= e.mix_send[k / 4][k % 4] == 11 + k % 4 + 10 * (k / 4);
        TRUE("lecture des départs", ok);
        TRUE("lecture des retours et du routage", e.mix_ret[0] == -1 && e.mix_ret[1] == -2 && e.mix_ret[2] == -3 && e.mix_ret[3] == -4
             && e.mix_rmute[3] && !e.mix_rmute[0] && e.mix_flt == MXF_SIR && e.mix_feed[0][1] && !e.mix_feed[0][2] && e.mix_feed[1][3]
             && e.mix_feed[2][3] && !e.mix_feed[3][2]);
        remove(path);
    }
    {   /* relevé des niveaux : tous les réglages y tiennent, au plus long, et les crêtes du mixage aussi */
        const char *path = "/tmp/test_dsp_lvl.json";
        static char buf[8192]; stats_t s; FILE *f; size_t got = 0; double *p;
        memset(&s, 0, sizeof s); s.eq_src = "enregistré"; s.bus = "/run/audiopitx/audio";
        static tb3_t t3; static tr8_t t8; static smp_t sm; static smp_bankf_t sb;
        t3.act = 1; t3.at_pos = 1e10; t3.pat = 0xFFFFFFFFu; t3.at = t3.first = INT64_MIN; s.tb3 = &t3;
        t8.act = 1; t8.pos = 1e10; t8.pat = t8.pat0 = 0xFFFFFFFFu; t8.now = INT64_MIN; s.tr8 = &t8;
        sm.act = SMP_VOICES; sm.pos = 1e10; sm.pat = sm.pat0 = sb.id = 0xFFFFFFFFu; sm.now = INT64_MIN; sm.bank[0].f = &sb; s.smp = &sm;
        e = EQ_DEFAULT; e.mix_on = 1; e.mix_bypass = 0;
        for (p = &e.mix_level[0]; p < &e.mix_level[MX_CH]; p++) *p = MIX_OFF + 0.25;
        for (k = 0; k < 8; k++) e.mix_send[k / 4][k % 4] = 99.99;
        for (k = 0; k < NB; k++) { e.b[k].gain = -11.25; e.b[k].freq = 1999.9; e.b[k].q = 1.234; }
        for (k = 0; k < NG; k++) e.geq[k] = -11.25;
        e.eq_on = e.geq_on = 1;
        e.echo_time = 1999.999; e.dly_time = 1999.999; e.echo_tone = 19999.999; e.dly_tone = 19999.999; e.sir_tone = 19999.9; e.sir_release = 7999.9;
        eq_sanitize(&e, 96000); dsp_init(&d, 96000, &e); d.bands_on = 1; memset(&m, 0, sizeof m);
        memset(mx_in, 0, sizeof mx_in); process(&d, &m, mx_in, 256, mx_out);
        remove(path);
        write_levels(path, &m, &d, &s, 96000, 256, 4096, SND_PCM_FORMAT_S32_LE);
        if ((f = fopen(path, "r"))) { got = fread(buf, 1, sizeof buf - 1, f); fclose(f); }
        buf[got] = 0;
        printf("relevé : %d octets\n", (int)got);
        TRUE("relevé écrit en entier, avec le mixage", got > 2000 && got < 7200 && !strcmp(buf + got - 2, "}\n") && strstr(buf, "\"mix_echo_rev\":0")
             && strstr(buf, "\"mix_sir_rev\":99.99") && strstr(buf, "\"mixer\":[-120.0,-120.0,-120.0,-120.0,-120.0,-120.0]"));
        remove(path);
    }
}

/* Synthé (synth.h) : son calculé par le moteur, ajouté à la voie de la sirène ; ici, un sinus à sa place. */
static void synth_tests(void)
{
    enum { L = 48000 };
    static const char *const NAME[] = { "effets en série", "délai", "mixage" };
    static double y[L];
    const double fs = 48000;
    int32_t in[2 * 256] = { 0 }, out[2 * 256];
    char name[96];
    int i, k, n;
    printf("\n--- instruments des plugins ---\n");
    {   /* somme des instruments : au bit près, un seul inchangé, aucun : rien */
        static double a[64], b2[64], b3[64], b4[64];
        double *b[INS_N] = { a, b2, b3, b4 };
        int on[INS_N] = { 0 }, ok = 1;
        for (i = 0; i < 64; i++) { a[i] = i / 128.0; b2[i] = -i / 512.0; }
        TRUE("instruments muets : rien à ajouter", ins_sum(b, on, 64) == NULL);
        on[INS_BASS33] = 1;
        TRUE("un seul instrument : sa période telle quelle", ins_sum(b, on, 64) == b2 && b2[4] == -4 / 512.0 && a[4] == 4 / 128.0);
        on[INS_SYNTH] = 1;
        ok = ins_sum(b, on, 64) == a;
        for (i = 0; i < 64; i++) ok &= a[i] == i / 128.0 - i / 512.0;
        TRUE("deux instruments : additionnés", ok);
        for (i = 0; i < 64; i++) { a[i] = i / 128.0; b3[i] = i / 1024.0; }
        on[INS_BEAT88] = 1;
        ok = ins_sum(b, on, 64) == a;
        for (i = 0; i < 64; i++) ok &= a[i] == i / 128.0 - i / 512.0 + i / 1024.0;
        TRUE("trois instruments : additionnés", ok);
        for (i = 0; i < 64; i++) { a[i] = i / 128.0; b4[i] = -i / 2048.0; }
        on[INS_SAMPLER] = 1;
        ok = ins_sum(b, on, 64) == a;
        for (i = 0; i < 64; i++) ok &= a[i] == i / 128.0 - i / 512.0 + i / 1024.0 - i / 2048.0;
        TRUE("quatre instruments : additionnés", ok);
    }
    {   /* basse acid : relevé, silence sans plugin */
        static tb3_t t;
        static double o[256];
        char js[96];
        tb3_init(&t, 48000);
        for (i = 0; i < 256; i++) o[i] = 7;
        TRUE("basse acid sans plugin : muette, tampon intact", !tb3_render(&t, o, 256) && o[0] == 7 && o[255] == 7);
        snprintf(js, sizeof js, TB3_JSON, TB3_JSON_ARGS(&t));
        TRUE("basse acid : relevé au repos", !strncmp(js, "[0,-1.000,", 10));
    }
    {   /* boîte à rythmes : relevé, silence sans plugin */
        static tr8_t t;
        static double o[256];
        char js[96];
        tr8_init(&t, 48000);
        for (i = 0; i < 256; i++) o[i] = 7;
        TRUE("boîte à rythmes sans plugin : muette, tampon intact", !tr8_render(&t, o, 256) && o[0] == 7 && o[255] == 7);
        snprintf(js, sizeof js, TR8_JSON, TR8_JSON_ARGS(&t));
        TRUE("boîte à rythmes : relevé au repos", !strcmp(js, "[0,-1.000,0,0,0]"));
    }
    {   /* sampler : relevé, silence sans plugin */
        static smp_t t;
        static double o[256];
        char js[96];
        smp_init(&t, 48000);
        for (i = 0; i < 256; i++) o[i] = 7;
        TRUE("sampler sans plugin : muet, tampon intact", !smp_render(&t, o, 256) && o[0] == 7 && o[255] == 7);
        snprintf(js, sizeof js, SMP_JSON, SMP_JSON_ARGS(&t));
        TRUE("sampler : relevé au repos", !strcmp(js, "[0,-1.000,0,0,0,0]"));
    }
    for (i = 0; i < L; i++)
        y[i] = 0.25 * sin(2 * M_PI * 440 * i / fs);
    for (k = 0; k < 3; k++) {
        eq_t e = EQ_DEFAULT;
        dsp_t d; meters_t m; double pk = 0; int tail = 0, exact = 1;
        e.dly_on = k == 1; e.dly_bypass = 0; e.dly_mix = 50;
        e.mix_on = k == 2; e.mix_bypass = 0;
        eq_sanitize(&e, fs); dsp_init(&d, fs, &e); memset(&m, 0, sizeof m); memset(in, 0, sizeof in);
        d.sir.ext = y;
        for (n = 0; n + 240 <= L; n += 240) {
            process(&d, &m, in, 240, out);
            for (i = 0; n > L / 2 && i < 480; i++) pk = fmax(pk, fabs(out[i] / 2147483648.0));
        }
        snprintf(name, sizeof name, "synthé, %s : période suivie, sirène au repos", NAME[k]);
        TRUE(name, d.sir.ext == y + L && !d.sir.act);
        if (k != 1) {
            snprintf(name, sizeof name, "synthé, %s : niveau exact", NAME[k]);
            CHECK(name, 20 * log10(pk / 0.25), 0, 0.1);
        }
        d.sir.ext = NULL;
        for (n = 0; n < 200; n++) {
            for (i = 0; k == 0 && i < 480; i++) in[i] = (int32_t)((uint32_t)(n * 480 + i) * 2654435761u & 0xFFFFFF00u);
            process(&d, &m, in, 240, out);
            for (i = 0; i < 480; i++) { tail += out[i] != 0; exact &= n < 100 || out[i] == in[i]; }
        }
        if (k == 0) TRUE("synthé muet : de nouveau au bit près", exact);
        if (k == 1) TRUE("synthé : le délai le répète après son arrêt", tail > 10000);
    }
}

int main(void)
{
    int ex, fin, i;
    if (getenv("EQ_ONLY")) {                         /* EQ_ONLY=1 ./test_dsp : courbe des égaliseurs et tramage seulement */
        eq_tests();
        dither_tests();
        printf(fails ? "\n%d ÉCHEC(S)\n" : "\nTout est bon\n", fails);
        return fails != 0;
    }
    if (getenv("LIM_ONLY")) {                        /* LIM_ONLY=1 ./test_dsp : limiteur seulement */
        lim_tests();
        printf("\n%s\n", fails ? "*** ÉCHECS ***" : "Tous les tests passent.");
        return fails != 0;
    }
    if (getenv("MIX_ONLY")) {                        /* MIX_ONLY=1 ./test_dsp : mixage seulement */
        mix_tests();
        printf("\n%s\n", fails ? "*** ÉCHECS ***" : "Tous les tests passent.");
        return fails != 0;
    }
    if (getenv("DLY_ONLY")) {                        /* DLY_ONLY=1 ./test_dsp : délai analogique seulement */
        dly_tests();
        printf("\n%s\n", fails ? "*** ÉCHECS ***" : "Tous les tests passent.");
        return fails != 0;
    }
    if (getenv("FLT2_ONLY")) {                       /* FLT2_ONLY=1 ./test_dsp : filtre double et sirène seulement */
        flt2_sir_tests();
        printf("\n%s\n", fails ? "*** ÉCHECS ***" : "Tous les tests passent.");
        return fails != 0;
    }
    if (getenv("CHP_ONLY")) {                        /* CHP_ONLY=1 ./test_dsp : sons 8 bits seulement */
        chp_tests();
        printf("\n%s\n", fails ? "*** ÉCHECS ***" : "Tous les tests passent.");
        return fails != 0;
    }
    if (getenv("SYN_ONLY")) {                        /* SYN_ONLY=1 ./test_dsp : synthé seulement */
        synth_tests();
        printf("\n%s\n", fails ? "*** ÉCHECS ***" : "Tous les tests passent.");
        return fails != 0;
    }
    if (getenv("FX_ONLY")) {                         /* FX_ONLY=1 ./test_dsp : écho et réverbération seulement */
        fx_tests();
        printf("\n%s\n", fails ? "*** ÉCHECS ***" : "Tous les tests passent.");
        return fails != 0;
    }
    eq_t e = EQ_DEFAULT, l;
    CHECK("plat, 1 kHz", run(e, 1000, 24, 2, NULL), 0, 0.05);
    CHECK("plat, 30 Hz", run(e, 30, 24, 2, NULL), 0, 0.05);

    e = band(0, 1, 6, 120, 0.71);  CHECK("B1 plateau +6 (120 Hz), mesure 30 Hz", run(e, 30, 24, 2, NULL), 6, 0.5);
                                   CHECK("B1 plateau +6 (120 Hz), mesure 120 Hz (mi-pente)", run(e, 120, 24, 2, NULL), 3, 0.3);
                                   CHECK("B1 plateau +6 (120 Hz), mesure 5 kHz", run(e, 5000, 24, 2, NULL), 0, 0.1);
    e = band(0, 0, 6, 120, 2);     CHECK("B1 cloche +6 (120 Hz, Q 2), mesure 120 Hz", run(e, 120, 24, 2, NULL), 6, 0.1);
                                   CHECK("B1 cloche +6 (120 Hz, Q 2), mesure 30 Hz", run(e, 30, 24, 2, NULL), 0, 0.5);
    e = band(1, 0, -9, 1000, 0.9); CHECK("B2 cloche -9 (1 kHz), mesure 1 kHz", run(e, 1000, 24, 2, NULL), -9, 0.1);
                                   CHECK("B2 cloche -9 (1 kHz), mesure 50 Hz", run(e, 50, 24, 2, NULL), 0, 0.3);
    e = band(2, 0, 6, 3000, 4);    CHECK("B3 cloche +6 (3 kHz, Q 4), mesure 3 kHz", run(e, 3000, 24, 2, NULL), 6, 0.1);
                                   CHECK("B3 cloche +6 (3 kHz, Q 4), mesure 1,5 kHz", run(e, 1500, 24, 2, NULL), 0.5, 0.5);
    e = band(3, 1, 8, 8000, 0.71); CHECK("B4 plateau +8 (8 kHz), mesure 20 kHz", run(e, 20000, 24, 2, NULL), 8, 0.6);
                                   CHECK("B4 plateau +8 (8 kHz), mesure 200 Hz", run(e, 200, 24, 2, NULL), 0, 0.1);
    e = band(3, 0, 8, 8000, 1);    CHECK("B4 cloche +8 (8 kHz), mesure 8 kHz", run(e, 8000, 24, 2, NULL), 8, 0.1);

    e = band(1, 0, 6, 1000, 1); e.b[1].kill = 1;
    CHECK("B2 kill (réglée à +6), mesure 1 kHz", run(e, 1000, 24, 2, NULL), KILL_DB, 0.5);
    /* une cloche à -40 dB garde des flancs larges : quelques dixièmes de dB cinq octaves plus loin */
    CHECK("B2 kill, mesure 30 Hz (5 octaves sous la bande)", run(e, 30, 24, 2, NULL), -0.4, 0.2);
    e = band(0, 1, 0, 120, 0.71); e.b[0].kill = 1;
    CHECK("B1 plateau kill (120 Hz), mesure 20 Hz", run(e, 20, 24, 2, NULL), KILL_DB, 2);
    CHECK("B1 plateau kill (120 Hz), mesure 5 kHz", run(e, 5000, 24, 2, NULL), 0, 0.1);
    e = EQ_DEFAULT; l = e; l.b[2].freq = 2000; l.b[2].kill = 1;
    CHECK("kill B3 enclenché en cours de lecture, 2 kHz", run2(e, &l, 2000, 24, 2, NULL, NULL), KILL_DB, 0.5);
    e = l; l.b[2].kill = 0;
    CHECK("kill B3 relâché en cours de lecture, 2 kHz", run2(e, &l, 2000, 24, 2, NULL, NULL), 0, 0.05);

    e = band(1, 0, 9, 1000, 1); e.b[1].byp = 1;
    CHECK("B2 en bypass (réglée à +9), mesure 1 kHz", run(e, 1000, 24, 2, NULL), 0, 0.01);
    e.b[1].kill = 1;
    CHECK("B2 en bypass et kill, mesure 1 kHz", run(e, 1000, 24, 2, NULL), 0, 0.01);
    e = band(0, 1, 9, 120, 0.71); e.b[2].gain = -6; e.b[2].freq = 3000; l = e; l.b[0].byp = 1;
    CHECK("bypass B1 en cours de lecture, 30 Hz", run2(e, &l, 30, 24, 2, NULL, NULL), 0, 0.05);
    CHECK("  B3 inchangée, 3 kHz", run2(e, &l, 3000, 24, 2, NULL, NULL), -6, 0.05);

    e = band(0, 1, 6, 120, 0.71); l = band(0, 0, 6, 120, 0.71);
    CHECK("B1 plateau -> cloche en cours de lecture, 30 Hz", run2(e, &l, 30, 24, 2, NULL, &fin), run(l, 30, 24, 2, NULL), 0.02);
    TRUE("  aucune valeur non finie pendant la transition", fin);
    e = band(3, 0, -6, 6000, 3); l = band(3, 1, -6, 6000, 0.71);
    CHECK("B4 cloche -> plateau en cours de lecture, 16 kHz", run2(e, &l, 16000, 24, 2, NULL, &fin), run(l, 16000, 24, 2, NULL), 0.02);

    e = EQ_DEFAULT; e.gain = -6;   CHECK("gain général -6, mesure 1 kHz", run(e, 1000, 24, 2, NULL), -6, 0.05);
    e = EQ_DEFAULT; e.b[0].gain = 12; e.b[1].kill = 1; e.bypass = 1;
    CHECK("bypass (réglages extrêmes et kill ignorés)", run(e, 40, 24, 2, &ex), 0, 0.01);
    TRUE("bypass 24 bits identique au bit près", ex);
    CHECK("bypass 16 bits (avec tramage), 1 kHz", run(e, 1000, 16, 2, NULL), 0, 0.001);
    /* gain général = gain de sortie (moteur 2.8) : appliqué en bypass, et le paramétrique désactivé */
    e.gain = -6;                   CHECK("gain général -6, paramétrique en bypass", run(e, 40, 24, 2, &ex), -6, 0.05);
    TRUE("  gain général en bypass : pas une copie au bit près", !ex);
    e = EQ_DEFAULT; e.eq_on = 0; e.gain = 4;
    CHECK("gain général +4, paramétrique désactivé", run(e, 1000, 24, 2, NULL), 4, 0.05);
    e.gain = 0; run(e, 1000, 24, 2, &ex);
    TRUE("  gain général à 0 dB, rien en service : au bit près", ex);
    e = EQ_DEFAULT; e.eq_on = 0; e.gain = -3; l = e; l.gain = 6;
    CHECK("gain général changé en cours de lecture (-3 -> +6)", run2(e, &l, 1000, 24, 2, NULL, &fin), 6, 0.05);
    TRUE("  aucune valeur non finie pendant la transition", fin);
    e = EQ_DEFAULT; e.gain = 3;    CHECK("mono 16 bits, gain +3", run(e, 1000, 16, 1, NULL), 3, 0.05);

    e = EQ_DEFAULT; e.in_gain = 6; CHECK("gain d'entrée +6, mesure 1 kHz", run(e, 1000, 24, 2, NULL), 6, 0.05);
    e.gain = -6;                   CHECK("gain d'entrée +6 et gain général -6", run(e, 1000, 24, 2, NULL), 0, 0.05);
    e = EQ_DEFAULT; e.in_gain = 6; e.bypass = 1;
    CHECK("gain d'entrée +6 en bypass : appliqué", run(e, 1000, 24, 2, &ex), 6, 0.05);
    TRUE("  bypass avec gain d'entrée : pas une copie au bit près", !ex);
    e = EQ_DEFAULT; l = e; l.in_gain = -12;
    CHECK("gain d'entrée -12 en cours de lecture", run2(e, &l, 1000, 24, 2, NULL, NULL), -12, 0.05);
    e = EQ_DEFAULT; e.in_gain = 6; e.bypass = 1; l = e; l.in_gain = 0;
    run2(e, &l, 1000, 24, 2, NULL, NULL);
    {   /* retour à 0 dB en bypass : de nouveau au bit près une fois la transition finie */
        dsp_t d; meters_t m; int32_t in[2 * 239]; int32_t out[2 * 239]; int n, i, same = 1;
        eq_sanitize(&e, 96000); dsp_init(&d, 96000, &e); memset(&m, 0, sizeof m); d.tgt = l;
        for (n = 0; n < 400; n++) {
            for (i = 0; i < 2 * 239; i++) in[i] = (int32_t)lrint(0.3 * sin(n * 239 + i) * 2147483647.0);
            process(&d, &m, in, 239, out);
        }
        for (i = 0; i < 239 * 2; i++) {
            if (out[i] != (int32_t)((uint32_t)in[i] & 0xFFFFFF00u)) same = 0;
        }
        TRUE("  gain d'entrée ramené à 0 en bypass : au bit près", same);
    }
    {   /* saturation : la carte (échantillon à pleine échelle) ou le gain qui fait dépasser */
        dsp_t d; meters_t m; int32_t in[2 * 64]; int32_t out[2 * 64]; int i;
        e = EQ_DEFAULT; e.in_gain = 12; eq_sanitize(&e, 96000); dsp_init(&d, 96000, &e); memset(&m, 0, sizeof m);
        for (i = 0; i < 128; i++) in[i] = (int32_t)lrint((i & 1 ? 0.1 : 0.5) * sin(i * 0.3) * 2147483647.0);
        process(&d, &m, in, 64, out);
        TRUE("  saturation d'entrée signalée (+12 dB sur 0,5 FS), pas sur 0,1 FS", m.in[0].clip && !m.in[1].clip);
    }

    /* ---- égaliseur graphique 10 bandes ---- */
    e = GEQ0; e.geq[5] = 6;  CHECK("10 bandes : 1 kHz +6, mesure 1 kHz", run(e, 1000, 24, 2, NULL), 6, 0.1);
                                   CHECK("10 bandes : 1 kHz +6, mesure 4 kHz (2 octaves)", run(e, 4000, 24, 2, NULL), 0.5, 0.5);
    e = GEQ0; e.geq[0] = -12; CHECK("10 bandes : 31 Hz -12, mesure 31,5 Hz", run(e, 31.5, 24, 2, NULL), -12, 0.2);
    e = GEQ0; e.geq[9] = 9;  CHECK("10 bandes : 16 kHz +9, mesure 16 kHz", run(e, 16000, 24, 2, NULL), 9, 0.1);
    e = GEQ0; for (i = 0; i < NG; i++) e.geq[i] = 3;
    CHECK("10 bandes toutes +3 : 1 kHz (bandes voisines cumulées)", run(e, 1000, 24, 2, NULL), 4.5, 1.5);
    /* les deux égaliseurs, ensemble ou séparément : paramétrique B2 -9 à 1 kHz, graphique +6 à 1 kHz, gain général -2
     * (gain de sortie : appliqué dans tous les cas) */
    e = band(1, 0, -9, 1000, 1); e.geq_on = 1; e.geq[5] = 6; e.gain = -2;
    e.bypass = 0; e.geq_bypass = 0; CHECK("les deux actifs : -9 + 6 - 2", run(e, 1000, 24, 2, NULL), -5, 0.1);
    e.bypass = 1; e.geq_bypass = 0; CHECK("paramétrique en bypass, 10 bandes actif : +6 - 2", run(e, 1000, 24, 2, NULL), 4, 0.1);
    e.bypass = 0; e.geq_bypass = 1; CHECK("paramétrique actif, 10 bandes en bypass : -9 - 2", run(e, 1000, 24, 2, NULL), -11, 0.1);
    e.bypass = 1; e.geq_bypass = 1; CHECK("les deux en bypass : gain général seul, -2", run(e, 1000, 24, 2, &ex), -2, 0.01);
    TRUE("  les deux en bypass, gain général -2 : pas au bit près", !ex);
    e.gain = 0;                     CHECK("les deux en bypass, gain général 0 : 0", run(e, 1000, 24, 2, &ex), 0, 0.01);
    TRUE("  les deux en bypass : identique au bit près", ex);
    e = GEQ0; e.bypass = 1;  run(e, 1000, 24, 2, &ex);
    TRUE("paramétrique en bypass, 10 bandes à plat : au bit près", ex);
    e = GEQ0; e.bypass = 1; e.geq[5] = 6; run(e, 1000, 24, 2, &ex);
    TRUE("paramétrique en bypass, 10 bandes actif : pas au bit près", !ex);
    e = GEQ0; e.geq[3] = 8; l = e; l.geq_bypass = 1;
    CHECK("10 bandes mis en bypass en cours de lecture, 250 Hz", run2(e, &l, 250, 24, 2, NULL, &fin), 0, 0.05);
    TRUE("  aucune valeur non finie", fin);
    e = l; l.geq_bypass = 0;
    CHECK("10 bandes remis en service en cours de lecture, 250 Hz", run2(e, &l, 250, 24, 2, NULL, &fin), 8, 0.1);
    e = GEQ0; l = e; l.geq[7] = -10;
    CHECK("bande 4 kHz tournée en cours de lecture", run2(e, &l, 4000, 24, 2, NULL, NULL), -10, 0.1);
    e = GEQ0; e.geq[5] = 6; CHECK("10 bandes en mono 16 bits", run(e, 1000, 16, 1, NULL), 6, 0.1);
    {   /* niveau par bande de la sortie : un sinus à 1 kHz (0,25 FS, -15 dBFS RMS) tombe dans la bande 1 kHz */
        dsp_t d; meters_t m; int32_t in[2 * 240]; int32_t out[2 * 240]; int n, j, best = 0; double lv[NG];
        e = GEQ0; eq_sanitize(&e, 96000); dsp_init(&d, 96000, &e); d.bands_on = 1;
        for (n = 0; n < 200; n++) {
            if (n == 100) memset(&m, 0, sizeof m);
            for (i = 0; i < 240; i++) in[2 * i] = in[2 * i + 1] = (int32_t)lrint(0.25 * sin(2 * M_PI * 1000 * (n * 240 + i) / 96000.0) * 2147483647.0);
            process(&d, &m, in, 240, out);
        }
        for (j = 0; j < NG; j++) { lv[j] = to_db(sqrt(m.band[j] / m.frames)); if (lv[j] > lv[best]) best = j; }
        printf("niveaux par bande (dBFS) :"); for (j = 0; j < NG; j++) printf(" %.0f", lv[j]); printf("\n");
        TRUE("  sinus 1 kHz : bande 1 kHz la plus forte, vers -15 dBFS", best == 5 && fabs(lv[5] + 15) < 0.5);
        TRUE("  bandes voisines au moins 10 dB plus bas, à 2 octaves 25 dB", lv[4] < lv[5] - 10 && lv[6] < lv[5] - 10
             && lv[3] < lv[5] - 25 && lv[7] < lv[5] - 25);
    }
    /* plugin « Égaliseur 10 bandes » désactivé (GEQ_ON=0) : réglages gardés, mais hors du son */
    e = EQ_DEFAULT; e.geq[5] = 6; CHECK("10 bandes réglé, plugin désactivé : neutre", run(e, 1000, 24, 2, NULL), 0, 0.01);
    e.bypass = 1; run(e, 1000, 24, 2, &ex);
    TRUE("  paramétrique en bypass, plugin désactivé : au bit près", ex);
    e = GEQ0; e.geq[3] = 8; l = e; l.geq_on = 0;
    CHECK("plugin désactivé en cours de lecture, 250 Hz", run2(e, &l, 250, 24, 2, NULL, &fin), 0, 0.05);
    TRUE("  aucune valeur non finie", fin);
    e = l; l.geq_on = 1;
    CHECK("plugin réactivé en cours de lecture, 250 Hz", run2(e, &l, 250, 24, 2, NULL, &fin), 8, 0.1);
    {   /* indicateurs des 4 bandes du paramétrique : B1 plateau 100 Hz (passe-bas), B2 400 Hz, B3 1 kHz, B4 plateau 8 kHz */
        dsp_t d; meters_t m; int32_t in[2 * 240]; int32_t out[2 * 240]; int n, j; double lv[NB];
        e = EQ_DEFAULT; e.b[2].freq = 1000; e.geq[5] = 6; eq_sanitize(&e, 96000); dsp_init(&d, 96000, &e); d.bands_on = 1;
        for (n = 0; n < 200; n++) {
            if (n == 100) memset(&m, 0, sizeof m);
            for (i = 0; i < 240; i++) in[2 * i] = in[2 * i + 1] = (int32_t)lrint(0.25 * sin(2 * M_PI * 1000 * (n * 240 + i) / 96000.0) * 2147483647.0);
            process(&d, &m, in, 240, out);
        }
        for (j = 0; j < NB; j++) lv[j] = to_db(sqrt(m.pband[j] / m.frames));
        printf("niveaux des bandes du paramétrique (dBFS) :"); for (j = 0; j < NB; j++) printf(" %.0f", lv[j]); printf("\n");
        TRUE("  sinus 1 kHz : bande B3 (1 kHz) vers -15 dBFS", fabs(lv[2] + 15) < 0.5);
        TRUE("  B2 (400 Hz) 10 dB plus bas, plateaux 100 Hz et 8 kHz 25 dB", lv[1] < lv[2] - 10 && lv[0] < lv[2] - 25 && lv[3] < lv[2] - 25);
        ex = 1; for (j = 0; j < NG; j++) ex &= m.band[j] == 0;
        TRUE("  10 bandes hors service : ses niveaux ne sont pas calculés", ex);
        e = band(3, 1, 0, 8000, 0.71); e.b[3].kill = 1; eq_sanitize(&e, 96000); d.tgt = e;
        memset(&m, 0, sizeof m);
        for (n = 0; n < 100; n++) {
            for (i = 0; i < 240; i++) in[2 * i] = in[2 * i + 1] = (int32_t)lrint(0.25 * sin(2 * M_PI * 12000 * (n * 240 + i) / 96000.0) * 2147483647.0);
            if (n == 50) memset(&m, 0, sizeof m);
            process(&d, &m, in, 240, out);
        }
        lv[3] = to_db(sqrt(m.pband[3] / m.frames));
        printf("B4 coupée (kill), sinus 12 kHz : %.0f dBFS\n", lv[3]);
        TRUE("  B4 coupée : son indicateur baisse d'au moins 25 dB", lv[3] < -15 - 25);
    }
    e = GEQ0; e.geq[2] = 30; e.geq[4] = -30; e.geq[9] = 6; e.geq_bypass = 5; eq_sanitize(&e, 32000);
    TRUE("10 bandes : bornes ±12, bande 16 kHz neutre à 32 kHz", e.geq[2] == 12 && e.geq[4] == -12 && e.geq[9] == 0 && e.geq_bypass == 1);

    {   /* filtre résonant : réponse mesurée = réponse théorique, pour chaque type, pente et résonance */
        static const double fr[] = { 50, 250, 700, 1000, 1400, 4000, 15000 };
        static const char *tn[] = { "passe-bas", "passe-haut", "passe-bande" };
        double worst = 0; char name[96];
        int t, sl, r, j, all = 1;
        for (t = 0; t < 3; t++)
            for (sl = 0; sl < 2; sl++)
                for (r = 0; r <= 100; r += 50)
                    for (j = 0; j < 7; j++) {
                        eq_t f = flt(t, sl, 1000, r, -24);      /* -24 dB : la bosse (+21,6 dB) ne sature pas */
                        double want = flt_theory(&f, fr[j], 96000), got;
                        if (want < -100) continue;              /* sous le bruit d'arrondi 24 bits */
                        got = run(f, fr[j], 24, 2, NULL);
                        if (fabs(got - want) > fabs(worst)) worst = got - want;
                        if (fabs(got - want) > (want < -70 ? 1.0 : 0.05)) {
                            snprintf(name, sizeof name, "  %s %d dB, résonance %d %%, %.0f Hz", tn[t], sl ? 24 : 12, r, fr[j]);
                            CHECK(name, got, want, 0.05);
                            all = 0;
                        }
                    }
        printf("filtre résonant : 3 types x 2 pentes x 3 résonances x 7 fréquences, plus grand écart à la théorie %.3f dB\n", worst);
        TRUE("filtre résonant : réponse conforme à la théorie (±0,05 dB)", all);
    }
    e = flt(FLT_LP, 0, 1000, 0, 0);
    CHECK("filtre passe-bas 12 dB 1 kHz, résonance 0 : -3 dB à 1 kHz", run(e, 1000, 24, 2, NULL), -3.01, 0.05);
    CHECK("  une octave plus haut (2 kHz)", run(e, 2000, 24, 2, NULL), -12.3, 0.2);
    e = flt(FLT_LP, 1, 1000, 0, 0);
    CHECK("filtre passe-bas 24 dB 1 kHz, résonance 0 : -3 dB à 1 kHz", run(e, 1000, 24, 2, NULL), -3.01, 0.05);
    CHECK("  4 kHz : -48 dB (24 dB par octave)", run(e, 4000, 24, 2, NULL), -48.2, 0.5);
    e = flt(FLT_HP, 0, 1000, 100, -24);
    CHECK("filtre passe-haut 12 dB, résonance 100 % (Q 12) : bosse à 1 kHz", run(e, 1000, 24, 2, NULL), 20 * log10(12.0) - 24, 0.1);
    e = flt(FLT_BP, 0, 1000, 60, 0);
    CHECK("filtre passe-bande 1 kHz : 0 dB au centre", run(e, 1000, 24, 2, NULL), 0, 0.05);
    e = flt(FLT_LP, 0, 1000, 25, 6);
    CHECK("gain du filtre +6 dB (100 Hz)", run(e, 100, 24, 2, NULL), 6 + flt_theory(&(eq_t){ .flt_type = FLT_LP, .flt_freq = 1000, .flt_res = 25 }, 100, 96000), 0.05);
    e = flt(FLT_LP, 0, 500, 50, 0); e.flt_bypass = 1; run(e, 2000, 24, 2, &ex);
    TRUE("filtre en bypass : au bit près", ex);
    e.flt_bypass = 0; e.flt_on = 0; run(e, 2000, 24, 2, &ex);
    TRUE("filtre réglé, plugin désactivé : au bit près", ex);
    e.flt_on = 1; run(e, 2000, 24, 2, &ex);
    TRUE("filtre en service : pas au bit près", !ex);
    e = flt(FLT_LP, 0, 1000, 0, 0); l = e; l.flt_type = FLT_HP;
    CHECK("passe-bas -> passe-haut en cours de lecture (100 Hz)", run2(e, &l, 100, 24, 2, NULL, &fin), flt_theory(&l, 100, 96000), 0.1);
    TRUE("  aucune valeur non finie", fin);
    e = flt(FLT_HP, 0, 200, 30, 0); l = e; l.flt_slope = 1;
    CHECK("pente 12 -> 24 dB en cours de lecture (100 Hz)", run2(e, &l, 100, 24, 2, NULL, NULL), flt_theory(&l, 100, 96000), 0.1);
    e = flt(FLT_LP, 0, 300, 40, 0); l = e; l.flt_bypass = 1;
    CHECK("filtre mis en bypass en cours de lecture (2 kHz)", run2(e, &l, 2000, 24, 2, NULL, NULL), 0, 0.01);
    e = l; l.flt_bypass = 0;
    CHECK("filtre remis en service en cours de lecture (2 kHz)", run2(e, &l, 2000, 24, 2, NULL, NULL), flt_theory(&l, 2000, 96000), 0.1);
    e = flt(FLT_LP, 0, 200, 0, 0); l = e; l.flt_freq = 5000;
    CHECK("fréquence tournée en cours de lecture (1 kHz)", run2(e, &l, 1000, 24, 2, NULL, NULL), flt_theory(&l, 1000, 96000), 0.05);
    {   /* balayage rapide (bouton MIDI tourné vite) à résonance maximale : stable, sans saut d'un échantillon à l'autre
         * plus grand que celui du signal filtré */
        dsp_t d; meters_t m; int32_t in[2 * 240], out[2 * 240]; int n, ok = 1, prev = 0; double peak = 0, jump = 0;
        e = flt(FLT_LP, 1, 1000, 100, -24); eq_sanitize(&e, 96000); dsp_init(&d, 96000, &e); memset(&m, 0, sizeof m);
        for (n = 0; n < 800; n++) {
            eq_t t = e;
            t.flt_freq = 20 * pow(1000, 0.5 + 0.5 * sin(n * 0.21));   /* 20 Hz à 20 kHz, aller-retour en 0,07 s */
            t.flt_res = n % 50 < 25 ? 100 : 0;
            t.flt_type = n % 200 < 100 ? FLT_LP : FLT_BP;
            eq_sanitize(&t, 96000); d.tgt = t;
            for (i = 0; i < 240; i++) {
                double x = 0.2 * sin(2 * M_PI * 440 * (n * 240 + i) / 96000.0) + 0.05 * ((rand() % 2001) / 1000.0 - 1);
                in[2 * i] = in[2 * i + 1] = (int32_t)lrint(x * 2147483647.0);
            }
            process(&d, &m, in, 240, out);
            for (i = 0; i < 240; i++) {
                double y = (out[2 * i] >> 8) / 8388608.0;
                if (!isfinite(d.fu[0].st[0][0].s1) || !isfinite(d.fu[0].st[0][1].s2)) ok = 0;
                peak = fmax(peak, fabs(y));
                jump = fmax(jump, fabs(y - prev / 8388608.0));
                prev = out[2 * i] >> 8;
            }
        }
        printf("balayage rapide : crête %.3f, plus grand saut entre deux échantillons %.3f\n", peak, jump);
        TRUE("filtre balayé vite, résonance 0 à 100 %, types changés : stable", ok && peak < 0.9);
    }
    /* plugin « Égaliseur paramétrique » désactivé (EQ_ON=0) : réglages gardés, mais hors du son */
    e = band(1, 0, 9, 1000, 1); e.eq_on = 0;
    CHECK("paramétrique réglé, plugin désactivé : neutre", run(e, 1000, 24, 2, &ex), 0, 0.001);
    TRUE("  au bit près", ex);
    e.eq_on = 1;
    CHECK("paramétrique réglé, plugin activé : +9 dB", run(e, 1000, 24, 2, NULL), 9, 0.05);
    l = e; l.eq_on = 0;
    CHECK("plugin désactivé en cours de lecture (1 kHz)", run2(e, &l, 1000, 24, 2, NULL, &fin), 0, 0.01);
    TRUE("  aucune valeur non finie", fin);
    e = flt(7, 3, 1e9, 150, 50); eq_sanitize(&e, 44100);
    TRUE("filtre : bornes (type, pente, 0,45 x fs, résonance 100 %, gain +12)", e.flt_type == FLT_LP && e.flt_slope == 1
         && fabs(e.flt_freq - 19845) < 0.01 && e.flt_res == 100 && e.flt_gain == 12);
    e = flt(FLT_BP, 0, 1, -5, -50); eq_sanitize(&e, 96000);
    TRUE("filtre : bornes basses (20 Hz, 0 %, -24 dB)", e.flt_type == FLT_BP && e.flt_freq == 20 && e.flt_res == 0 && e.flt_gain == -24);

    e = EQ_DEFAULT; e.b[0].freq = 1; e.b[3].freq = 1e9; e.b[1].q = -5; e.b[3].q = 5; e.gain = 99;
    e.b[1].shelf = 1; e.b[2].kill = 7;
    eq_sanitize(&e, 96000);
    printf("bornes : B1 %.0f Hz, B4 %.0f Hz (Q %.1f), B2 Q %.1f, gain %+.0f dB\n", e.b[0].freq, e.b[3].freq, e.b[3].q, e.b[1].q, e.gain);
    TRUE("bornes respectées", e.b[0].freq == 20 && e.b[3].freq == 20000 && e.b[3].q == 2 && e.b[1].q == 0.3
         && e.gain == 12 && e.b[1].shelf == 0 && e.b[2].kill == 1);
    e = EQ_DEFAULT; e.in_gain = 40; eq_sanitize(&e, 96000); l = EQ_DEFAULT; l.in_gain = -40; eq_sanitize(&l, 96000);
    TRUE("gain d'entrée borné à -24 / +12 dB", e.in_gain == 12 && l.in_gain == -24);
    e = EQ_DEFAULT; e.b[3].freq = 30000; eq_sanitize(&e, 44100);
    TRUE("B4 limitée à 0,45 x fs (44,1 kHz)", fabs(e.b[3].freq - 19845) < 0.01);

    {   /* lecture du fichier de réglage */
        const char *p = "/tmp/test_audiopitx_eq";
        FILE *f = fopen(p, "w");
        fputs("# test\nEQ_BYPASS=0\nEQ_GAIN=-3\nEQ_B2_GAIN=4.5\nEQ_B2_FREQ=750\nEQ_B2_Q=2.5\nEQ_B3_KILL=1\n"
              "EQ_B4_SHELF=0\nEQ_B4_BYPASS=1\nEQ_B9_GAIN=5\nEQ_LOW_GAIN=9\nIN_GAIN=7.5\n"
              "GEQ_ON=1\nGEQ_BYPASS=1\nGEQ_1=-4\nGEQ_10=2.5\nGEQ_11=9\nGEQ_0=9\nGEQ_3X=9\n"
              "FLT_ON=1\nFLT_BYPASS=0\nFLT_TYPE=2\nFLT_SLOPE=1\nFLT_FREQ=350\nFLT_RES=62.5\nFLT_GAIN=-4.5\nEQ_ON=0\n", f);
        fclose(f);
        eq_load(p, &e);
        unlink(p);
        TRUE("lecture du fichier (clés inconnues ignorées)", e.gain == -3 && e.b[1].gain == 4.5 && e.b[1].freq == 750
             && e.b[1].q == 2.5 && e.b[2].kill == 1 && e.b[3].shelf == 0 && e.b[3].byp == 1 && e.b[2].byp == 0
             && e.b[0].gain == 0 && e.b[0].shelf == 1 && e.in_gain == 7.5);
        TRUE("lecture du 10 bandes (GEQ_11, GEQ_0, GEQ_3X ignorées)", e.geq_on == 1 && e.geq_bypass == 1 && e.geq[0] == -4 && e.geq[9] == 2.5
             && e.geq[1] == 0 && e.geq[2] == 0);
        TRUE("lecture du filtre résonant", e.flt_on == 1 && e.flt_bypass == 0 && e.flt_type == FLT_BP && e.flt_slope == 1
             && e.flt_freq == 350 && e.flt_res == 62.5 && e.flt_gain == -4.5 && e.eq_on == 0);
    }
    {   /* démarrage sans aucun fichier de réglage : valeurs par défaut, jamais de valeurs indéterminées */
        eqwatch_t w; const char *src = "?"; int ok = 1, i;
        memset(&w, 0, sizeof w); w.which = -1;
        memset(&e, 0x7f, sizeof e);
        eq_poll(&w, "/inexistant/eq-live", "/inexistant/eq-saved", 96000, &e, &src);
        ok = e.bypass == 0 && e.gain == 0 && e.in_gain == 0 && e.geq_bypass == 0 && e.geq_on == 0 && !strcmp(src, "default")
            && e.flt_on == 0 && e.flt_bypass == 1 && e.flt_type == FLT_LP && e.flt_slope == 0 && e.flt_freq == 1000
            && e.flt_res == 25 && e.flt_gain == 0 && e.eq_on == 1;
        for (i = 0; i < NG; i++) ok &= e.geq[i] == 0;
        for (i = 0; i < NB; i++)
            ok &= e.b[i].shelf == EQ_DEFAULT.b[i].shelf && e.b[i].kill == 0 && e.b[i].byp == 0 && e.b[i].gain == 0
                && e.b[i].freq == EQ_DEFAULT.b[i].freq && e.b[i].q == EQ_DEFAULT.b[i].q;
        TRUE("sans fichier de réglage : valeurs par défaut", ok);
    }
    {   /* trame I2S décalée : détection et correction */
        double t; int after;
        t = lr_run(LR_MUSIC, 1, 60, &after, NULL);
        TRUE("trame décalée (musique stéréo) : corrigée en moins de 10 s", t > 0 && t < 10);
        TRUE("  sortie ensuite identique à la source (droite et gauche remises)", after);
        t = lr_run(LR_MUSIC, 0, 60, &after, NULL);
        TRUE("trame juste (musique stéréo) : aucune correction", t < 0 && after);
        t = lr_run(LR_ANTI, 1, 60, NULL, NULL);
        TRUE("trame décalée, voies en opposition de phase : corrigée", t > 0 && t < 10);
        t = lr_run(LR_HALF, 0, 120, NULL, NULL);
        TRUE("vrai retard d'un demi-échantillon : aucune correction", t < 0);
        t = lr_run(LR_UNCORR, 1, 60, NULL, NULL);
        TRUE("voies sans rapport : aucune correction", t < 0);
        t = lr_run(LR_LEFT, 1, 60, NULL, NULL);
        TRUE("une seule voie : aucune correction", t < 0);
        t = lr_run(LR_SINE, 0, 60, NULL, NULL);
        TRUE("sinus 1 kHz, trame juste : aucune correction", t < 0);
        t = lr_run(LR_XTALK20, 0, 60, NULL, NULL);
        TRUE("20 kHz à droite seule, diaphonie à −70 dB en retard d'un échantillon : aucune correction", t < 0);
        t = lr_run(LR_XTALK12, 0, 60, NULL, NULL);
        TRUE("12,5 kHz à droite seule, de même : aucune correction", t < 0);
        {   /* correction en service puis trame redevenue juste (réouverture non vue) : correction arrêtée */
            int sw = 0;
            lr_run(LR_MUSIC, 2, 90, NULL, &sw);
            TRUE("trame décalée puis juste : correction mise puis retirée", sw == 2);
            lr_run(LR_MUSIC, 3, 130, NULL, &sw);
            TRUE("correction retirée : plus remise tant que la capture reste ouverte", sw == 2);
        }
        t = lr_run(LR_WIDE, 0, 60, &after, NULL);
        TRUE("musique à image large, gauche un échantillon en retard : aucune correction", t < 0 && after);
        t = lr_run(LR_TONES, 1, 30, &after, NULL);
        TRUE("trame décalée (accord de 40 sons) : corrigée", t > 0 && t < 10 && after);
        t = lr_run(LR_OLD, 0, 30, &after, NULL);
        TRUE("vieil enregistrement numérique, 11,3 µs entre les voies : aucune correction", t < 0 && after);
        {
            int sw = 0;
            lr_run(LR_OLD, 1, 30, NULL, &sw);
            TRUE("  le même, trame décalée : pas de va-et-vient", sw <= 1);
        }
    }
    TRUE("flux commun : octet de poids faible toujours nul (24 bits utiles)", low_fails == 0);
    {   /* conversion des protocoles : 24 bits au bit près ; 16 bits : au bit près si le son y tient ; mono = moyenne */
        int32_t s32[4] = { 0x12345600, (int32_t)0xFEDCBA00, 0x7FFFFF00, (int32_t)0x80000000 };
        const int32_t s16[4] = { 0x12340000, (int32_t)0xFEDC0000, 0x7FFF0000, (int32_t)0x80000000 };
        uint8_t o[12];
        size_t n24 = bus_to_pcm(s32, 2, 2, 24, o, &test_dither);
        TRUE("conversion 24 bits stéréo", n24 == 12 && o[0] == 0x56 && o[1] == 0x34 && o[2] == 0x12 && o[3] == 0xBA
             && o[4] == 0xDC && o[5] == 0xFE && o[6] == 0xFF && o[8] == 0x7F && o[9] == 0x00 && o[11] == 0x80);
        TRUE("conversion 16 bits stéréo d'un son de 16 bits", bus_to_pcm(s16, 2, 2, 16, o, &test_dither) == 8 && o[0] == 0x34 && o[1] == 0x12
             && o[2] == 0xDC && o[3] == 0xFE && o[4] == 0xFF && o[5] == 0x7F && o[6] == 0x00 && o[7] == 0x80);
        s32[0] = 0x40000000; s32[1] = (int32_t)0xC0000000; s32[2] = 0x7FFF0000; s32[3] = 0x7FFF0000;
        TRUE("conversion mono (moyenne, sans débordement)", bus_to_pcm(s32, 2, 1, 16, o, &test_dither) == 4 && o[0] == 0 && o[1] == 0
             && o[2] == 0xFF && o[3] == 0x7F);
    }
    {   /* cartes son USB : 24 bits sur 3 octets, petit-boutiste, signe porté par le 3e octet */
        const uint8_t in[12] = { 0x56, 0x34, 0x12, 0xBA, 0xDC, 0xFE, 0xFF, 0xFF, 0x7F, 0x00, 0x00, 0x80 };
        int32_t got[4];
        to_s32(in, got, 4, SND_PCM_FORMAT_S24_3LE);
        TRUE("lecture S24_3LE (cartes USB)", got[0] == 0x12345600 && got[1] == (int32_t)0xFEDCBA00
             && got[2] == 0x7FFFFF00 && got[3] == (int32_t)0x80000000);
    }
    fx_tests();
    dly_tests();
    flt2_sir_tests();
    chp_tests();
    synth_tests();
    eq_tests();
    dither_tests();
    lim_tests();
    mix_tests();
    {   /* filet : un état de filtre devenu non fini (NaN) ne passe jamais dans le flux, et il est signalé */
        dsp_t d; meters_t m; eq_t e = EQ_DEFAULT; int32_t in[2 * 64], out[2 * 64]; int i, zero = 1, fin = 1;
        e.eq_on = 1; e.bypass = 0; e.b[1].gain = 6;
        eq_sanitize(&e, 96000); dsp_init(&d, 96000, &e); memset(&m, 0, sizeof m);
        for (i = 0; i < 2 * 64; i++) in[i] = 0x10000000;
        process(&d, &m, in, 64, out);
        TRUE("filet : pas de remise à zéro sans raison", !d.blown);
        d.st[0][1].z1 = NAN;
        process(&d, &m, in, 64, out);
        for (i = 0; i < 64; i++) { zero &= out[2 * i] == 0; fin &= isfinite(m.out[0].sum) && isfinite(m.out[0].peak); }
        TRUE("filet : NaN dans un filtre -> silence sur la voie, signalé", d.blown && zero && fin);
        TRUE("filet : l'autre voie reste juste", out[1] != 0);
        e = d.tgt; dsp_init(&d, 96000, &e); memset(&m, 0, sizeof m);   /* comme le moteur (mémoire libérée) */
        process(&d, &m, in, 64, out);
        TRUE("filet : après remise à zéro, son revenu", !d.blown && out[2 * 63] != 0);
    }
    printf("\n%s\n", fails ? "*** ÉCHECS ***" : "Tous les tests passent.");
    return fails != 0;
}
