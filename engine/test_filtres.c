/* Validation mathématique des filtres de audiopitx-engine, indépendante du moteur (sans carte son) :
 *   gcc -O2 -o test_filtres engine/test_filtres.c -pthread -lasound -lm && ./test_filtres       (FIN=1 : grilles plus serrées ;
 *   ONLY=146 : parties 1, 4 et 6 seulement)
 *
 * Rien ici ne reprend ses formules. La réponse attendue est celle du filtre analogique, écrite avec ses pôles et ses zéros en
 * nombres complexes ; celle du moteur est mesurée sur son code, vu comme une boîte noire : une trame calculée depuis chaque état
 * unité donne la matrice d'état, donc la fonction de transfert, les pôles et les zéros réels du filtre.
 * test_dsp vérifie que le moteur fait ce qui est prévu ; ce programme, que ce qui est prévu est juste, stable, et le reste. */
#define main engine_main
#include "audiopitx_engine.c"
#undef main
#include <complex.h>
#include <float.h>

typedef double complex cx;
static int fails, fine;
#define TRUE(name, ok) do { int o_ = !!(ok); fails += !o_; printf("%-78s %s\n", name, o_ ? "OK" : "ÉCHEC"); } while (0)

static const double RATES[] = { 44100, 48000, 88200, 96000, 192000 };
#define NRATES 5
static double dbl(double x) { return 20 * log10(fmax(x, 1e-300)); }
static uint32_t rs = 1;
static double rnd(double a, double b) { rs ^= rs << 13; rs ^= rs >> 17; rs ^= rs << 5; return a + (b - a) * (rs / 4294967296.0); }
static double rndlog(double a, double b) { return a * pow(b / a, rnd(0, 1)); }

/* ---------------------------------------------------------------- filtres analogiques, par leurs pôles et zéros */
typedef struct { cx z[2], p[2]; double g; int nz; } ana_t;            /* g * prod(s - z) / prod(s - p), s en fréquences réduites */

static void roots(double b, double c, cx r[2])                        /* s² + b s + c */
{
    cx d = csqrt((cx)(b * b - 4 * c));
    r[0] = (-b + (b > 0 ? -d : d)) / 2;                               /* sans soustraction de voisins */
    r[1] = cabs(r[0]) > 0 ? c / r[0] : 0;
}
/* Cloche : au centre, gain G et largeur réglée par Q, renforcement et atténuation symétriques. Plateau : racine de G au centre. */
static ana_t analog(int type, double db, double q)
{
    const double G = pow(10, db / 20), r = sqrt(G), rr = sqrt(r); ana_t h = { .g = 1, .nz = 2 };
    if (type == PEAK) { roots(r / q, 1, h.z); roots(1 / (r * q), 1, h.p); }
    if (type == LOWSHELF) { roots(rr / q, r, h.z); roots(1 / (rr * q), 1 / r, h.p); }
    if (type == HIGHSHELF) { roots(1 / (rr * q), 1 / r, h.z); roots(rr / q, r, h.p); h.g = G; }
    return h;
}
static cx ana_at(const ana_t *h, cx s)
{
    return h->g * (s - h->z[0]) * (s - h->z[1]) / ((s - h->p[0]) * (s - h->p[1]));
}

/* ---------------------------------------------------------------- filtre du moteur, vu de l'extérieur */
typedef struct { double a[2][2], b[2], c[2], d; } ss_t;               /* s' = A s + B x ; y = C s + D x */

static ss_t probe_bq(const coef_t *k)
{
    ss_t m; int j;
    for (j = 0; j < 3; j++) {
        bq_t l = { j == 0, j == 1 }, r = { 0, 0 }; double x = j == 2, v = 0;
        biquad_block2(k, &l, &r, &x, &v, 1);
        if (j < 2) { m.a[0][j] = l.z1; m.a[1][j] = l.z2; m.c[j] = x; } else { m.b[0] = l.z1; m.b[1] = l.z2; m.d = x; }
    }
    return m;
}
static ss_t probe_svf(const svf_t *k, int type)
{
    ss_t m; int j;
    for (j = 0; j < 3; j++) {
        svs_t l = { j == 0, j == 1 }, r = { 0, 0 }; double x = j == 2, v = 0;
        svf_block2(k, type, &l, &r, &x, &v, 1);
        if (j < 2) { m.a[0][j] = l.s1; m.a[1][j] = l.s2; m.c[j] = x; } else { m.b[0] = l.s1; m.b[1] = l.s2; m.d = x; }
    }
    return m;
}
static cx ss_at(const ss_t *m, cx z)                                  /* D + C (zI - A)^-1 B */
{
    const cx p = z - m->a[0][0], q = z - m->a[1][1], det = p * q - m->a[0][1] * m->a[1][0];
    return m->d + (m->c[0] * (q * m->b[0] + m->a[0][1] * m->b[1]) + m->c[1] * (m->a[1][0] * m->b[0] + p * m->b[1])) / det;
}
static void ss_poles(const ss_t *m, cx p[2])
{
    roots(-(m->a[0][0] + m->a[1][1]), m->a[0][0] * m->a[1][1] - m->a[0][1] * m->a[1][0], p);
}
static void ss_zeros(const ss_t *m, cx z[2])                          /* pôles du filtre inverse : A - B C / D */
{
    ss_t i = *m; int a, b;
    for (a = 0; a < 2; a++) for (b = 0; b < 2; b++) i.a[a][b] -= m->b[a] * m->c[b] / m->d;
    ss_poles(&i, z);
}
static double far2(const cx a[2], const cx b[2])                      /* écart entre deux paires, dans le meilleur ordre */
{
    return fmin(fmax(cabs(a[0] - b[0]), cabs(a[1] - b[1])), fmax(cabs(a[0] - b[1]), cabs(a[1] - b[0])));
}

