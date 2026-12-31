/*
 * tb303.h : ligne de basse du plugin « Basse acid » (esprit TB-303), calculée par le moteur audio d'AudioPiTx.
 *
 * Un oscillateur (dent de scie ou carré, sans repliement : PolyBLEP) -> filtre en échelle à diodes, dont les étages se
 * chargent l'un l'autre, résonant jusqu'au bord de l'oscillation -> amplificateur -> saturation. Une enveloppe à chute seule
 * ouvre le filtre ; l'accent la raccourcit, monte le volume, et sa charge s'accumule d'un accent au suivant ; le glissé lie
 * une note à la suivante sans relancer l'enveloppe. Au-dessous de 64 kHz, le son se calcule au double de la fréquence.
 *
 * Le séquenceur (16 pas) est ici aussi, compté en trames : aucune minuterie du plugin ne le fait trembler.
 *
 * Horloge commune aux instruments à séquenceur (tb303, tr808), pour qu'ils tombent sur la même trame : un repère, « le pas
 * numéro pas tombe à l'instant start (CLOCK_MONOTONIC, ns), à ce tempo », écrit un peu d'avance. Il est converti en trames
 * quand il change, puis position = pas + trames x (tempo x 4 / 60 / fs). En retard : on reprend au pas entier suivant. Nouveau
 * repère en jouant : l'ancien compte jusqu'à lui, sans jouer un pas de numéro >= pas. Absurde : écarté.
 *
 * Le plugin garde tout le reste : clavier, réglages, motifs, page. Il écrit la note, le motif et les réglages en cours dans
 * TB3_FILE (son propre dossier de /run), d'un seul bloc (tb3_msg_t). Le moteur le relit à chaque période et ne lui fait pas
 * confiance : taille, version et somme de contrôle vérifiées, valeurs bornées. Sans signe de vie du plugin pendant
 * TB3_STALE_NS, ou fichier disparu : la note est relâchée et le motif s'arrête. Plugin arrêté : rien n'est calculé.
 *
 * TB3_NO_FILE : la synthèse seule, sans la lecture du fichier (essais hors de Linux).
 */
#ifndef TB303_H
#define TB303_H

#include <math.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif
#define TB3_NEVER    1e18                   /* position jamais atteinte */

#define TB3_FILE     "/run/audiopitx-plugin-tb303/voice"
#define TB3_MAGIC    0x31334254u            /* « TB31 » : à changer avec tb3_msg_t ou l'ordre des réglages */
#define TB3_STALE_NS 2000000000LL
#define TB3_OPEN_NS  100000000LL            /* fichier absent ou remplacé : regardé tous les... */
#define TB3_CTL      16                     /* trames entre deux calculs des modulations */
#define TB3_HB       23                     /* filtre de décimation : 47 coefficients, demi-longueur */
#define TB3_STEPS    16
#define TB3_KMAX     16.6                   /* réaction à fond ; l'échelle sifflerait seule à 17 */

/* Réglages, dans l'ordre de main.py (ENGINE) */
enum { TBP_LEVEL, TBP_TUNE, TBP_WAVE,                       /* dBFS, centièmes de demi-ton, 0 scie ou 1 carré */
       TBP_CUT, TBP_RES, TBP_ENV, TBP_DECAY, TBP_ACC,       /* Hz, %, %, ms, % */
       TBP_DRIVE, TBP_SLIDE, TBP_SHUF,                      /* %, ms, % (50 : droit) */
       TBP_N };
static const float TB3_LO[TBP_N] = { -60, -1200, 0, 100, 0, 0, 100, 0, 0, 10, 50 };
static const float TB3_HI[TBP_N] = { -3, 1200, 1, 5000, 100, 100, 3000, 100, 100, 400, 75 };
#define TB3_BPM_LO 40.0
#define TB3_BPM_HI 240.0

/* Un pas : note MIDI (bits 0 à 6), sorte (bits 8 et 9), accent (10), glissé vers le pas suivant (11) */
enum { TB3_REST, TB3_NOTE, TB3_TIE };       /* silence, note, note d'avant prolongée */
#define TB3_KIND(x)   ((x) >> 8 & 3)
#define TB3_ACCENT    0x400u
#define TB3_GLIDE     0x800u

