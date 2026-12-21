/* Tests du traitement de audiopitx-emitter (gain d'entrée, égaliseur 4 bandes, kill, bypass par bande, gain, bypass), sans carte son :
 *   gcc -O2 -o test_dsp emitter/test_dsp.c -lasound -lm && ./test_dsp */
#define main emitter_main
#include "audiopitx_emitter.c"   /* teste les fonctions internes de l'émetteur */
#undef main

/* Sinus de fréquence f pendant 1 s ; renvoie le gain mesuré (dB) sur la seconde moitié.
 * Si later != NULL, le réglage passe à *later au quart du temps (transition en cours de lecture). */
static double run2(eq_t e, const eq_t *later, double f, int bits, int out_ch, int *exact_ok, int *finite_ok)
{
    dsp_t d; meters_t m; const double fs = 96000; int fpp = 239;
    int total = (int)(fs * 1.0), i, n, ok = 1, fin = 1; double acc = 0; long cnt = 0;
    int32_t in[2 * 256]; uint8_t out[256 * 6];
    eq_sanitize(&e, fs); dsp_init(&d, fs, &e); memset(&m, 0, sizeof m);
    for (n = 0; n < total; n += fpp) {
        if (later && n >= total / 4 && n < total / 4 + fpp) { eq_t l = *later; eq_sanitize(&l, fs); d.tgt = l; }
        for (i = 0; i < fpp; i++) {
            double s = 0.25 * sin(2 * M_PI * f * (n + i) / fs);
            in[2 * i] = in[2 * i + 1] = (int32_t)lrint(s * 2147483647.0);
        }
        process(&d, &m, in, fpp, out, out_ch, bits);
        for (i = 0; i < NB; i++) if (!isfinite(d.st[0][i].z1) || !isfinite(d.st[0][i].z2)) fin = 0;
        for (i = 0; i < fpp; i++) {
            int32_t v; uint8_t *p = out + i * (bits / 8) * out_ch;
            if (bits == 24) v = (int32_t)((uint32_t)(p[0] | p[1] << 8 | p[2] << 16) << 8) >> 8;
            else v = (int16_t)(p[0] | p[1] << 8);
            if (exact_ok && v != (bits == 24 ? in[2 * i] >> 8 : in[2 * i] >> 16)) ok = 0;
            if (n > total / 2) { double y = v / (bits == 24 ? 8388608.0 : 32768.0); acc += y * y; cnt++; }
        }
    }
    if (exact_ok) *exact_ok = ok;
    if (finite_ok) *finite_ok = fin;
    return 20 * log10(fmax(sqrt(acc / cnt), 1e-9) / (0.25 / M_SQRT2));
}
static double run(eq_t e, double f, int bits, int out_ch, int *exact_ok) { return run2(e, NULL, f, bits, out_ch, exact_ok, NULL); }

static int fails;
#define CHECK(name, got, want, tol) do { double g_ = (got); int ok_ = fabs(g_ - (want)) <= (tol); \
    printf("%-50s %+7.2f dB (attendu %+6.2f) %s\n", name, g_, (double)(want), ok_ ? "OK" : "ÉCHEC"); fails += !ok_; } while (0)
#define TRUE(name, cond) do { int ok_ = (cond); printf("%-50s %s\n", name, ok_ ? "OK" : "ÉCHEC"); fails += !ok_; } while (0)

static eq_t band(int i, int shelf, double g, double f, double q)
{
    eq_t e = EQ_DEFAULT;
    e.b[i].shelf = shelf; e.b[i].gain = g; e.b[i].freq = f; e.b[i].q = q;
    return e;
}