/* ---------------------------------------------------------------- 1. égaliseurs, un filtre à la fois */
static void eq_single(void)
{
    static const char *const NAME[] = { "plateau grave", "cloche", "plateau aigu" };
    static const double DB[] = { -40, -12, -9, -6, -3, -1, -0.1, -0.01, 0.01, 0.1, 1, 3, 6, 9, 12 };
    const double fstep = fine ? 1.08 : 1.33, qstep = fine ? 1.2 : 1.6; const int NW = fine ? 400 : 90;
    int r, t, i; unsigned k; long n = 0, points = 0; char name[160];
    printf("\n--- égaliseurs : balayage, pôles et zéros de chaque filtre ---\n");
    for (r = 0; r < NRATES; r++)
        for (t = LOWSHELF; t <= HIGHSHELF; t++) {
            const double fs = RATES[r], fmaxi = t == LOWSHELF ? 2000 : fmin(20000, 0.45 * fs), qm = t == PEAK ? 5 : 2;   /* réglages permis */
            double worst = 0, wf = 0, wq = 0, wd = 0, wx = 0, w16 = 0, wkill = 0, margin = 1, zmargin = 1, dpole = 0, inv = 0, f, q; int lastf = 0, bad = 0;
            for (f = t == HIGHSHELF ? 1000 : 20; !lastf; f *= fstep) {
                int lastq = 0;
                if (f >= fmaxi) { f = fmaxi; lastf = 1; }
                for (q = 0.3; !lastq; q *= qstep) {
                    if (q >= qm) { q = qm; lastq = 1; }
                    for (k = 0; k < sizeof DB / sizeof DB[0]; k++) {
                        const coef_t c = design_eq(t, fs, f, DB[k], q), ci = design_eq(t, fs, f, -DB[k], q);
                        const ss_t m = probe_bq(&c), mi = probe_bq(&ci); const ana_t h = analog(t, DB[k], q); cx p[2], z[2], want[2];
                        const double w0 = 2 * M_PI * f / fs;
                        n++;
                        ss_poles(&m, p); ss_zeros(&m, z);
                        for (i = 0; i < 2; i++) { margin = fmin(margin, 1 - cabs(p[i])); zmargin = fmin(zmargin, 1 - cabs(z[i])); }
                        bad += !(cabs(p[0]) < 1 && cabs(p[1]) < 1 && cabs(z[0]) < 1 && cabs(z[1]) < 1);
                        /* renfort (atténuation pour le plateau aigu) : pôles analogiques transportés par z = exp(s T) */
                        if ((t == HIGHSHELF ? DB[k] < 0 : DB[k] > 0) && DB[k] != -40 && f >= fs / 500) {
                            for (i = 0; i < 2; i++) want[i] = cexp(h.p[i] * w0);
                            dpole = fmax(dpole, far2(p, want));
                        }
                        for (i = 0; i <= NW + 60; i++) {   /* 10 Hz à 20 kHz, puis serré autour de la fréquence réglée */
                            const double x = i <= NW ? 10 * pow(fmin(2000, 0.049 * fs), (double)i / NW) : f * pow(2, (i - NW - 30) / 30.0);
                            double got, err; cx e;
                            if (x > fmin(20000, 0.49 * fs)) continue;
                            e = cexp(I * 2 * M_PI * x / fs);
                            got = dbl(cabs(ss_at(&m, e))); points++;
                            err = fabs(got - dbl(cabs(ana_at(&h, I * x / f))));
                            if (DB[k] != -40) {
                                if (err > worst) { worst = err; wf = f; wq = q; wd = DB[k]; wx = x; }
                                if (x <= 16000) w16 = fmax(w16, err);
                                inv = fmax(inv, fabs(got + dbl(cabs(ss_at(&mi, e)))));
                            } else if (got - err > -30 || got > -30)
                                wkill = fmax(wkill, err);
                        }
                    }
                }
            }
            printf("%6.0f Hz, %-13s : écart %.3f dB au pire (%.0f Hz, Q %.2f, %+g dB, lu à %.0f Hz), %.3f dB sous 16 kHz ; kill : %.2f dB au-dessus de -30 dB ; marge des pôles %.1e, "
                   "des zéros %.1e ; pôles à %.0e de l'analogique ; inverse à %.0e dB\n", fs, NAME[t], worst, wf, wq, wd, wx, w16, wkill, margin, zmargin, dpole, inv);
            snprintf(name, sizeof name, "%.0f Hz, %s : courbe analogique, au plus %s dB", fs, NAME[t], fs > 50000 ? "0,04" : "0,6");
            TRUE(name, worst < (fs > 50000 ? 0.04 : 0.6));
            snprintf(name, sizeof name, "%.0f Hz, %s : pôles et zéros dans le cercle, à leur place", fs, NAME[t]);
            TRUE(name, !bad && margin > 1e-5 && zmargin > 1e-6 && dpole < 1e-6 && inv < 1e-6);
        }
    printf("%ld filtres, %ld points\n", n, points);
}

/* ---------------------------------------------------------------- 2. filtre résonant */
static void svf_single(void)
{
    static const char *const NAME[] = { "passe-bas", "passe-haut", "passe-bande", "réjecteur" };
    const double fstep = fine ? 1.02 : 1.3; const int NW = fine ? 900 : 100;
    int r, t, i, j, slope; char name[160]; double res;
    printf("\n--- filtre résonant : balayage, pôles ---\n");
    for (r = 0; r < NRATES; r++)
        for (t = 0; t < 4; t++) {
            const double fs = RATES[r]; double worst = 0, margin = 1, dpole = 0, f, bumpmax = 0; int last = 0, ty = t == 0 ? FLT_LP : t == 1 ? FLT_HP : t == 2 ? FLT_BP : FLT_NOTCH;
            for (f = 20; !last; f *= fstep) {
                if (f >= fmin(20000, 0.45 * fs)) { f = fmin(20000, 0.45 * fs); last = 1; }
                for (slope = 0; slope < 2; slope++)
                    for (res = 0; res <= 100; res += 12.5) {
                        double q[2], peak = 0; svf_t c[2]; ss_t m[2];
                        flt_q(ty == FLT_NOTCH ? FLT_BP : ty, slope, res, q);
                        for (j = 0; j <= slope; j++) {
                            cx p[2], want[2]; const double K = tan(M_PI * f / fs);
                            c[j] = svf_coef(fs, f, q[j]); m[j] = probe_svf(&c[j], ty);
                            ss_poles(&m[j], p);
                            roots(1 / q[j], 1, want);
                            for (i = 0; i < 2; i++) { want[i] = (1 + K * want[i]) / (1 - K * want[i]); margin = fmin(margin, 1 - cabs(p[i])); }
                            dpole = fmax(dpole, far2(p, want));
                        }
                        for (i = 0; i <= NW + 60; i++) {
                            const double x = i <= NW ? 10 * pow(0.0499 * fs, (double)i / NW) : f * pow(2, (i - NW - 30) / 60.0);
                            const cx s = I * tan(M_PI * x / fs) / tan(M_PI * f / fs), e = cexp(I * 2 * M_PI * x / fs); cx want = 1, got = 1;
                            if (x > 0.499 * fs) continue;
                            for (j = 0; j <= slope; j++) {
                                const cx d = s * s + s / q[j] + 1;
                                want *= (ty == FLT_LP ? 1 : ty == FLT_HP ? s * s : ty == FLT_BP ? s / q[j] : s * s + 1) / d;
                                got *= ss_at(&m[j], e);
                            }
                            worst = fmax(worst, cabs(got - want) / fmax(cabs(want), 1e-4));
                            peak = fmax(peak, cabs(got));
                        }
                        bumpmax = fmax(bumpmax, peak);
                    }
            }
            printf("%6.0f Hz, %-11s : écart relatif %.1e au pire (module et phase) ; marge des pôles %.1e, à %.0e de leur place ; bosse la plus haute %+.1f dB\n",
                   fs, NAME[t], worst, margin, dpole, dbl(bumpmax));
            snprintf(name, sizeof name, "%.0f Hz, %s : exact, stable", fs, NAME[t]);
            TRUE(name, worst < 1e-6 && margin > 1e-6 && dpole < 1e-9);
        }
}