/* Bloc écrit par le plugin, petit-boutiste (struct Python « <IIqqIIfIIIIffI11f16II ») */
typedef struct {
    uint32_t magic, seq;            /* seq : change à chaque écriture */
    int64_t  beat;                  /* instant de l'écriture, CLOCK_MONOTONIC, ns */
    int64_t  start;                 /* repère : instant du pas « pas » sur la grille droite */
    uint32_t pas, run;              /* run : 0 arrêté */
    float    tempo;                 /* noires par minute */
    uint32_t pat, len;              /* motif : numéro (pris à la fin du précédent), nombre de pas */
    uint32_t trig, gate;            /* clavier : trig change à chaque départ de note, gate : une touche est tenue */
    float    note, acc;             /* note MIDI ; accent, 0 ou 1 */
    uint32_t pad0;
    float    p[TBP_N];
    uint32_t step[TB3_STEPS];
    uint32_t crc;                   /* CRC-32 de tout ce qui précède */
} tb3_msg_t;

typedef struct { int on; int64_t fr; double pas, inc; } tb3_ref_t;      /* repère : trames depuis lui (négatif : à venir), pas par trame */

typedef struct {
    double    fs, os;               /* fréquence du moteur ; suréchantillonnage, 1 ou 2 */
    tb3_msg_t m;                    /* dernier bloc valable */
    int       have, live;           /* un bloc a été lu ; le plugin donne signe de vie */
    uint32_t  trig;
    int       key;                  /* la voix est tenue par le clavier */
    /* séquenceur */
    tb3_ref_t ref, next;            /* repère en cours ; le prochain, s'il en est arrivé un en jouant */
    int64_t   k;                    /* prochain pas à jouer */
    double    off;                  /* position où la note du pas en cours se relâche */
    uint32_t  pat, len, step[TB3_STEPS];         /* motif joué */
    int64_t   first;                /* pas où il a commencé */
    int       glide;                /* le pas joué glisse vers le suivant */
    int64_t   at;                   /* instant du dernier tb3_sync, et position alors */
    double    at_pos;
    /* voix */
    int       act, gate, acc, att;  /* en calcul, note tenue, accentuée, enveloppe en train de monter */
    double    target, note;         /* hauteur visée, hauteur (glissé), notes MIDI */
    int       slide;
    double    fe, ae, cap;          /* enveloppes du filtre et du volume ; charge d'accent */
    double    idle;                 /* s de silence : la charge d'accent se vide aussi pendant ce temps */
    double    cut, res, env, drv, lvl, aud, wav;         /* valeurs suivies en douceur */
    double    ph, g, k_, am;
    double    s[4], hp, inx, iny;   /* filtre, coupe-bas de la réaction, coupe-bas d'entrée */
    double    dcx, dcy;
    double    hb[TB3_HB + 1];
    double    hist[2 * TB3_HB + 2 * TB3_CTL];
    int       fd;                   /* lecture du fichier */
    int64_t   t_open;
    unsigned long bad;              /* blocs refusés */
} tb3_t;

static inline double tb3_clamp(double v, double lo, double hi) { return !(v >= lo) ? lo : v > hi ? hi : v; }   /* NaN : lo */

static inline uint32_t tb3_crc(const void *buf, size_t n)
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

static inline void tb3_init(tb3_t *s, double fs)
{
    double sum = 0.0;
    int i;
    memset(s, 0, sizeof *s);
    s->fs = fs;
    s->os = fs < 64000.0 ? 2.0 : 1.0;
    s->fd = -1;
    s->note = s->target = 36.0;
    for (i = 1; i <= TB3_HB; i += 2) {               /* sinus cardinal, fenêtre de Blackman */
        const double x = (double)i / (TB3_HB + 1);
        s->hb[i] = sin(M_PI * i / 2.0) / (M_PI * i) * (0.42 + 0.5 * cos(M_PI * x) + 0.08 * cos(2.0 * M_PI * x));
        sum += 2.0 * s->hb[i];
    }
    for (i = 1; i <= TB3_HB; i += 2)
        s->hb[i] *= 0.5 / sum;
}