int main(void)
{
    int ex, fin;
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
        dsp_t d; meters_t m; int32_t in[2 * 239]; uint8_t out[239 * 6]; int n, i, same = 1;
        eq_sanitize(&e, 96000); dsp_init(&d, 96000, &e); memset(&m, 0, sizeof m); d.tgt = l;
        for (n = 0; n < 400; n++) {
            for (i = 0; i < 2 * 239; i++) in[i] = (int32_t)lrint(0.3 * sin(n * 239 + i) * 2147483647.0);
            process(&d, &m, in, 239, out, 2, 24);
        }
        for (i = 0; i < 239 * 2; i++) {
            int32_t v = (int32_t)((uint32_t)(out[3 * i] | out[3 * i + 1] << 8 | out[3 * i + 2] << 16) << 8) >> 8;
            if (v != in[i] >> 8) same = 0;
        }
        TRUE("  gain d'entrée ramené à 0 en bypass : au bit près", same);
    }
    {   /* saturation : la carte (échantillon à pleine échelle) ou le gain qui fait dépasser */
        dsp_t d; meters_t m; int32_t in[2 * 64]; uint8_t out[64 * 6]; int i;
        e = EQ_DEFAULT; e.in_gain = 12; eq_sanitize(&e, 96000); dsp_init(&d, 96000, &e); memset(&m, 0, sizeof m);
        for (i = 0; i < 128; i++) in[i] = (int32_t)lrint((i & 1 ? 0.1 : 0.5) * sin(i * 0.3) * 2147483647.0);
        process(&d, &m, in, 64, out, 2, 24);
        TRUE("  saturation d'entrée signalée (+12 dB sur 0,5 FS), pas sur 0,1 FS", m.in[0].clip && !m.in[1].clip);
    }

    e = EQ_DEFAULT; e.b[0].freq = 1; e.b[3].freq = 1e9; e.b[1].q = -5; e.b[3].q = 5; e.gain = 99;
    e.b[1].shelf = 1; e.b[2].kill = 7;
    eq_sanitize(&e, 96000);
    printf("bornes : B1 %.0f Hz, B4 %.0f Hz (Q %.1f), B2 Q %.1f, gain %+.0f dB\n", e.b[0].freq, e.b[3].freq, e.b[3].q, e.b[1].q, e.gain);
    TRUE("bornes respectées", e.b[0].freq == 20 && e.b[3].freq == 20000 && e.b[3].q == 2 && e.b[1].q == 0.3
         && e.gain == 12 && e.b[1].shelf == 0 && e.b[2].kill == 1);
    e = EQ_DEFAULT; e.in_gain = 40; eq_sanitize(&e, 96000); l = EQ_DEFAULT; l.in_gain = -40; eq_sanitize(&l, 96000);
    TRUE("gain d'entrée borné à -12 / +24 dB", e.in_gain == 24 && l.in_gain == -12);
    e = EQ_DEFAULT; e.b[3].freq = 30000; eq_sanitize(&e, 44100);
    TRUE("B4 limitée à 0,45 x fs (44,1 kHz)", fabs(e.b[3].freq - 19845) < 0.01);

    {   /* lecture du fichier de réglage */
        const char *p = "/tmp/test_audiopitx_eq";
        FILE *f = fopen(p, "w");
        fputs("# test\nEQ_BYPASS=0\nEQ_GAIN=-3\nEQ_B2_GAIN=4.5\nEQ_B2_FREQ=750\nEQ_B2_Q=2.5\nEQ_B3_KILL=1\n"
              "EQ_B4_SHELF=0\nEQ_B4_BYPASS=1\nEQ_B9_GAIN=5\nEQ_LOW_GAIN=9\nIN_GAIN=7.5\n", f);
        fclose(f);
        eq_load(p, &e);
        unlink(p);
        TRUE("lecture du fichier (clés inconnues ignorées)", e.gain == -3 && e.b[1].gain == 4.5 && e.b[1].freq == 750
             && e.b[1].q == 2.5 && e.b[2].kill == 1 && e.b[3].shelf == 0 && e.b[3].byp == 1 && e.b[2].byp == 0
             && e.b[0].gain == 0 && e.b[0].shelf == 1 && e.in_gain == 7.5);
    }
    {   /* démarrage sans aucun fichier de réglage : valeurs par défaut, jamais de valeurs indéterminées */
        eqwatch_t w; const char *src = "?"; int ok = 1, i;
        memset(&w, 0, sizeof w); w.which = -1;
        memset(&e, 0x7f, sizeof e);
        eq_poll(&w, "/inexistant/eq-live", "/inexistant/eq-saved", 96000, &e, &src);
        ok = e.bypass == 0 && e.gain == 0 && e.in_gain == 0 && !strcmp(src, "default");
        for (i = 0; i < NB; i++)
            ok &= e.b[i].shelf == EQ_DEFAULT.b[i].shelf && e.b[i].kill == 0 && e.b[i].byp == 0 && e.b[i].gain == 0
                && e.b[i].freq == EQ_DEFAULT.b[i].freq && e.b[i].q == EQ_DEFAULT.b[i].q;
        TRUE("sans fichier de réglage : valeurs par défaut", ok);
    }
    printf("\n%s\n", fails ? "*** ÉCHECS ***" : "Tous les tests passent.");
    return fails != 0;
}