/* ---------------------------------------------------------------- 3. indicateurs de bandes (simple précision) */
static void meters(void)
{
    static const double F[] = { 20, 21.3, 22.7, 25, 27.9, 31.5, 40, 63, 125, 1000, 16000 };
    static const int T[] = { BANDPASS, LOWPASS, HIGHPASS };
    static const char *const NAME[] = { "passe-bande", "passe-bas", "passe-haut" };
    int r, t; unsigned k; double worstall; char name[160];
    printf("\n--- indicateurs de bandes (float) ---\n");
    for (r = 0; r < NRATES; r++) {
        for (worstall = 0, t = 0; t < 3; t++) {
            const double fs = RATES[r]; double worst = 0, wf = 0, margin = 1;
            for (k = 0; k < sizeof F / sizeof F[0]; k++) {
                static float x[4096]; mcoef4_t c; mstate4_t s; double e[4] = { 0 }, ref = 0, got, want, w = 0; long i, len, warm; int j;
                const double q = T[t] == BANDPASS ? GEQ_Q : M_SQRT1_2, tone = T[t] == LOWPASS ? F[k] / 4 : T[t] == HIGHPASS ? fmin(F[k] * 4, 0.45 * fs) : F[k];
                const cx sc = I * tan(M_PI * tone / fs) / tan(M_PI * F[k] / fs), d = sc * sc + sc / q + 1; cx p[2];
                memset(&c, 0, sizeof c); memset(&s, 0, sizeof s);
                meter_set(&c, 0, design(T[t], fs, F[k], 0, q));
                roots(c.a1[0], c.a2[0], p);
                margin = fmin(margin, fmin(1 - cabs(p[0]), 1 - cabs(p[1])));
                warm = (long)(20 * q / F[k] * fs / 4096) + 1; len = (long)(fmax(20 / tone, 0.1) * fs / 4096) + 1;
                for (i = 0; i < warm + len; i++) {
                    for (j = 0; j < 4096; j++) { x[j] = (float)(0.25 * sin(w)); w = fmod(w + 2 * M_PI * tone / fs, 2 * M_PI); }
                    if (i == warm) { memset(e, 0, sizeof e); ref = 0; }
                    meter4(&c, &s, x, 4096, e);
                    for (j = 0; j < 4096; j++) ref += (double)x[j] * x[j];
                }
                want = cabs((T[t] == BANDPASS ? sc / q : T[t] == LOWPASS ? 1 : sc * sc) / d);
                got = 10 * log10(e[0] / ref) - 2 * dbl(want);         /* meter4 passe deux fois dans le filtre */
                if (fabs(got) > fabs(worst)) { worst = got; wf = F[k]; }
            }
            worstall = fmax(worstall, fabs(worst));
            printf("%6.0f Hz, %-11s : niveau lu à %+.3f dB près au pire (%.4g Hz) ; marge des pôles %.1e\n", fs, NAME[t], worst, wf, margin);
        }
        /* à 192 kHz, un filtre de 20 Hz est à la limite de la simple précision : l'arrondi, différent d'un processeur à l'autre, se voit */
        snprintf(name, sizeof name, "%.0f Hz : indicateurs à %.2f dB près (%s demandé)", RATES[r], worstall, RATES[r] > 150000 ? "2 dB" : "0,3 dB");
        TRUE(name, worstall < (RATES[r] > 150000 ? 2 : 0.3));
    }
}

/* ---------------------------------------------------------------- 4. cascades, par tout le moteur */
static dsp_t dsp;
static float *mem1, *mem2;
static void start(double fs, eq_t *e)
{
    free(mem1); free(mem2);
    eq_sanitize(e, fs); dsp_init(&dsp, fs, e);
    mem1 = dsp.fx.mem; mem2 = dsp.dly.mem;
}
static int32_t s24(double x) { return (int32_t)((uint32_t)(int32_t)lrint(clampd(x, -1, 0.9999998) * 8388608) << 8); }
static double pick(double a, double b) { return rnd(0, 1) < 0.5 ? a : b; }

/* Réglages au hasard de tous les filtres ; ends : seulement aux bornes permises. */
static eq_t random_eq(double fs, int ends, double gmax)
{
    static const double LO[] = { 20, 40, 200, 1000 }, HI[] = { 2000, 8000, 16000, 20000 }; eq_t e = EQ_DEFAULT; int i; (void)fs;
    e.eq_on = e.geq_on = e.flt_on = 1; e.bypass = e.geq_bypass = e.flt_bypass = e.flt2_bypass = 0;
    for (i = 0; i < NB; i++) {
        e.b[i].shelf = (i == 0 || i == 3) && rnd(0, 1) < 0.5;
        e.b[i].gain = ends ? pick(-gmax, gmax) : rnd(-gmax, gmax);
        e.b[i].freq = ends ? pick(LO[i], HI[i]) : rndlog(LO[i], HI[i]);
        e.b[i].q = ends ? pick(0.3, 5) : rndlog(0.3, 5);
        e.b[i].kill = ends && rnd(0, 1) < 0.2;
    }
    for (i = 0; i < NG; i++) e.geq[i] = ends ? pick(-gmax, gmax) : rnd(-gmax, gmax);
    e.flt_type = (int)rnd(0, 2.999); e.flt2_type = (int)rnd(0, 2.999);
    e.flt_slope = rnd(0, 1) < 0.5; e.flt2_slope = rnd(0, 1) < 0.5;
    e.flt_freq = ends ? pick(20, 20000) : rndlog(300, 20000); e.flt2_freq = ends ? pick(20, 20000) : rndlog(20, 300);
    e.flt_res = ends ? pick(0, 100) : rnd(0, 100); e.flt2_res = ends ? pick(0, 100) : rnd(0, 100);
    return e;
}