/* Bloc valable : pris, valeurs bornées. Le premier ne déclenche aucune note du clavier. */
static inline int tb3_take(tb3_t *s, const tb3_msg_t *in)
{
    int i;
    if (in->magic != TB3_MAGIC || in->crc != tb3_crc(in, offsetof(tb3_msg_t, crc))) {
        s->bad++;
        return 0;
    }
    s->m = *in;
    for (i = 0; i < TBP_N; i++)
        s->m.p[i] = (float)tb3_clamp(in->p[i], TB3_LO[i], TB3_HI[i]);
    s->m.note = (float)tb3_clamp(in->note, 0.0, 127.0);
    s->m.len = in->len < 1 ? 1 : in->len > TB3_STEPS ? TB3_STEPS : in->len;
    if (!s->have)
        s->trig = in->trig;
    s->have = 1;
    return 1;
}

/* ------------------------------------------------------------------ voix */
static inline void tb3_play(tb3_t *s, double note, int acc, int tied)
{
    s->target = note;
    if (tied && s->gate) {                           /* liée : la hauteur glisse, l'enveloppe continue */
        s->slide = 1;
        return;
    }
    s->slide = 0;
    s->note = note;
    s->acc = acc;
    s->gate = s->att = 1;
}

/* ------------------------------------------------------------------ séquenceur */
static inline double tb3_swing(const tb3_t *s, int64_t k) { return k & 1 ? s->m.p[TBP_SHUF] * 0.02 - 1.0 : 0.0; }
static inline double tb3_when(const tb3_t *s, int64_t k) { return (double)k + tb3_swing(s, k); }       /* position où ce pas sonne */
static inline double tb3_pos(const tb3_ref_t *r) { return r->pas + (double)r->fr * r->inc; }

/* Trames, depuis le repère, jusqu'à cette position. */
static inline int64_t tb3_frame(const tb3_ref_t *r, double pos) { return (int64_t)ceil((pos - r->pas) / r->inc - 1e-6); }

static inline void tb3_pattern(tb3_t *s)
{
    s->pat = s->m.pat;
    s->len = s->m.len;
    memcpy(s->step, s->m.step, sizeof s->step);
}

static inline void tb3_stop(tb3_t *s)
{
    if (s->ref.on && !s->key)
        s->gate = 0;
    s->ref.on = s->next.on = 0;
    s->glide = 0;
}

/* Premier pas à jouer d'après un repère : le sien, ou, s'il est en retard, le premier pas entier pas encore passé. */
static inline int64_t tb3_first(const tb3_t *s, const tb3_ref_t *r)
{
    int64_t k = (int64_t)r->pas;
    if (r->fr > 0) {
        k = (int64_t)ceil(tb3_pos(r) - 1e-6);
        if (k > (int64_t)r->pas && tb3_frame(r, tb3_when(s, k - 1)) >= r->fr)      /* décalé par le shuffle : pas encore sonné */
            k--;
    }
    return k;
}

/* Après chaque bloc et à chaque période : now, CLOCK_MONOTONIC en ns, est l'instant de la première trame à venir. */
static inline void tb3_sync(tb3_t *s, const tb3_msg_t *was, int64_t now)
{
    const tb3_msg_t *m = &s->m;
    s->at = now;
    if (!s->live || !m->run) {
        tb3_stop(s);
        return;
    }
    if (!s->ref.on || !was || m->start != was->start || m->pas != was->pas || m->tempo != was->tempo || !was->run) {
        const double d = (double)m->start - (double)now;         /* ns */
        const double bpm = m->tempo;
        if (d <= 10e9 && d >= -2.6e15 && bpm >= TB3_BPM_LO && bpm <= TB3_BPM_HI && m->pas < 0x7FFFFFFFu) {     /* 10 s, 30 jours */
            tb3_ref_t r;
            r.on = 1;
            r.fr = -(int64_t)llround(d * s->fs * 1e-9);
            r.pas = m->pas;
            r.inc = bpm * 4.0 / 60.0 / s->fs;
            if (s->ref.on)
                s->next = r;
            else {
                s->ref = r;
                s->next.on = 0;
                s->k = tb3_first(s, &r);
                s->first = s->k - s->k % (int64_t)m->len;
                s->off = TB3_NEVER;
                s->glide = 0;
                tb3_pattern(s);
            }
        }
    }
    if (s->ref.on && m->pat == s->pat)               /* motif joué, retouché : tout de suite */
        tb3_pattern(s);
}

