/* Tests du traitement de vban_send (égaliseur, gain, bypass), sans carte son :
 *   gcc -O2 -o test_dsp emitter/test_dsp.c -lasound -lm && ./test_dsp */
#define main vban_main
#include "vban_send.c"   /* teste les fonctions internes de l'émetteur */
#undef main

static double run(eq_t e, double f, int bits, int out_ch, int *exact_ok)
{
    dsp_t d; meters_t m; const double fs = 96000; int fpp = 239;
    int total = (int)(fs * 1.0), i, n, ok = 1; double acc = 0; long cnt = 0;
    int32_t in[2 * 256]; uint8_t out[256 * 6];
    eq_sanitize(&e, fs); dsp_init(&d, fs, &e); memset(&m, 0, sizeof m);
    for (n = 0; n < total; n += fpp) {
        for (i = 0; i < fpp; i++) {
            double s = 0.25 * sin(2 * M_PI * f * (n + i) / fs);
            in[2 * i] = in[2 * i + 1] = (int32_t)lrint(s * 2147483647.0);
        }
        process(&d, &m, in, fpp, out, out_ch, bits);
        for (i = 0; i < fpp; i++) {
            int32_t v; uint8_t *p = out + i * (bits / 8) * out_ch;
            if (bits == 24) v = (int32_t)((uint32_t)(p[0] | p[1] << 8 | p[2] << 16) << 8) >> 8;
            else v = (int16_t)(p[0] | p[1] << 8);
            if (exact_ok && v != (bits == 24 ? in[2 * i] >> 8 : in[2 * i] >> 16)) ok = 0;
            if (n > total / 2) { double y = v / (bits == 24 ? 8388608.0 : 32768.0); acc += y * y; cnt++; }
        }
    }
    if (exact_ok) *exact_ok = ok;
    return 20 * log10(sqrt(acc / cnt) / (0.25 / M_SQRT2));
}

#define CHECK(name, got, want, tol) do { double g_ = (got); int ok_ = fabs(g_ - (want)) <= (tol); \
    printf("%-46s %+7.2f dB (attendu %+6.2f) %s\n", name, g_, (double)(want), ok_ ? "OK" : "ÉCHEC"); fails += !ok_; } while (0)

int main(void)
{
    int fails = 0, ex;
    eq_t e = EQ_DEFAULT;
    CHECK("plat, 1 kHz", run(e, 1000, 24, 2, NULL), 0, 0.05);
    e = EQ_DEFAULT; e.low_gain = 6;   CHECK("graves +6 (120 Hz), mesure 30 Hz", run(e, 30, 24, 2, NULL), 6, 0.5);
    e = EQ_DEFAULT; e.low_gain = 6;   CHECK("graves +6 (120 Hz), mesure 5 kHz", run(e, 5000, 24, 2, NULL), 0, 0.1);
    e = EQ_DEFAULT; e.low_gain = 6;   CHECK("graves +6 (120 Hz), mesure 120 Hz (mi-pente)", run(e, 120, 24, 2, NULL), 3, 0.3);
    e = EQ_DEFAULT; e.mid_gain = -9;  CHECK("médiums -9 (1 kHz), mesure 1 kHz", run(e, 1000, 24, 2, NULL), -9, 0.1);
    e = EQ_DEFAULT; e.mid_gain = -9;  CHECK("médiums -9 (1 kHz), mesure 50 Hz", run(e, 50, 24, 2, NULL), 0, 0.3);
    e = EQ_DEFAULT; e.high_gain = 8;  CHECK("aigus +8 (8 kHz), mesure 20 kHz", run(e, 20000, 24, 2, NULL), 8, 0.6);
    e = EQ_DEFAULT; e.high_gain = 8;  CHECK("aigus +8 (8 kHz), mesure 200 Hz", run(e, 200, 24, 2, NULL), 0, 0.1);
    e = EQ_DEFAULT; e.gain = -6;      CHECK("gain général -6, mesure 1 kHz", run(e, 1000, 24, 2, NULL), -6, 0.05);
    e = EQ_DEFAULT; e.gain = -6; e.low_gain = 12; e.bypass = 1;
    CHECK("bypass (réglages extrêmes ignorés), 24 bits", run(e, 40, 24, 2, &ex), 0, 0.01);
    printf("%-46s %s\n", "bypass 24 bits identique au bit près", ex ? "OK" : "ÉCHEC"); fails += !ex;
    run(e, 1000, 16, 2, &ex);
    printf("%-46s %s\n", "bypass 16 bits identique au bit près", ex ? "OK" : "ÉCHEC"); fails += !ex;
    e = EQ_DEFAULT; e.gain = 3;       CHECK("mono 16 bits, gain +3", run(e, 1000, 16, 1, NULL), 3, 0.05);
    e = EQ_DEFAULT; e.low_freq = 1; e.high_freq = 1e9; e.mid_q = -5; e.gain = 99;
    eq_sanitize(&e, 96000);
    printf("bornes : grave %.0f Hz, aigu %.0f Hz, Q %.1f, gain %+.0f dB\n", e.low_freq, e.high_freq, e.mid_q, e.gain);
    {   /* démarrage sans aucun fichier de réglage : valeurs par défaut, jamais de valeurs indéterminées */
        eqwatch_t w; const char *src = "?"; int ok;
        memset(&w, 0, sizeof w); w.which = -1;
        memset(&e, 0x7f, sizeof e);
        eq_poll(&w, "/inexistant/eq-live", "/inexistant/eq-saved", 96000, &e, &src);
        ok = e.bypass == 0 && e.gain == 0 && e.low_gain == 0 && e.low_freq == 120 && e.mid_gain == 0
          && e.mid_freq == 1000 && e.mid_q == 0.9 && e.high_gain == 0 && e.high_freq == 8000 && !strcmp(src, "default");
        printf("%-46s %s\n", "sans fichier de réglage : valeurs par défaut", ok ? "OK" : "ÉCHEC"); fails += !ok;
    }
    printf("\n%s\n", fails ? "*** ÉCHECS ***" : "Tous les tests passent.");
    return fails != 0;
}