static void cascades(void)
{
    const int cases = fine ? 60 : 12; int c, i, j, ch; double worst = 0, wph = 0, wsum = 0, hi = 0; int quiet = 1, clip = 0, used = 0;
    printf("\n--- cascades : 14 bandes et 2 filtres résonants à la suite, réponse à une impulsion ---\n");
    for (c = 0; c < cases; c++) {
        const double fs = RATES[c % NRATES]; double amp = 0.01, top = 0; const long len = (long)(3 * fs) / 256 * 256; enum { NF = 24 };
        eq_t e = random_eq(fs, 0, 9); meters_t m; cx acc[2][NF], rot[NF], step[NF]; double fr[NF]; long n; double in0;
        if (e.flt_type == FLT_HP) e.flt_type = FLT_LP;                /* qu'il reste du son à mesurer */
        if (e.flt2_type == FLT_LP) e.flt2_type = FLT_HP;
        start(fs, &e); memset(&m, 0, sizeof m); memset(acc, 0, sizeof acc);
        for (n = 0; n < len / 10; n += 256) {                         /* à blanc : la plus forte impulsion possible, loin des arrondis à 24 bits */
            int32_t in[512] = { 0 }, out[512];
            if (n == 0) in[0] = s24(amp);
            process(&dsp, &m, in, 256, out);
            for (j = 0; j < 512; j += 2) top = fmax(top, fabs(out[j] / 2147483648.0));
        }
        amp = fmin(0.9, 0.9 * amp / top);
        start(fs, &e);
        in0 = (double)(s24(amp) >> 8) / 8388608;
        for (i = 0; i < NF; i++) { fr[i] = 25 * pow(0.45 * fs / 25, i / (NF - 1.0)); rot[i] = 1; step[i] = cexp(-I * 2 * M_PI * fr[i] / fs); }
        for (n = 0; n < len; n += 256) {
            int32_t in[512] = { 0 }, out[512];
            if (n == 0) { in[0] = s24(amp); in[1] = -in[0]; }
            process(&dsp, &m, in, 256, out);
            for (j = 0; j < 256; j++) {
                const double l = out[2 * j] / 2147483648.0, r = out[2 * j + 1] / 2147483648.0;
                if (fabs(l) > 0.95) clip = 1;
                if (l == 0 && r == 0) { for (i = 0; i < NF; i++) rot[i] *= step[i]; continue; }
                if (n > len - (long)(0.2 * fs)) quiet = 0;
                for (i = 0; i < NF; i++) { acc[0][i] += l * rot[i]; acc[1][i] += r * rot[i]; rot[i] *= step[i]; }
            }
        }
        for (i = 0; i < NF; i++) {
            const cx z = cexp(I * 2 * M_PI * fr[i] / fs); cx want = 1, ideal = 1; double q[2];
            for (j = 0; j < NB; j++) {
                const band_t *b = &e.b[j]; const int ty = !b->shelf ? PEAK : j == 0 ? LOWSHELF : HIGHSHELF;
                const coef_t k = design_eq(ty, fs, b->freq, b->gain, b->q); const ss_t s = probe_bq(&k); const ana_t h = analog(ty, b->gain, b->q);
                want *= ss_at(&s, z); ideal *= ana_at(&h, I * fr[i] / b->freq);
            }
            for (j = 0; j < NG; j++) {
                const coef_t k = design_eq(PEAK, fs, GEQ_F[j], e.geq[j], GEQ_Q); const ss_t s = probe_bq(&k); const ana_t h = analog(PEAK, e.geq[j], GEQ_Q);
                want *= ss_at(&s, z); ideal *= ana_at(&h, I * fr[i] / GEQ_F[j]);
            }
            for (j = 0; j < 2; j++) {
                const fset_t t = fset(&e, j); int k; flt_q(t.type, t.slope, t.res, q);
                for (k = 0; k <= t.slope; k++) { const svf_t v = svf_coef(fs, t.freq, q[k]); const ss_t s = probe_svf(&v, t.type); const cx g = ss_at(&s, z); want *= g; ideal *= g; }
            }
            hi = fmax(hi, dbl(cabs(want)));
            if (cabs(want) < 0.05) continue;                          /* sous -26 dB : l'arrondi à 24 bits domine */
            for (ch = 0; ch < 2; ch++) {
                const cx got = acc[ch][i] / (ch ? -in0 : in0);
                worst = fmax(worst, fabs(dbl(cabs(got / want)))); wph = fmax(wph, fabs(carg(got / want)) * 180 / M_PI);
            }
            if (fr[i] < 20000 && fs > 50000) wsum = fmax(wsum, fabs(dbl(cabs(want / ideal))));
            used++;
        }
    }
    printf("%d chaînes, %d points : écart au produit des filtres %.4f dB et %.3f degré au pire ; module contre les courbes analogiques %.3f dB "
           "(88,2 kHz et plus) ; gain le plus haut %+.1f dB\n", cases, used, worst, wph, wsum, hi);
    TRUE("la chaîne vaut le produit de ses filtres, module et phase, sur les deux voies", worst < 0.02 && wph < 0.1 && used > cases * 5);
    TRUE("14 bandes ensemble : moins de 0,1 dB de la courbe analogique dès 88,2 kHz", wsum < 0.1);
    TRUE("la réponse s'éteint tout à fait (zéro numérique), sans saturer", quiet && !clip);
}

/* ---------------------------------------------------------------- 5. valeurs extrêmes */
static void extremes(void)
{
    const int cases = fine ? 200 : 15; int c, j, bad = 0, loud = 0; double longest = 0;
    printf("\n--- valeurs extrêmes : tous les réglages aux bornes, bruit et carré à pleine échelle ---\n");
    for (c = 0; c < cases; c++) {
        const double fs = RATES[c % NRATES]; eq_t e = random_eq(fs, 1, 12); meters_t m; long n, last = 0; const long on = (long)(0.5 * fs) / 256 * 256, len = on + (long)(8 * fs) / 256 * 256;
        start(fs, &e); memset(&m, 0, sizeof m);
        for (n = 0; n < len; n += 256) {
            int32_t in[512] = { 0 }, out[512];
            if (n < on) for (j = 0; j < 256; j++) { in[2 * j] = s24(((n + j) / 400) % 2 ? 1 : -1); in[2 * j + 1] = s24(rnd(-1, 1)); }
            process(&dsp, &m, in, 256, out);
            if (dsp.blown) { bad++; break; }
            for (j = 0; j < 512; j++) if (out[j]) { last = n + j / 2; if (abs(out[j] / 256) > 8388000) loud = 1; }
            if (n > last + (long)(0.5 * fs) && n > on) break;
        }
        if (n >= len) bad++;
        longest = fmax(longest, (last - on) / fs);
    }
    printf("%d chaînes ; silence retrouvé en %.2f s au plus\n", cases, longest);
    TRUE("toujours fini, et retour au silence numérique", !bad && loud);
}