/* Le pas s->k tombe maintenant. */
static inline void tb3_step(tb3_t *s)
{
    int64_t i = s->k - s->first;
    uint32_t x, nx;
    if (i < 0 || i >= (int64_t)s->len) {             /* fin du motif : le même, ou celui qui attendait */
        s->first = s->k;
        i = 0;
        tb3_pattern(s);
    }
    x = s->step[i];
    nx = i + 1 < (int64_t)s->len ? s->step[i + 1] : s->m.pat == s->pat ? s->step[0] : s->m.step[0];
    if (!s->key) {
        if (TB3_KIND(x) == TB3_NOTE)
            tb3_play(s, x & 127, !!(x & TB3_ACCENT), s->glide);
        else if (TB3_KIND(x) != TB3_TIE)
            s->gate = 0;
    }
    s->glide = TB3_KIND(x) != TB3_REST && (x & TB3_GLIDE);
    /* relâchée à la moitié du pas, sauf glissé ou prolongée */
    s->off = s->glide || TB3_KIND(nx) == TB3_TIE ? TB3_NEVER : 0.5 * (tb3_when(s, s->k) + tb3_when(s, s->k + 1));
    s->k++;
}

/* Joue ce qui tombe à cette trame ; renvoie le nombre de trames sans rien de nouveau, n au plus. */
static inline int tb3_run(tb3_t *s, int n)
{
    int64_t a = n, b;
    if (!s->ref.on)
        return n;
    if (s->next.on && s->next.fr >= 0) {             /* nouveau repère atteint */
        const double end = s->off - tb3_pos(&s->ref);
        const int64_t k = tb3_first(s, &s->next);
        s->ref = s->next;
        s->next.on = 0;
        if (s->off < TB3_NEVER)
            s->off = tb3_pos(&s->ref) + fmax(end, 0.0);
        if (k < s->k || k - s->k > (int64_t)s->len) {            /* repart d'ailleurs ; sinon, même place dans le motif */
            tb3_pattern(s);
            s->first = k - k % (int64_t)s->len;
        }
        s->k = k;
    }
    while (!(s->next.on && s->k >= (int64_t)s->next.pas) && tb3_frame(&s->ref, tb3_when(s, s->k)) <= s->ref.fr)
        tb3_step(s);
    if (s->off < TB3_NEVER && tb3_frame(&s->ref, s->off) <= s->ref.fr) {
        if (!s->key)
            s->gate = 0;
        s->off = TB3_NEVER;
    }
    if (!(s->next.on && s->k >= (int64_t)s->next.pas) && (b = tb3_frame(&s->ref, tb3_when(s, s->k)) - s->ref.fr) < a)
        a = b;
    if (s->off < TB3_NEVER && (b = tb3_frame(&s->ref, s->off) - s->ref.fr) < a)
        a = b;
    if (s->next.on && -s->next.fr < a)
        a = -s->next.fr;
    return a < 1 ? 1 : (int)a;
}

/* ------------------------------------------------------------------ son */
static inline double tb3_blep(double t, double dt)
{
    if (t < dt) { t /= dt; return t + t - t * t - 1.0; }
    if (t > 1.0 - dt) { t = (t - 1.0) / dt; return t * t + t + t + 1.0; }
    return 0.0;
}

static inline double tb3_sat(double x)               /* tangente hyperbolique approchée */
{
    if (x > 3.0) return 1.0;
    if (x < -3.0) return -1.0;
    return x * (27.0 + x * x) / (27.0 + 9.0 * x * x);
}

static inline void tb3_rest(tb3_t *s)                /* silence ; l'oscillateur, lui, garde sa phase */
{
    s->act = s->gate = s->att = 0;
    s->fe = s->ae = s->idle = 0.0;
    s->hp = s->inx = s->iny = s->dcx = s->dcy = 0.0;
    memset(s->s, 0, sizeof s->s);
    memset(s->hist, 0, sizeof s->hist);
}

