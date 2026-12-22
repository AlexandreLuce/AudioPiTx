/* Tests du traitement de audiopitx-engine (gain d'entrée, égaliseur 4 bandes, kill, bypass par bande, gain, bypass,
 * égaliseur graphique 10 bandes, son bypass et son plugin, filtre résonant, niveaux par bande des deux égaliseurs, trame I2S
 * décalée, sortie 24 bits du flux commun et conversion des protocoles), sans carte son :
 *   gcc -O2 -o test_dsp engine/test_dsp.c -lasound -lm && ./test_dsp */
#define main engine_main
#include "audiopitx_engine.c"   /* teste les fonctions internes du moteur */
#undef main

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
        bus_to_pcm(out, fpp, out_ch, bits, pcm);   /* comme les protocoles (VBAN) */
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
 * (2, réalignement sans réouverture vue). Renvoie l'instant (s) de la première mise en service de la correction
 * (-1 : jamais) ; *after : après la correction (ou sans elle), la sortie est-elle exactement la source ? */
enum { LR_MUSIC, LR_ANTI, LR_HALF, LR_UNCORR, LR_LEFT, LR_SINE };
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
    double c = 0, c1 = 0, a = 0, b = 0;
    L = malloc((total + 2) * sizeof *L); R = malloc((total + 2) * sizeof *R);
    for (n = 0; n < total + 2; n++) {                /* source (gauche, droite) */
        double l, r;
        c1 = c; c = 0.97 * c + lr_noise();           /* bruit grave, comme une musique */
        a = 0.9 * a + lr_noise(); b = 0.9 * b + lr_noise();
        switch (kind) {
        case LR_ANTI:   l = c + 0.3 * a; r = -c + 0.3 * b; break;
        case LR_HALF:   l = c + 0.3 * a; r = 0.5 * (c + c1) + 0.3 * b; break;
        case LR_UNCORR: l = a; r = b; break;
        case LR_LEFT:   l = c + 0.3 * a; r = 0; break;
        case LR_SINE:   l = r = 3 * sin(2 * M_PI * 1000.0 * n / fs); break;
        default:        l = c + 0.3 * a; r = c + 0.3 * b;
        }
        L[n] = (int32_t)lrint(l * 0.03 * 2147483647.0); R[n] = (int32_t)lrint(r * 0.03 * 2147483647.0);
    }
    lr_init(&z, fs);
    for (n = 0; n + per <= total; n += per) {
        int s = slip == 1 || (slip == 2 && n < 45L * fs);
        for (i = 0; i < per; i++) {                  /* décalée : (droite n, gauche n+1) */
            buf[2 * i] = s ? R[n + i] : L[n + i];
            buf[2 * i + 1] = s ? L[n + i + 1] : R[n + i];
        }
        lr_process(&z, buf, per);
        if (z.fix && fix_at < 0) fix_at = n;
        if (slip == 0 || (slip == 1 && fix_at >= 0 && n > fix_at + fs / 10))
            for (i = 0; i < per; i++)
                if (buf[2 * i] != L[n + i] || buf[2 * i + 1] != R[n + i]) ok = 0;
    }
    if (after) *after = ok;
    if (switches) *switches = (int)z.switches;
    free(L); free(R);
    return fix_at < 0 ? -1.0 : (double)fix_at / fs;
}

int main(void)
{
    int ex, fin, i;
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
    e = EQ_DEFAULT; e.gain = -6; e.b[0].gain = 12; e.b[1].kill = 1; e.bypass = 1;
    CHECK("bypass (réglages extrêmes et kill ignorés)", run(e, 40, 24, 2, &ex), 0, 0.01);
    TRUE("bypass 24 bits identique au bit près", ex);
    run(e, 1000, 16, 2, &ex);
    TRUE("bypass 16 bits identique au bit près", ex);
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
    /* les deux égaliseurs, ensemble ou séparément : paramétrique B2 -9 à 1 kHz, graphique +6 à 1 kHz, gain général -2 */
    e = band(1, 0, -9, 1000, 1); e.geq_on = 1; e.geq[5] = 6; e.gain = -2;
    e.bypass = 0; e.geq_bypass = 0; CHECK("les deux actifs : -9 + 6 - 2", run(e, 1000, 24, 2, NULL), -5, 0.1);
    e.bypass = 1; e.geq_bypass = 0; CHECK("paramétrique en bypass, 10 bandes actif : +6", run(e, 1000, 24, 2, NULL), 6, 0.1);
    e.bypass = 0; e.geq_bypass = 1; CHECK("paramétrique actif, 10 bandes en bypass : -9 - 2", run(e, 1000, 24, 2, NULL), -11, 0.1);
    e.bypass = 1; e.geq_bypass = 1; CHECK("les deux en bypass : 0", run(e, 1000, 24, 2, &ex), 0, 0.01);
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
                if (!isfinite(d.fst[0][0].s1) || !isfinite(d.fst[0][1].s2)) ok = 0;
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
        {   /* correction en service puis trame redevenue juste (réouverture non vue) : correction arrêtée */
            int sw = 0;
            lr_run(LR_MUSIC, 2, 90, NULL, &sw);
            TRUE("trame décalée puis juste : correction mise puis retirée", sw == 2);
        }
    }
    TRUE("flux commun : octet de poids faible toujours nul (24 bits utiles)", low_fails == 0);
    {   /* conversion des protocoles : 24 et 16 bits = bits de poids fort ; mono = moyenne */
        int32_t s32[4] = { 0x12345600, (int32_t)0xFEDCBA00, 0x7FFFFF00, (int32_t)0x80000000 };
        uint8_t o[12];
        size_t n24 = bus_to_pcm(s32, 2, 2, 24, o);
        TRUE("conversion 24 bits stéréo", n24 == 12 && o[0] == 0x56 && o[1] == 0x34 && o[2] == 0x12 && o[3] == 0xBA
             && o[4] == 0xDC && o[5] == 0xFE && o[6] == 0xFF && o[8] == 0x7F && o[9] == 0x00 && o[11] == 0x80);
        TRUE("conversion 16 bits stéréo", bus_to_pcm(s32, 2, 2, 16, o) == 8 && o[0] == 0x34 && o[1] == 0x12
             && o[2] == 0xDC && o[3] == 0xFE && o[4] == 0xFF && o[5] == 0x7F && o[6] == 0x00 && o[7] == 0x80);
        s32[0] = 0x40000000; s32[1] = (int32_t)0xC0000000; s32[2] = 0x7FFFFF00; s32[3] = 0x7FFFFF00;
        TRUE("conversion mono (moyenne, sans débordement)", bus_to_pcm(s32, 2, 1, 16, o) == 4 && o[0] == 0 && o[1] == 0
             && o[2] == 0xFF && o[3] == 0x7F);
    }
    printf("\n%s\n", fails ? "*** ÉCHECS ***" : "Tous les tests passent.");
    return fails != 0;
}