/* ---------------------------------------------------------------- 6. changements rapides */
/* Passe-haut de mesure à 4 kHz, 48 dB par octave : ce qui reste d'un son de 100 Hz est ce que le changement a ajouté. */
static double click(const eq_t *a, const eq_t *b, double fs, double every, double tone, double secs, double *top, int *bad)
{
    const long len = (long)(secs * fs) / 256 * 256, from = (long)(0.3 * fs); double w = 0, peak = 0, s1[4] = { 0 }, s2[4] = { 0 }; long n; int i, j, k = 0; meters_t m;
    const double K = tan(M_PI * 4000 / fs), Q[4] = { 0.50979558, 0.60134489, 0.89997622, 2.5629154 }; eq_t x = *a, y = *b;
    start(fs, &x); eq_sanitize(&y, fs); memset(&m, 0, sizeof m); *top = 0;
    for (n = 0; n < len; n += 256) {
        int32_t in[512], out[512];
        if (n > (long)(0.4 * fs) && n / (long)(every * fs) != (n - 256) / (long)(every * fs)) dsp.tgt = ++k % 2 ? y : x;
        for (j = 0; j < 256; j++) { in[2 * j] = in[2 * j + 1] = s24(0.1 * sin(w)); w = fmod(w + 2 * M_PI * tone / fs, 2 * M_PI); }
        process(&dsp, &m, in, 256, out);
        *bad |= dsp.blown;
        for (j = 0; j < 256; j++) {
            double v = out[2 * j] / 2147483648.0;
            *top = fmax(*top, fabs(v));
            for (i = 0; i < 4; i++) {                                 /* même topologie qu'un filtre analogique : états en tension */
                const double h = (v - (1 / Q[i] + K) * s1[i] - s2[i]) / (1 + K / Q[i] + K * K), bp = K * h + s1[i], lp = K * bp + s2[i];
                s1[i] = K * h + bp; s2[i] = K * bp + lp; v = h;
            }
            if (n + j > from) peak = fmax(peak, fabs(v));
        }
    }
    return dbl(peak);
}
static void changes(void)
{
    static const char *const NAME[] = { "gain -12 / +12 dB (cloche 100 Hz, Q 1)", "gain -12 / +12 dB (cloche 100 Hz, Q 5)", "kill du plateau grave 100 Hz", "fréquence 40 / 2000 Hz (cloche +12 dB)", "Q 0,3 / 5 (cloche +12 dB, 100 Hz)",
        "10 bandes : toutes de -12 à +12 dB", "filtre : fréquence 100 / 5000 Hz, résonance 100 %", "filtre : résonance 0 / 100 %, 100 Hz", "filtre : passe-bas / passe-haut", "bypass du paramétrique (+12 dB à 100 Hz)" };
    unsigned t; int i, c, r, bad = 0; char name[160]; double top;
    printf("\n--- changements rapides : son de 100 Hz à -20 dBFS, réglage changé toutes les 100 ms ---\n");
    for (t = 0; t < sizeof NAME / sizeof NAME[0]; t++) {
        const double maxi = t == 5 ? -40 : t == 6 ? -50 : -70;        /* 5 : 24 dB partout en 10 ms ; 6 : la résonance balaie jusqu'à 5 kHz */
        double worst = -300, w2 = 0, still = -300;
        for (r = 1; r < 5; r += fine ? 1 : 2) {
            const double fs = RATES[r]; eq_t a = EQ_DEFAULT, b; double v;
            a.eq_on = t < 5 || t == 9; a.geq_on = t == 5; a.flt_on = t >= 6 && t <= 8; a.flt_bypass = 0; a.flt_slope = 1; a.flt_res = 100; a.flt_freq = 100;
            a.b[1].freq = 100; a.b[1].q = t == 1 ? 5 : 1; a.b[1].gain = t < 2 ? -12 : t == 3 || t == 4 || t == 9 ? 12 : 0;
            b = a;
            if (t < 2) b.b[1].gain = 12;
            if (t == 2) b.b[0].kill = 1;
            if (t == 3) { a.b[1].freq = 40; b.b[1].freq = 2000; }
            if (t == 4) { a.b[1].q = 0.3; b.b[1].q = 5; }
            if (t == 5) for (i = 0; i < NG; i++) { a.geq[i] = -12; b.geq[i] = 12; }
            if (t == 6) b.flt_freq = 5000;
            if (t == 7) b.flt_res = 0;
            if (t == 8) { a.flt_res = b.flt_res = 0; b.flt_type = FLT_HP; }
            if (t == 9) b.bypass = 1;
            still = fmax(still, fmax(click(&a, &a, fs, 0.1, 100, 1, &top, &bad), click(&b, &b, fs, 0.1, 100, 1, &top, &bad)));
            for (c = 0; c < 2; c++) {                                 /* 103,7 Hz : le changement tombe chaque fois à un autre endroit de l'onde */
                v = click(&a, &b, fs, 0.1, c ? 103.7 : 100, c ? 3 : 1.5, &top, &bad);
                if (v > worst) worst = v;
                w2 = fmax(w2, top);
            }
        }
        printf("%-52s : au-dessus de 4 kHz %.1f dBFS au plus (réglage fixe : %.1f) ; crête %.1f dBFS\n", NAME[t], worst, still, dbl(w2));
        snprintf(name, sizeof name, "%s : pas de claquement", NAME[t]);
        TRUE(name, worst < maxi);
    }
    for (c = 0, top = 0; c < (fine ? 40 : 10); c++) {                 /* tout change en même temps, aux bornes, toutes les 5 ms */
        const double fs = RATES[c % NRATES]; eq_t e = random_eq(fs, 1, 12); meters_t m; long n; double w = 0; int j;
        start(fs, &e); memset(&m, 0, sizeof m);
        for (n = 0; n < (long)(3 * fs) && !dsp.blown; n += 256) {
            int32_t in[512], out[512];
            if (n / (long)(0.005 * fs) != (n - 256) / (long)(0.005 * fs)) { eq_t z = random_eq(fs, 1, 12); eq_sanitize(&z, fs); dsp.tgt = z; }
            for (j = 0; j < 256; j++) { in[2 * j] = in[2 * j + 1] = s24(0.01 * sin(w)); w = fmod(w + 2 * M_PI * 333 / fs, 2 * M_PI); }
            process(&dsp, &m, in, 256, out);
        }
        bad |= dsp.blown;
        for (n = 0, j = 1; n < (long)(8 * fs) && j; n += 256) {      /* plus de son, réglages figés : tout doit s'éteindre */
            int32_t in[512] = { 0 }, out[512]; process(&dsp, &m, in, 256, out);
            for (i = 0, j = 0; i < 512; i++) j |= out[i] != 0;
        }
        bad |= j;
    }
    snprintf(name, sizeof name, "tous les réglages au hasard aux bornes toutes les 5 ms : fini, puis silence");
    TRUE(name, !bad);
}