/* Au plus TB3_CTL trames. */
static inline void tb3_chunk(tb3_t *s, double *out, int n)
{
    const float *p = s->m.p;
    const double fs = s->fs, fo = fs * s->os, t = n / fs, k5 = 1.0 - exp(-t / 0.005), dc = 1.0 - 2.0 * M_PI * 10.0 / fs;
    const int no = n * (int)s->os, first = !s->act;
    const double gh = tan(M_PI * 90.0 / fo), ch = 1.0 / (1.0 + gh), ic = 1.0 - 2.0 * M_PI * 20.0 / fo;
    double *b = s->hist + 2 * TB3_HB, dt, fc, g0, gst, k0, kst, a0, a1, w0, wst, d0, l0, au, dec, oct;
    int i, j;

    if (first) {
        s->act = 1;
        s->cap *= exp(-s->idle / 0.18);
        s->fe = s->ae = 0.0;
    }
#define TB3_FOLLOW(v, x) ((v) += first ? (x) - (v) : ((x) - (v)) * k5)
    TB3_FOLLOW(s->cut, log2(p[TBP_CUT]));
    TB3_FOLLOW(s->res, p[TBP_RES] * 0.01);
    TB3_FOLLOW(s->env, p[TBP_ENV] * 0.01);
    TB3_FOLLOW(s->aud, p[TBP_ACC] * 0.01);
    w0 = first ? (p[TBP_WAVE] >= 0.5f) : s->wav;
    TB3_FOLLOW(s->wav, p[TBP_WAVE] >= 0.5f ? 1.0 : 0.0);
    d0 = first ? pow(10.0, p[TBP_DRIVE] * 0.013) : s->drv;
    TB3_FOLLOW(s->drv, pow(10.0, p[TBP_DRIVE] * 0.013));             /* jusqu'à 26 dB */
    l0 = first ? pow(10.0, p[TBP_LEVEL] / 20.0) : s->lvl;
    TB3_FOLLOW(s->lvl, pow(10.0, p[TBP_LEVEL] / 20.0));
#undef TB3_FOLLOW

    /* hauteur : le glissé fait 98 % du chemin dans le temps réglé */
    if (s->slide)
        s->note += (s->target - s->note) * (1.0 - exp(-4.0 * t / (p[TBP_SLIDE] * 0.001)));
    dt = fmin(440.0 * exp2((s->note - 69.0 + p[TBP_TUNE] * 0.01) / 12.0), fo * 0.4) / fo;

    /* enveloppes : montée en 3 ms ; chute au dixième dans le temps réglé, au plus vite si la note est accentuée */
    dec = (s->acc ? fmin(p[TBP_DECAY], 200.0) : p[TBP_DECAY]) * 0.001 / 2.303;
    if (s->att) {
        s->fe += (1.05 - s->fe) * (1.0 - exp(-t / 0.001));
        if (s->fe >= 1.0) {
            s->fe = 1.0;
            s->att = 0;
        }
    } else
        s->fe *= exp(-t / dec);
    /* charge d'accent : vite prise, lentement rendue ; une suite d'accents la fait monter */
    au = s->acc && s->gate ? s->fe : 0.0;
    s->cap += (au - s->cap) * (1.0 - exp(-t / (au > s->cap ? 0.06 : 0.18)));
    a0 = s->am;
    if (first)
        a0 = 0.0;
    if (s->gate && s->att)
        s->ae += (1.0 - s->ae) * (1.0 - exp(-t / 0.0008));
    else
        s->ae *= exp(-t / (s->gate ? 1.6 : 0.0045));
    a1 = s->am = s->ae * (0.62 + 0.75 * s->aud * (s->acc ? s->fe : 0.0)) * (1.0 + 1.1 * s->res / (s->res + 0.25));

    /* filtre : l'enveloppe ouvre autour de la coupure, un peu en dessous au repos, comme sur l'instrument */
    oct = 4.6 * s->env;
    fc = s->cut + oct * (s->fe - 0.18) + 2.2 * s->aud * s->cap * (0.4 + 0.6 * s->res);
    fc = tb3_clamp(exp2(tb3_clamp(fc, 0.0, 20.0)), 20.0, fmin(18000.0, fo * 0.42));
    g0 = s->g;
    s->g = tan(M_PI * fc / fo) * 0.70710678118654752;/* l'échelle résonne à racine de 2 fois la fréquence de ses étages */
    if (first)
        g0 = s->g;
    gst = (s->g - g0) / no;
    k0 = s->k_;
    s->k_ = TB3_KMAX * s->res * (1.2 - 0.2 * s->res);
    if (first)
        k0 = s->k_;
    kst = (s->k_ - k0) / no;
    wst = (s->wav - w0) / no;

    for (j = 0; j < no; j++) {
        const double g = g0 + gst * (j + 1), k = k0 + kst * (j + 1), w = w0 + wst * (j + 1), q = 1.0 + 2.0 * g;
        double x, d2, d3, d4, c2, c3, c4, h1, e1, A, B, y1, y2, y3, y4, u, hb;
        x = 2.0 * s->ph - 1.0 - tb3_blep(s->ph, dt);
        if (w > 0.0) {                               /* carré : un peu plus étroit que la moitié */
            const double D = 0.47;
            double r = s->ph - D;
            if (r < 0.0)
                r += 1.0;
            x += w * (0.8 * ((s->ph < D ? 1.0 : -1.0) + tb3_blep(s->ph, dt) - tb3_blep(r, dt) + 1.0 - 2.0 * D) - x);
        }
        s->ph += dt;
        if (s->ph >= 1.0)
            s->ph -= 1.0;
        s->iny = x - s->inx + ic * s->iny;           /* coupe-bas de liaison, 20 Hz */
        s->inx = x;
        x = s->iny * (0.55 + 0.11 * k) + 1e-12;      /* la résonance creuse les graves : en partie rendus */

        /* quatre étages couplés (le premier condensateur vaut la moitié des autres), résolus sans retard :
         * y4 = d4 + c4 y3, y3 = d3 + c3 y2, y2 = d2 + c2 y1, y1 = h1 (s1 + 2 g (u + d2)) */
        c4 = g / q;                 d4 = s->s[3] / q;
        h1 = 1.0 / (q - g * c4);    c3 = g * h1;    d3 = (s->s[2] + g * d4) * h1;
        h1 = 1.0 / (q - g * c3);    c2 = g * h1;    d2 = (s->s[1] + g * d3) * h1;
        h1 = 1.0 / (q - 2.0 * g * c2);
        e1 = (s->s[0] + 2.0 * g * d2) * h1;
        B = 2.0 * g * h1;
        A = d4 + c4 * (d3 + c3 * (d2 + c2 * e1));
        B *= c4 * c3 * c2;                           /* y4 = A + B u */
        /* réaction par un coupe-bas (90 Hz) : la basse reste pleine quand la résonance monte */
        hb = s->hp * ch;
        u = tb3_sat((x - k * (A * ch - hb)) / (1.0 + k * B * ch));
        y1 = e1 + 2.0 * g * h1 * u;
        y2 = d2 + c2 * y1;
        y3 = d3 + c3 * y2;
        y4 = d4 + c4 * y3;
        s->s[0] = 2.0 * y1 - s->s[0];
        s->s[1] = 2.0 * y2 - s->s[1];
        s->s[2] = 2.0 * y3 - s->s[2];
        s->s[3] = 2.0 * y4 - s->s[3];
        {
            const double lp = (s->hp + gh * y4) * ch;
            s->hp = 2.0 * lp - s->hp;
        }
        b[j] = y4;
    }

    /* retour à la fréquence du moteur, amplificateur, saturation : jamais plus que le niveau réglé */
    for (j = 0; j < n; j++) {
        const double z = (j + 1.0) / n, d = d0 + (s->drv - d0) * z;
        double y;
        if (no == n)
            y = b[j];
        else {
            const double *c = b + 2 * j + 1 - TB3_HB;
            y = 0.5 * c[0];
            for (i = 1; i <= TB3_HB; i += 2)
                y += s->hb[i] * (c[-i] + c[i]);
        }
        s->dcy = y - s->dcx + dc * s->dcy;
        s->dcx = y;
        y = s->dcy * (a0 + (a1 - a0) * z);
        out[j] = tb3_sat(2.6 * d * y) * (l0 + (s->lvl - l0) * z) / (1.0 + 0.06 * (d - 1.0));
    }
    if (no != n)
        memmove(s->hist, s->hist + no, 2 * TB3_HB * sizeof *s->hist);
}