/* ---------------------------------------------------------------- 7. arrondis */
static void precision(void)
{
    static const double F[] = { 20, 100, 1000, 10000 }; int r, k, t; double worst = -300, wc = 0; char name[160];
    if (LDBL_MANT_DIG <= DBL_MANT_DIG) { printf("\n--- arrondis : sauté, pas de type plus précis que double ici ---\n"); return; }
    printf("\n--- arrondis : même filtre en précision étendue, bruit à pleine échelle ---\n");
    for (r = 0; r < NRATES; r++) for (k = 0; k < 4; k++) for (t = 0; t < 4; t++) {
        const double fs = RATES[r]; const coef_t c = design_eq(t < 3 ? t : PEAK, fs, F[k], 12, t == 3 ? 5 : 0.3); bq_t s = { 0, 0 }; long double z1 = 0, z2 = 0; double e2 = 0; long n; const long len = fine ? 60000 : 20000;
        for (n = 0; n < len; n++) {
            const double x = rnd(-1, 1); const long double y = c.b0 * (long double)x + z1;
            z1 = c.b1 * (long double)x - c.a1 * y + z2; z2 = c.b2 * (long double)x - c.a2 * y;
            e2 += pow((double)(biquad(&c, &s, x) - y), 2);
        }
        e2 = 10 * log10(e2 / len + 1e-60);
        if (e2 > worst) { worst = e2; wc = F[k]; }
    }
    printf("bruit d'arrondi %.0f dBFS au pire (%.0f Hz), pour %.0f dBFS à la sortie en 24 bits\n", worst, wc, -20 * log10(8388608 * sqrt(12)));
    snprintf(name, sizeof name, "arrondis au moins 60 dB sous les 24 bits");
    TRUE(name, worst < -206);
}

/* ---------------------------------------------------------------- 8. phase et retard de groupe */
#define DEG (180 / M_PI)
/* Retard de groupe (trames) d'après les pôles et zéros du filtre numérique : somme exacte, sans dérivée numérique. */
static double gd_dig(const ss_t *m, double w, int nozero)
{
    cx r[2], e = cexp(-I * w); double g = 0; int i;
    ss_poles(m, r);
    for (i = 0; i < 2; i++) g += creal(r[i] * e / (1 - r[i] * e));
    if (nozero) return g;
    ss_zeros(m, r);
    for (i = 0; i < 2; i++) g -= creal(r[i] * e / (1 - r[i] * e));
    return g;
}
static double gd_ana(const ana_t *h, double x, double f0)             /* en secondes ; x = f / f0 */
{
    double g = 0; int i;
    for (i = 0; i < 2; i++) g += creal(1 / (I * x - h->p[i])) - creal(1 / (I * x - h->z[i]));
    return g / (2 * M_PI * f0);
}

static void phase_single(void)
{
    static const char *const NAME[] = { "plateau grave", "cloche", "plateau aigu" };
    static const double DB[] = { -12, -6, -1, 1, 6, 12 }, QS[] = { 0.3, 0.71, 1, 1.41, 2, 5 };
    const double fstep = fine ? 1.05 : 1.33; const int NW = fine ? 500 : 80; int r, t, i; unsigned k, j; char name[160];
    printf("\n--- phase et retard de groupe de chaque filtre d'égaliseur ---\n");
    for (r = 0; r < NRATES; r++)
        for (t = LOWSHELF; t <= HIGHSHELF; t++) {
            const double fs = RATES[r], fmaxi = t == LOWSHELF ? 2000 : fmin(20000, 0.45 * fs);
            double wp = 0, wpf = 0, wpx = 0, wpq = 0, wg = 0, w5 = 0, dg = 0, big = 0, bigf = 0, blt = 0, f; int last = 0;
            /* limites : phase jusqu'à 20 kHz et jusqu'à 5 kHz (degrés), retard de groupe (µs) */
            const double lim[3] = { fs > 150000 ? 7 : fs > 80000 ? 16 : 85, fs > 150000 ? 1.5 : fs > 80000 ? 3.5 : 14, fs > 150000 ? 1 : fs > 80000 ? 3 : 35 };
            for (f = t == HIGHSHELF ? 1000 : 20; !last; f *= fstep) {
                if (f >= fmaxi) { f = fmaxi; last = 1; }
                for (j = 0; j < 6; j++) for (k = 0; k < 6; k++) {
                    const double q = t == PEAK ? QS[j] : fmin(QS[j], 2); const coef_t c = design_eq(t, fs, f, DB[k], q), o = design(t, fs, f, DB[k], q); const ss_t m = probe_bq(&c), mo = probe_bq(&o); const ana_t h = analog(t, DB[k], q);
                    for (i = 0; i <= NW + 40; i++) {
                        const double x = i <= NW ? 20 * pow(1000, (double)i / NW) : f * pow(2, (i - NW - 20) / 20.0), w = 2 * M_PI * x / fs, d = 1e-4 * w;
                        double e, g, ga, gn;
                        if (x > fmin(20000, 0.49 * fs)) continue;
                        e = fabs(carg(ss_at(&m, cexp(I * w)) / ana_at(&h, I * x / f))) * DEG;
                        if (e > wp) { wp = e; wpf = f; wpx = x; wpq = q; }
                        if (x <= 5000) w5 = fmax(w5, e);
                        blt = fmax(blt, fabs(carg(ss_at(&mo, cexp(I * w)) / ana_at(&h, I * x / f))) * DEG);
                        g = gd_dig(&m, w, 0); ga = gd_ana(&h, x / f, f);
                        gn = -carg(ss_at(&m, cexp(I * (w + d))) / ss_at(&m, cexp(I * (w - d)))) / (2 * d);     /* dérivée de la phase mesurée */
                        dg = fmax(dg, fabs(gn - g) / (50 + fabs(g)));      /* à 0,005 trame près : la dérivée a son propre bruit, vers 20 Hz */
                        wg = fmax(wg, fabs(g / fs - ga));
                        if (fabs(ga) > big) { big = fabs(ga); bigf = f; }
                    }
                }
            }
            printf("%6.0f Hz, %-13s : phase à %.2f° de l'analogique au pire (%.0f Hz, Q %.2f, lue à %.0f Hz ; transformation bilinéaire : %.1f°), %.2f° sous 5 kHz ; retard de groupe à %.1f µs près, "
                   "%.1f ms au plus (%.0f Hz)\n", fs, NAME[t], wp, wpf, wpq, wpx, blt, w5, wg * 1e6, big * 1e3, bigf);
            snprintf(name, sizeof name, "%.0f Hz, %s : phase et retard de groupe proches de l'analogique", fs, NAME[t]);
            TRUE(name, wp < lim[0] && w5 < lim[1] && wg * 1e6 < lim[2] && dg < 1e-4);
        }
}

static void phase_svf(void)
{
    static const char *const NAME[] = { "passe-bas", "passe-haut", "passe-bande" }; static const int TY[] = { FLT_LP, FLT_HP, FLT_BP };
    int r, t, s, i, j; char name[160];
    printf("\n--- phase du filtre résonant ---\n");
    for (r = 0; r < NRATES; r++) for (t = 0; t < 3; t++) for (s = 0; s < 2; s++) {
        const double fs = RATES[r]; double at = 0, ends = 0, mono = 0, f, res; const double want = (t == 0 ? -90 : t == 1 ? 90 : 0) * (s + 1);
        for (f = 40; f < fmin(18000, 0.4 * fs); f *= fine ? 1.1 : 1.6) for (res = 0; res <= 100; res += 25) {
            double q[2], ph = 0, last = 0, tot = 0; svf_t v; ss_t m[2]; flt_q(TY[t], s, res, q);
            for (j = 0; j <= s; j++) { v = svf_coef(fs, f, q[j]); m[j] = probe_svf(&v, TY[t]); }
            for (j = 0; j <= s; j++) ph += carg(ss_at(&m[j], cexp(I * 2 * M_PI * f / fs))) * DEG;
            at = fmax(at, fabs(ph - want));                           /* à la fréquence réglée : +-90 degrés par étage, 0 pour le passe-bande */
            for (i = 0; i <= 400; i++) {                              /* la phase ne fait que descendre, de 180 degrés par étage en tout */
                const double w = M_PI * pow(f / (2000 * fs), 1 - i / 400.0) * 0.99999; double p = 0;
                for (j = 0; j <= s; j++) p += carg(ss_at(&m[j], cexp(I * w)));
                if (i) { double d = p - last; while (d > M_PI) d -= 2 * M_PI; while (d < -M_PI) d += 2 * M_PI; mono = fmax(mono, d); tot += d; }
                last = p;
            }
            ends = fmax(ends, fabs(tot * DEG + 180 * (s + 1)));
        }
        printf("%6.0f Hz, %-11s %d dB : %+.0f° à la fréquence réglée, à %.1e° près ; rotation totale à %.2f° près\n", fs, NAME[t], s ? 24 : 12, want, at, ends);
        snprintf(name, sizeof name, "%.0f Hz, %s %d dB : phase juste, sans retour en arrière", fs, NAME[t], s ? 24 : 12);
        TRUE(name, at < 1e-6 && ends < 0.5 && mono < 1e-9);
    }
}

/* Sinus dans tout le moteur : amplitude complexe par tranches de w trames (démodulation), voie ch. */
static double sine_w;
static void demod(double fs, double tone, long from, long n, int w, const eq_t *to, long at, cx *res, cx *res2)
{
    long i; meters_t m; const long tot = from + n; cx acc = 0, acc2 = 0; int j; memset(&m, 0, sizeof m); sine_w = 2 * M_PI * tone / fs;
    for (i = 0; i < tot; i += 128) {
        int32_t in[256], out[256];
        if (to && i >= at) { eq_t z = *to; eq_sanitize(&z, fs); dsp.tgt = z; to = NULL; }
        for (j = 0; j < 128; j++) { in[2 * j] = s24(0.1 * sin(fmod(sine_w * (i + j), 2 * M_PI))); in[2 * j + 1] = -in[2 * j]; }
        process(&dsp, &m, in, 128, out);
        for (j = 0; j < 128; j++) if (i + j >= from) {
            const long k = i + j - from; const cx e = cexp(-I * fmod(sine_w * (i + j), 2 * M_PI)) * 2 * I / (0.1 * w);
            acc += out[2 * j] / 2147483648.0 * e; acc2 -= out[2 * j + 1] / 2147483648.0 * e;
            if (k % w == w - 1) { res[k / w] = acc; res2[k / w] = acc2; acc = acc2 = 0; }
        }
    }
}

static void phase_chain(void)
{
    const int cases = fine ? 40 : 8; int c, i, j, k; double wg = 0, wlr = 0, wlim = 0, wlg = 0, bigg = 0; int used = 0;
    printf("\n--- phase de la chaîne entière ---\n");
    for (c = 0; c < cases; c++) {                                     /* retard de groupe mesuré sur la réponse à une impulsion : somme de n h(n) ; l'écart est celui de l'arrondi à 24 bits (4 fois moins de niveau : 3 fois plus) */
        const double fs = RATES[c % NRATES]; eq_t e = random_eq(fs, 0, 6); enum { NF = 12 }; cx a[2][NF] = { { 0 } }, b[NF] = { 0 }, rot[NF], st[NF]; double fr[NF]; meters_t m; long n; const long len = (long)(1.2 * fs) / 256 * 256;
        e.flt_bypass = 1; if (e.flt2_type == FLT_LP) e.flt2_type = FLT_HP; e.flt2_res = fmin(e.flt2_res, 60);
        start(fs, &e); memset(&m, 0, sizeof m);
        for (i = 0; i < NF; i++) { fr[i] = 60 * pow(200, i / (NF - 1.0)); rot[i] = 1; st[i] = cexp(-I * 2 * M_PI * fr[i] / fs); }
        for (n = 0; n < len; n += 256) {
            int32_t in[512] = { 0 }, out[512];
            if (n == 0) in[0] = in[1] = s24(0.2);
            process(&dsp, &m, in, 256, out);
            for (j = 0; j < 256; j++) for (i = 0; i < NF; i++) {
                const double complex l = out[2 * j] / 2147483648.0 * rot[i];
                a[0][i] += l; a[1][i] += out[2 * j + 1] / 2147483648.0 * rot[i]; b[i] += (double)(n + j) * l; rot[i] *= st[i];
            }
        }
        for (i = 0; i < NF; i++) {
            const double w = 2 * M_PI * fr[i] / fs; double want = 0, got = creal(b[i] / a[0][i]); double q[2]; const fset_t t = fset(&e, 1);
            wlr = fmax(wlr, fabs(carg(a[0][i] / a[1][i])) * DEG);
            if (cabs(a[0][i]) < 0.1) continue;                        /* moins de la moitié du son : l'arrondi pèse trop */
            for (j = 0; j < NB; j++) { const band_t *x = &e.b[j]; const coef_t q1 = design_eq(!x->shelf ? PEAK : j == 0 ? LOWSHELF : HIGHSHELF, fs, x->freq, x->gain, x->q); const ss_t s = probe_bq(&q1); want += gd_dig(&s, w, 0); }
            for (j = 0; j < NG; j++) { const coef_t q1 = design_eq(PEAK, fs, GEQ_F[j], e.geq[j], GEQ_Q); const ss_t s = probe_bq(&q1); want += gd_dig(&s, w, 0); }
            flt_q(t.type, t.slope, t.res, q);
            /* zéros du passe-haut (deux en 1) et du passe-bande (1 et -1) : une demi-trame d'avance chacun, sans rien de plus */
            for (k = 0; k <= t.slope; k++) { const svf_t v = svf_coef(fs, t.freq, q[k]); const ss_t s = probe_svf(&v, t.type); want += gd_dig(&s, w, 1) + 1; }
            wg = fmax(wg, fabs(got - want) / fs); bigg = fmax(bigg, fabs(want) / fs); used++;
        }
    }
    printf("%d points : retard de groupe à %.1f µs de la somme des filtres (le plus long : %.1f ms) ; écart de phase entre les voies %.1e°\n", used, wg * 1e6, bigg * 1e3, wlr);
    TRUE("retard de groupe de la chaîne : somme de ceux des filtres", wg < 200e-6 && used > cases * 4);
    TRUE("les deux voies ont la même phase", wlr < 1e-9);
    for (i = 0; i < NRATES; i++) {                                    /* limiteur : un retard pur, qu'il retienne (gain fixe) ou non */
        for (k = 0; k < 2; k++) for (j = 0; j < 3; j++) {
            const double fs = RATES[i], tone = j == 0 ? 50 : j == 1 ? 1000 : 15000; eq_t e = EQ_DEFAULT; cx z[1], y[1]; const int w = (int)(fs / 5); double d;
            e.bypass = 1; e.lim_on = 1; e.gain = k ? 12 : 0; e.in_gain = k ? 12 : 0; start(fs, &e);
            demod(fs, tone, (long)(0.8 * fs), w, w, NULL, 0, z, y);
            d = fabs(carg(z[0] * cexp(I * fmod(2 * M_PI * tone / fs * dsp.lim.delay, 2 * M_PI)))) * DEG;
            wlim = fmax(wlim, d); if (!k) wlg = fmax(wlg, fabs(cabs(z[0]) - 1));
        }
    }
    printf("limiteur : phase à %.3f° d'un retard pur, 50 Hz à 15 kHz\n", wlim);
    TRUE("limiteur : phase linéaire, qu'il retienne ou non", wlim < 0.05 && wlg < 1e-3);
}