/* n trames (une voie) dans out. Renvoie 1 s'il sonne ou si le motif tourne ; 0 : muet, out n'est pas touché. */
static inline int tb3_render(tb3_t *s, double *out, int n)
{
    int i, len, bad = 0;
    s->at_pos = s->ref.on ? tb3_pos(&s->ref) : -1.0;
    if (s->have && s->m.trig != s->trig) {           /* clavier : touche enfoncée, liée si une autre était tenue */
        s->trig = s->m.trig;
        if (s->live && s->m.gate) {
            tb3_play(s, s->m.note, s->m.acc >= 0.5f, 0);
            s->key = 1;
        }
    } else if (s->key && s->m.gate && s->live && s->m.note != (float)s->target)
        tb3_play(s, s->m.note, 0, 1);
    if (s->key && !(s->m.gate && s->live)) {
        s->key = 0;
        s->gate = 0;
    }
    if (!s->act && !s->gate && !s->ref.on)
        return 0;
    for (i = 0; i < n; i += len) {
        len = tb3_run(s, n - i < TB3_CTL ? n - i : TB3_CTL);
        if (s->act || s->gate) {
            tb3_chunk(s, out + i, len);
            if (!s->gate && s->ae < 1e-5)
                tb3_rest(s);
        } else {
            memset(out + i, 0, (size_t)len * sizeof *out);
            s->idle += len / s->fs;
        }
        s->ref.fr += len;
        s->next.fr += len;
    }
    for (i = 0; i < n; i++)
        bad |= !(fabs(out[i]) < 100.0);
    if (bad) {                                       /* calcul devenu instable : voix remise à zéro */
        memset(out, 0, (size_t)n * sizeof *out);
        tb3_rest(s);
        s->ph = s->cap = 0.0;
        s->note = s->target;
    }
    return 1;
}