/* Changement en cours de lecture : la phase va de l'ancienne à la nouvelle sans saut, le niveau sans trou. */
static void phase_moves(void)
{
    static const char *const NAME[] = { "cloche 1 kHz, -12 / +12 dB", "cloche 1 kHz, bypass de la bande", "cloche 500 / 2000 Hz, +12 dB", "10 bandes, 0 / +6 dB", "bypass du paramétrique, +12 dB", "bypass du 10 bandes, +12 dB",
        "filtre passe-bas 12 dB, 500 / 2000 Hz", "bypass du passe-bas 12 dB à 1 kHz", "bypass du passe-bas 24 dB à 1 kHz", "kill du passe-bas 24 dB à 1 kHz", "limiteur allumé" };
    unsigned t; int i, r; char name[160];
    printf("\n--- phase et niveau pendant les changements : son de 1 kHz ---\n");
    for (t = 0; t < sizeof NAME / sizeof NAME[0]; t++) {
        double step = 0, over = 0, dip = 0, tot = 0; int hole = 0;
        for (r = 1; r < 4; r += 2) {
            const double fs = RATES[r], tone = 1000; const int w = (int)(fs / 1000), nw = 200; eq_t a = EQ_DEFAULT, b; static cx z[200], y[200]; double lo, hi, p = 0, g0, g1; int low = 0;
            a.geq_on = 1; a.flt_on = 1; a.flt_slope = t == 8 || t == 9; a.flt_freq = 1000; a.flt_res = 0; a.b[1].freq = 1000; a.b[1].q = 1; b = a;
            if (t == 0) { a.b[1].gain = -12; b.b[1].gain = 12; }
            if (t == 1) { a.b[1].gain = b.b[1].gain = 12; b.b[1].byp = 1; }
            if (t == 2) { a.b[1].gain = b.b[1].gain = 12; a.b[1].freq = 500; b.b[1].freq = 2000; }
            if (t == 3) for (i = 0; i < NG; i++) b.geq[i] = 6;
            if (t == 4) { a.b[1].gain = b.b[1].gain = 12; a.b[1].freq = b.b[1].freq = 700; b.bypass = 1; }
            if (t == 5) { a.geq[4] = b.geq[4] = 12; b.geq_bypass = 1; }
            if (t >= 6 && t <= 9) a.flt_bypass = b.flt_bypass = 0;
            if (t == 6) { a.flt_freq = 500; b.flt_freq = 2000; }
            if (t == 7 || t == 8) b.flt_bypass = 1;
            if (t == 9) b.flt_kill = 1;
            if (t == 10) b.lim_on = 1;
            start(fs, &a);
            demod(fs, tone, (long)(0.3 * fs), (long)nw * w, w, &b, (long)(0.35 * fs), z, y);
            g0 = cabs(z[20]); g1 = cabs(z[nw - 1]);
            lo = hi = 0;
            for (i = 21; i < nw; i++) {                               /* une valeur par milliseconde */
                const double d = carg(z[i] / z[i - 1]) * DEG; p += d;
                step = fmax(step, fabs(d)); lo = fmin(lo, p); hi = fmax(hi, p);
                dip = fmin(dip, dbl(cabs(z[i]) / fmin(g0, g1)));
                low += dbl(cabs(z[i]) / fmin(g0, g1)) < -3;
            }
            hole = low > hole ? low : hole; tot = fmax(tot, fabs(p)); over = fmax(over, fmax(hi - fmax(p, 0), fmin(p, 0) - lo));
        }
        printf("%-40s : phase tournée de %.1f°, %.1f° par ms au plus, dépassement %.1f° ; niveau : creux de %.1f dB, %d ms sous -3 dB\n", NAME[t], tot, step, over, dip, hole);
        /* Fondu de 20 ms entre deux sons décalés : passe-bas 24 dB, en opposition avec le son direct à sa fréquence de coupure ; limiteur,
         * qui retarde le son. Ils s'annulent un instant sur certaines fréquences : bref, c'est tout ce qui est demandé */
        if (t == 8 || t == 10) {
            snprintf(name, sizeof name, "%s : creux de moins de 15 ms, une seule fois", NAME[t]);
            TRUE(name, hole > 0 && hole < 15 && over < 10);
        } else {
            snprintf(name, sizeof name, "%s : ni saut de phase, ni creux", NAME[t]);
            TRUE(name, step < 40 && over < 10 && hole == 0);
        }
    }
}

int main(void)
{
    const char *only = getenv("ONLY");
    fine = getenv("FIN") != NULL;
    if (!only || strchr(only, '1')) eq_single();
    if (!only || strchr(only, '2')) svf_single();
    if (!only || strchr(only, '3')) meters();
    if (!only || strchr(only, '4')) cascades();
    if (!only || strchr(only, '5')) extremes();
    if (!only || strchr(only, '6')) changes();
    if (!only || strchr(only, '7')) precision();
    if (!only || strchr(only, '8')) { phase_single(); phase_svf(); }
    if (!only || strchr(only, '9')) { phase_chain(); phase_moves(); }
    printf("%s\n", fails ? "\n*** ÉCHECS ***" : "\nTout est bon");
    return fails != 0;
}