/* Relevé des niveaux : [sonne, position en pas ou -1, motif joué, instant de cette position en ns, pas où il a commencé]. */
#define TB3_JSON "[%d,%.3f,%u,%lld,%lld]"
#define TB3_JSON_ARGS(s) (s)->act, (s)->at_pos, (unsigned)(s)->pat, (long long)(s)->at, (long long)(s)->first

#ifndef TB3_NO_FILE
#include <errno.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

static inline void tb3_close(tb3_t *s)
{
    if (s->fd >= 0)
        close(s->fd);
    s->fd = -1;
    s->live = 0;                                     /* la note en cours se relâche, le motif s'arrête */
}

/* À chaque période, now : CLOCK_MONOTONIC en ns. Jamais bloquant : le fichier est en mémoire, et un tube ou un lien posé à
 * sa place est refusé. Un bloc lu pendant qu'il est écrit a une mauvaise somme : repris à la période suivante. */
static inline void tb3_poll(tb3_t *s, const char *path, int64_t now)
{
    tb3_msg_t in, was = s->m;
    struct stat st;
    int had = s->have;
    if (now - s->t_open >= TB3_OPEN_NS || now < s->t_open) {
        s->t_open = now;
        if (s->fd >= 0 && (fstat(s->fd, &st) != 0 || st.st_nlink == 0))      /* plugin relancé : nouveau fichier */
            tb3_close(s);
        if (s->fd < 0) {
            s->fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
            if (s->fd >= 0 && (fstat(s->fd, &st) != 0 || !S_ISREG(st.st_mode)))
                tb3_close(s);
            if (s->fd >= 0)
                s->have = had = 0;
        }
    }
    if (s->fd >= 0) {
        if (pread(s->fd, &in, sizeof in, 0) == (ssize_t)sizeof in && (!s->have || in.seq != s->m.seq))
            tb3_take(s, &in);
        s->live = s->have && fabs((double)now - (double)s->m.beat) < TB3_STALE_NS;
    }
    tb3_sync(s, had ? &was : NULL, now);
}
#endif

#endif
