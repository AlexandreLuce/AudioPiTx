/*
 * sampler.h : lecteur d'échantillons du plugin « Sampler » (esprit MPC1000), calculé par le moteur audio d'AudioPiTx.
 *
 * 64 pads, 16 voix, une voie. Chaque pad joue un morceau d'un son de la banque : volume, hauteur, une fois ou tenu, début,
 * fin, boucle, groupe d'étouffement. Un pad n'a qu'une voix à la fois : refrappé, il repart ; 17e voix : la plus ancienne cède.
 *
 * Trois fichiers, dans le dossier du plugin sous /run :
 *   voice  petit (128 octets), relu à chaque période : horloge, tempo, niveau, seize dernières frappes, numéros voulus de la
 *          séquence et de la banque ;
 *   song   les réglages des pads et les événements (6168 octets) ;
 *   bank   les sons, 16 bits, une voie, 48 kHz (8 Mo au plus).
 * La boucle audio ne lit que voice. song et bank sont lus et vérifiés par smp_load(), dans un fil SANS priorité du moteur,
 * réveillé par smp_ask (un sem_post) ; ils passent d'un fil à l'autre par un échange atomique de numéros de case : ni verrou, ni
 * attente, ni allocation dans la boucle. La banque est recopiée dans la mémoire du moteur : un fichier raccourci ou changé ensuite
 * n'y peut rien. Tant que rien n'est demandé, rien n'est réservé. Deux banques en mémoire au plus, le temps d'en changer ; une ensuite.
 *
 * Ordre d'écriture, côté plugin : bank et song d'abord, complets puis renommés, voice ensuite, qui annonce leurs numéros. Un numéro
 * n'est jamais 0 et ne resert jamais pour un autre contenu, même après un redémarrage du plugin : le moteur ne relit que ce qui en a
 * changé. Banque 0 : plus de banque, voix coupées, mémoire rendue.
 *
 * Séquenceur : même horloge que beat88.h et bass33.h (repère « start », instant du pas « pas », en doubles croches) ; les
 * événements sont en 96es de noire depuis le début de la séquence, balancement et quantification déjà faits par le plugin.
 * Une séquence d'un autre motif (pat) attend le repère qui l'annonce ; le même motif, retouché, est pris aussitôt.
 *
 * Rien n'est cru : tailles, versions et sommes vérifiées, valeurs bornées, chaque lecture dans la banque bornée à la frappe.
 * Sans signe de vie du plugin pendant SMP_STALE_NS, ou fichier disparu : séquenceur arrêté, toutes les voix éteintes en 8 ms.
 *
 * Dans un moteur (engine/sampler_reader.h d'AudioPiTx) : smp_init, puis le fil de lecture, créé avant la boucle audio, sans
 * priorité temps réel et sans signaux ; à chaque période smp_poll, sem_post si smp_asked répond 1, smp_render ; après la boucle, le fil
 * fini, smp_close et smp_drop. Sans ce fil, ne pas appeler smp_poll : le sampler reste muet.
 * SMP_NO_FILE : sans la lecture des fichiers (essais hors de Linux).
 */
#ifndef SAMPLER_H
#define SAMPLER_H

#include <math.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#define SMP_DIR       "/run/audiopitx-plugin-sampler/"
#define SMP_MAGIC     0x31504D53u           /* « SMP1 » : à changer avec smp_msg_t, smp_songf_t ou smp_bankf_t */
#define SMP_SONG_MAGIC 0x31534D53u          /* « SMS1 » */
#define SMP_BANK_MAGIC 0x31424D53u          /* « SMB1 » */
#define SMP_STALE_NS  1500000000LL
#define SMP_OPEN_NS   100000000LL           /* fichier absent ou remplacé : regardé tous les... ; séquence redemandée de même */
#define SMP_BANK_NS   2000000000LL          /* banque refusée ou absente : redemandée après..., puis deux fois plus tard à chaque fois */
#define SMP_BANK_LAST 64000000000LL         /* et jusqu'à... */
#define SMP_AHEAD_NS  5000000000LL          /* repère plus loin que cela dans le futur : écarté */
#define SMP_VOICES    16
#define SMP_PADS      64
#define SMP_EVENTS    512
#define SMP_SOUNDS    128
#define SMP_HITS      16                    /* frappes gardées dans voice */
#define SMP_BURST     32                    /* événements joués par période, au plus : les autres sont sautés */
#define SMP_CHUNK     64                    /* trames calculées d'un coup, au plus */
#define SMP_TICKS     24                    /* par double croche */
#define SMP_LEN_MAX   1536u                 /* quatre mesures de seize doubles croches */
#define SMP_BANK_MAX  (8u << 20)            /* octets du fichier, en-tête compris */
#define SMP_NONE      0xFFFFFFFFu
#define SMP_RATE      48000.0
#define SMP_TEMPO_LO  30.0f
#define SMP_TEMPO_HI  300.0f

/* voice, petit-boutiste (struct Python « <IIqqIIIIIII16IffI ») */
typedef struct {
    uint32_t magic, seq;            /* seq : change à chaque écriture */
    int64_t  beat;                  /* instant de l'écriture, CLOCK_MONOTONIC, ns */
    int64_t  start;                 /* repère : instant du pas « pas » */
    uint32_t run, pas;              /* le séquenceur tourne ; numéro absolu (double croche) du pas à « start » */
    uint32_t pat, pat0;             /* motif voulu ; pas absolu où il commence */
    uint32_t song, bank;            /* numéros voulus : id des deux autres fichiers ; bank 0 : aucune, voix coupées */
    uint32_t nhit;                  /* frappes depuis toujours ; la n-ième (à partir de 0) est dans hit[n % SMP_HITS] */
    uint32_t hit[SMP_HITS];         /* pad | force << 8 ; force 1 à 127, 0 : relâché */
    float    tempo, level;          /* noires par minute, à partir du repère ; dBFS */
    uint32_t crc;                   /* CRC-32 (zlib) de tout ce qui précède */
} smp_msg_t;

/* Pad, 32 octets. Positions en trames de 48 kHz depuis le début du son. */
typedef struct {
    uint32_t sound;                 /* numéro dans la banque ; au-delà : pad vide */
    uint32_t start, end;            /* end 0, ou trop grand : fin du son */
    uint32_t loop;                  /* retour de la boucle ; SMP_NONE : pas de boucle ; n'agit que si « tenu » */
    uint32_t hold, group;           /* 0 une fois, 1 tenu ; groupe d'étouffement, 0 : aucun, 1 à 16 */
    float    vol, tune;             /* 0 à 100 ; demi-tons, -24 à 24 */
} smp_padf_t;

typedef struct {
    uint16_t tick;                  /* depuis le début de la séquence, 96 par noire ; ordre croissant */
    uint8_t  pad, vel;              /* 0 à 63, 1 à 127 */
    uint16_t len, zero;             /* durée, pour un pad tenu */
} smp_ev_t;

/* song, « <5I » + 64 x « <6I2f » + 512 x « <HBBHH » + « <I » */
typedef struct {
    uint32_t   magic, id, pat;
    uint32_t   len, nev;            /* longueur en 96es de noire ; événements */
    smp_padf_t pad[SMP_PADS];
    smp_ev_t   ev[SMP_EVENTS];
    uint32_t   crc;
} smp_songf_t;

/* bank : cet en-tête, puis « frames » valeurs de 16 bits */
typedef struct {
    uint32_t magic, id, frames, sounds;
    struct {
        uint32_t off, len;          /* première trame dans la banque, longueur ; deux trames libres avant, trois après */
        uint32_t half;              /* le même son à 24 kHz (len / 2 trames), pour les hauteurs aiguës ; 0 : absent */
    } snd[SMP_SOUNDS];
    uint32_t crc;                   /* de l'en-tête qui précède, puis des sons */
} smp_bankf_t;

/* ------------------------------------------------------------------ en mémoire */
typedef struct {
    smp_songf_t f;
    double      ratio[SMP_PADS];    /* hauteur, calculée au chargement */
    float       gain[SMP_PADS];
} smp_song_t;

typedef struct {
    smp_bankf_t   *f;               /* NULL : case vide */
    const int16_t *pcm;
    size_t         size;
} smp_bank_t;

typedef struct {
    int            on, pad, stop;   /* stop : s'éteint */
    int            hold;            /* tenu, tel qu'à la frappe : le pad peut avoir changé avant d'être relâché */
    uint32_t       age, src;        /* ordre des frappes ; version du son : 1 entière, 2 à 24 kHz */
    const int16_t *pcm;             /* trame 0 du son, dans la version choisie */
    uint64_t       pos, step, end, back;     /* 32.32, en trames de cette version ; back : longueur de la boucle, 0 sans */
    float          vel, g, to, dg;  /* force ; niveau, sa cible, sa pente */
    int            gn;              /* trames jusqu'à la cible */
    int64_t        off;             /* trames jusqu'au relâchement ; -1 : à la main */
    float          last;            /* dernière valeur */
} smp_v_t;

typedef struct {
    double     fs;
    smp_msg_t  m;                   /* dernier bloc valable */
    int        have, live, lost;    /* un bloc a été lu ; signe de vie ; perdu : le repère est à relire */
    uint32_t   nhit;                /* frappes déjà jouées */
    /* séquence : quatre cases. Le fil audio en tient deux (cur, alt), le fil de lecture une (w_song), la dernière est dans la boîte */
    smp_song_t song[4];
    int        cur, alt, got;       /* got : alt contient une séquence qui attend son repère */
    uint32_t   seen;                /* id de la dernière séquence reçue */
    /* banque : trois cases, une par fil et une dans la boîte */
    smp_bank_t bank[3];
    int        bk;
    int        box_song, box_bank;  /* numéro de case ; | SMP_NEW : à prendre */
    int        w_song, w_bank;      /* fil de lecture */
    uint32_t   r_song;              /* fil de lecture : dernière séquence lue */
    uint32_t   q_song, q_bank;      /* demandes, écrites par le fil audio ; q_bank : 0 rendre la mémoire, SMP_NONE rien, prise par le fil de lecture */
    uint32_t   a_bank;              /* fil audio : banque demandée en dernier */
    int64_t    t_song, t_bank, g_bank;      /* dernières demandes ; attente avant de redemander la banque */
    int        ask;                 /* le moteur doit réveiller le fil de lecture (smp_asked) */
    /* horloge */
    int        run, pend;           /* tourne ; repère en attente */
    uint32_t   pat, pat0;           /* motif joué ; pas absolu où il commence */
    double     tempo, pas;          /* repère suivi */
    int64_t    fr, wait;            /* trames depuis ce repère ; trames jusqu'au suivant */
    int64_t    k, done;             /* tour de la séquence du prochain événement ; dernier 96e joué, compté depuis pat0 */
    int        e;                   /* prochain événement */
    int64_t    now;                 /* relevé des niveaux */
    double     pos;
    double     lvl, resk, res, tail;    /* niveau général ; reste des voix coupées, éteint en 1 ms : pas de clic ; celui du bloc suivant */
    smp_v_t    v[SMP_VOICES];
    uint32_t   age;
    int        act;                 /* voix en cours */
    int        fd;
    int64_t    t_open;
    unsigned long bad;              /* blocs refusés */
} smp_t;

#define SMP_NEW 8

static inline double smp_clamp(double v, double lo, double hi) { return !(v >= lo) ? lo : v > hi ? hi : v; }    /* NaN : lo */

static inline uint32_t smp_crc(uint32_t c, const void *buf, size_t n)            /* celui de zlib ; c : 0, ou la somme du début */
{
    static const uint32_t T[16] = { 0x00000000, 0x1DB71064, 0x3B6E20C8, 0x26D930AC, 0x76DC4190, 0x6B6B51F4, 0x4DB26158, 0x5005713C,
                                    0xEDB88320, 0xF00F9344, 0xD6D6A3E8, 0xCB61B38C, 0x9B64C2B0, 0x86D3D2D4, 0xA00AE278, 0xBDBDF21C };
    const unsigned char *b = (const unsigned char *)buf;
    c = ~c;
    while (n--) {
        c ^= *b++;
        c = c >> 4 ^ T[c & 15];
        c = c >> 4 ^ T[c & 15];
    }
    return ~c;
}

static inline void smp_init(smp_t *s, double fs)
{
    int i, j;
    memset(s, 0, sizeof *s);
    s->fs = fs;
    s->fd = -1;
    s->resk = exp(-1.0 / (0.0002 * fs));
    s->tempo = 120.0;
    s->pos = -1.0;
    s->done = INT64_MIN;
    for (i = 0; i < 4; i++) {
        s->song[i].f.len = SMP_LEN_MAX;
        for (j = 0; j < SMP_PADS; j++)
            s->song[i].f.pad[j].sound = SMP_NONE;
    }
    s->cur = 0; s->alt = 1; s->box_song = 2; s->w_song = 3;
    s->bk = 0; s->box_bank = 1; s->w_bank = 2;
    s->q_bank = s->a_bank = SMP_NONE;
}

/* ------------------------------------------------------------------ fil de lecture : vérifier, puis poser dans la boîte */

/* Séquence lue dans la case w_song : bornée et posée. 0 : refusée. */
static inline int smp_song_ready(smp_t *s)
{
    smp_song_t *g = &s->song[s->w_song];
    smp_songf_t *f = &g->f;
    uint32_t i, n = 0, last = 0;
    if (f->magic != SMP_SONG_MAGIC || f->crc != smp_crc(0, f, offsetof(smp_songf_t, crc)))
        return 0;
    f->len = f->len < SMP_TICKS || f->len > SMP_LEN_MAX ? SMP_LEN_MAX : f->len;
    f->nev = f->nev > SMP_EVENTS ? SMP_EVENTS : f->nev;
    for (i = 0; i < f->nev; i++) {                   /* événement mal formé ou pas à sa place : retiré */
        const smp_ev_t e = f->ev[i];
        if (e.pad < SMP_PADS && e.vel >= 1 && e.vel <= 127 && e.tick < f->len && e.tick >= last) {
            last = e.tick;
            f->ev[n++] = e;
        }
    }
    f->nev = n;
    for (i = 0; i < SMP_PADS; i++) {
        smp_padf_t *p = &f->pad[i];
        const double v = smp_clamp(p->vol, 0.0, 100.0) * 0.01;
        g->gain[i] = (float)(v * v);                 /* course en carré, comme les autres instruments */
        g->ratio[i] = pow(2.0, smp_clamp(p->tune, -24.0, 24.0) / 12.0) * SMP_RATE / s->fs;
        p->hold = p->hold == 1;
        p->group = p->group > 16 ? 0 : p->group;
    }
    s->r_song = f->id;
    s->w_song = __atomic_exchange_n(&s->box_song, s->w_song | SMP_NEW, __ATOMIC_ACQ_REL) & ~SMP_NEW;
    return 1;
}

/* Banque de size octets, déjà en mémoire. 1 : bonne. */
static inline int smp_bank_ok(const smp_bankf_t *f, size_t size)
{
    uint32_t i;
    if (size < sizeof *f || size > SMP_BANK_MAX || f->magic != SMP_BANK_MAGIC || !f->id || f->id == SMP_NONE || f->sounds > SMP_SOUNDS
        || f->frames > SMP_BANK_MAX / 2 || size != sizeof *f + (size_t)f->frames * 2)
        return 0;
    for (i = 0; i < f->sounds; i++) {                /* len sous 2^23 : les sommes ne débordent pas */
        const uint32_t o = f->snd[i].off, l = f->snd[i].len, h = f->snd[i].half;
        if (l > f->frames || o > f->frames || (l && (o < 2 || o + l + 3 > f->frames)) || (h && (h < 2 || h > f->frames || h + l / 2 + 3 > f->frames)))
            return 0;
    }
    return f->crc == smp_crc(smp_crc(0, f, offsetof(smp_bankf_t, crc)), f + 1, (size_t)f->frames * 2);
}

/* Case à vider : ce que le fil audio a rendu (une ancienne banque, ou rien). all : aussi une banque posée qu'il n'a pas encore prise. La
 * case du fil de lecture est toujours vide entre deux appels ; lui seul pose SMP_NEW, et le fil audio ne garde que la case bk. */
static inline smp_bank_t *smp_bank_old(smp_t *s, int all)
{
    int c = __atomic_exchange_n(&s->box_bank, s->w_bank, __ATOMIC_ACQ_REL);
    if ((c & SMP_NEW) && !all)
        c = __atomic_exchange_n(&s->box_bank, c, __ATOMIC_ACQ_REL);
    s->w_bank = c & ~SMP_NEW;
    return &s->bank[s->w_bank];
}

/* Cette banque est posée, et pas encore prise : inutile de la relire. */
static inline int smp_bank_there(const smp_t *s, uint32_t id)
{
    const int c = __atomic_load_n(&s->box_bank, __ATOMIC_ACQUIRE);
    return (c & SMP_NEW) && s->bank[c & ~SMP_NEW].f->id == id;       /* elle n'est vidée que par ce fil */
}

/* Banque bonne : posée. Renvoie la case à vider, comme smp_bank_old. */
static inline smp_bank_t *smp_bank_ready(smp_t *s, smp_bankf_t *f, size_t size)
{
    smp_bank_t *b = &s->bank[s->w_bank];
    b->f = f;
    b->pcm = (const int16_t *)(const void *)(f + 1);
    b->size = size;
    s->w_bank = __atomic_exchange_n(&s->box_bank, s->w_bank | SMP_NEW, __ATOMIC_ACQ_REL) & ~SMP_NEW;
    return &s->bank[s->w_bank];
}

/* ------------------------------------------------------------------ voix */
static inline void smp_ramp(smp_v_t *v, float to, int n)            /* niveau : à « to » dans n trames */
{
    v->to = to;
    v->gn = n < 1 ? 1 : n;
    v->dg = (to - v->g) / (float)v->gn;
}

static inline void smp_cut(smp_t *s, smp_v_t *v)     /* tout de suite ; sa dernière valeur s'éteint à côté */
{
    if (v->on)
        s->res += v->last;
    v->on = 0;
}

static inline void smp_fade(const smp_t *s, smp_v_t *v, double sec)
{
    if (!v->on || v->stop)
        return;
    v->stop = 1;
    smp_ramp(v, 0.0f, (int)(sec * s->fs));
}

static inline void smp_release(smp_t *s, uint32_t pad)               /* pad relâché : n'arrête que les sons tenus */
{
    int i;
    for (i = 0; i < SMP_VOICES; i++)
        if (s->v[i].on && s->v[i].pad == (int)pad && s->v[i].hold)
            smp_fade(s, &s->v[i], 0.008);
}

static inline void smp_loose(smp_t *s)               /* des frappes perdues, dont peut-être un relâchement : tout ce qui est tenu à la main */
{
    int i;
    for (i = 0; i < SMP_VOICES; i++)
        if (s->v[i].on && s->v[i].hold && s->v[i].off < 0)
            smp_fade(s, &s->v[i], 0.008);
}

/* Pas de lecture, et version du son : celle à 24 kHz quand la hauteur replierait (plus de 1,26 trame lue par trame rendue). */
static inline void smp_pitch(smp_v_t *v, double ratio)
{
    v->step = (uint64_t)((v->src == 2 ? ratio * 0.5 : ratio) * 4294967296.0);
    if (!v->step)
        v->step = 1;
}

/* Frappe ; vel 1 à 127 ; off : trames jusqu'au relâchement, -1 à la main. */
static inline void smp_hit(smp_t *s, uint32_t pad, uint32_t vel, int64_t off)
{
    const smp_song_t *g = &s->song[s->cur];
    const smp_bank_t *b = &s->bank[s->bk];
    const smp_padf_t *p = &g->f.pad[pad];
    smp_v_t *v = NULL;
    uint32_t len, start, end, loop;
    float x;
    int i;
    if (!b->f || !s->m.bank || p->sound >= b->f->sounds || !(len = b->f->snd[p->sound].len))
        return;
    end = p->end && p->end < len ? p->end : len;
    start = p->start < end ? p->start : end - 1;
    loop = p->hold && p->loop < end ? p->loop : SMP_NONE;
    if (loop != SMP_NONE && end - loop < 32)         /* boucle plus courte que 0,7 ms : sans objet */
        loop = SMP_NONE;
    for (i = 0; i < SMP_VOICES; i++) {
        smp_v_t *o = &s->v[i];
        if (o->on && o->pad == (int)pad)
            smp_cut(s, o);
        else if (o->on && p->group && g->f.pad[o->pad].group == p->group)
            smp_fade(s, o, 0.003);
    }
    for (i = 0; i < SMP_VOICES; i++) {
        smp_v_t *o = &s->v[i];
        if (!v || (v->on && (!o->on || (int32_t)(o->age - v->age) < 0)))
            v = o;
    }
    smp_cut(s, v);
    memset(v, 0, sizeof *v);
    v->on = 1;
    v->pad = (int)pad;
    v->age = ++s->age;
    v->hold = (int)p->hold;
    v->off = p->hold ? off : -1;
    v->src = g->ratio[pad] > 1.26 && b->f->snd[p->sound].half ? 2 : 1;
    v->pcm = b->pcm + (v->src == 2 ? b->f->snd[p->sound].half : b->f->snd[p->sound].off);
    v->pos = ((uint64_t)start << 32) / v->src;
    v->end = ((uint64_t)end << 32) / v->src;
    v->back = loop == SMP_NONE ? 0 : ((uint64_t)(end - loop) << 32) / v->src;
    smp_pitch(v, g->ratio[pad]);
    x = (float)vel * (1.0f / 127.0f);
    v->vel = 0.15f + 0.85f * x * x;
    if (start)                                       /* départ au milieu d'un son : monté en 0,5 ms */
        smp_ramp(v, v->vel * g->gain[pad], (int)(0.0005 * s->fs));
    else
        v->g = v->to = v->vel * g->gain[pad];
    s->act = 1;
}

/* n trames d'une voix, ajoutées à out. Lit de une trame avant pos à deux après : la banque en laisse deux avant, trois après. */
static inline void smp_voice(smp_t *s, smp_v_t *v, float *out, int n)
{
    int i = 0;
    while (i < n && v->on) {
        const int16_t *const pcm = v->pcm;
        const uint64_t step = v->step;
        uint64_t pos = v->pos, left;
        float g = v->g, w = v->last;
        const float dg = v->gn ? v->dg : 0.0f;
        int m = n - i, j;
        if (pos >= v->end) {
            if (!v->back) {                          /* fin du son : sa dernière valeur s'éteint d'ici */
                for (v->on = 0; i < n; i++) {
                    out[i] += w;
                    w *= (float)s->resk;
                }
                s->tail += w;
                break;
            }
            v->pos = v->end - v->back + (pos - v->end) % v->back;
            continue;
        }
        if (v->gn && v->gn < m)
            m = v->gn;
        left = (v->end - pos + step - 1) / step;     /* trames avant la fin : au moins une */
        if (left < (uint64_t)m)
            m = (int)left;
        for (j = 0; j + 4 <= m; j += 4) {            /* quatre trames à la fois : mêmes opérations, dans le même ordre pour chacune */
            float a[4], b[4], c[4], d[4], t[4], e[4], y[4];
            int k;
            for (k = 0; k < 4; k++) {
                const int16_t *const q = pcm + (uint32_t)(pos >> 32);
                t[k] = (float)(uint32_t)pos * (1.0f / 4294967296.0f);
                a[k] = q[-1]; b[k] = q[0]; c[k] = q[1]; d[k] = q[2];
                e[k] = g;
                g += dg;
                pos += step;
            }
            for (k = 0; k < 4; k++) {
                const float c1 = 0.5f * (c[k] - a[k]), c3 = 1.5f * (b[k] - c[k]) + 0.5f * (d[k] - a[k]), c2 = c[k] - b[k] - c1 - c3;
                y[k] = (((c3 * t[k] + c2) * t[k] + c1) * t[k] + b[k]) * e[k];
            }
            for (k = 0; k < 4; k++)
                out[i + j + k] += y[k];
            w = y[3];
        }
        for (; j < m; j++) {
            const int16_t *const q = pcm + (uint32_t)(pos >> 32);
            const float t = (float)(uint32_t)pos * (1.0f / 4294967296.0f);
            const float a = q[-1], b = q[0], c = q[1], d = q[2];
            const float c1 = 0.5f * (c - a), c3 = 1.5f * (b - c) + 0.5f * (d - a), c2 = c - b - c1 - c3;
            w = (((c3 * t + c2) * t + c1) * t + b) * g;
            out[i + j] += w;
            g += dg;
            pos += step;
        }
        v->pos = pos;
        v->g = g;
        v->last = w;
        i += m;
        if (v->gn && !(v->gn -= m)) {
            v->g = v->to;
            if (v->stop)
                v->on = 0;
        }
    }
}

/* ------------------------------------------------------------------ séquenceur */
static inline double smp_inc(const smp_t *s) { return s->tempo * 4.0 / 60.0 / s->fs; }      /* doubles croches par trame */
static inline double smp_at(const smp_t *s) { return s->pas + (double)s->fr * smp_inc(s); }

/* Trames d'ici au 96e de noire t, compté depuis le début de la séquence. */
static inline int64_t smp_left(const smp_t *s, int64_t t)
{
    return llround((s->pat0 + (double)t / SMP_TICKS - s->pas) / smp_inc(s)) - s->fr;
}

static inline int64_t smp_tick(const smp_t *s) { return s->k * (int64_t)s->song[s->cur].f.len + s->song[s->cur].f.ev[s->e].tick; }

static inline void smp_next(smp_t *s)
{
    if (++s->e >= (int)s->song[s->cur].f.nev) {
        s->e = 0;
        s->k++;
    }
}

/* Prochain événement : le premier qui n'est ni passé, ni déjà joué. */
static inline void smp_seek(smp_t *s)
{
    const smp_songf_t *f = &s->song[s->cur].f;
    const double at = (smp_at(s) - s->pat0) * SMP_TICKS;
    int64_t min = (int64_t)ceil(at - 0.51 * SMP_TICKS * smp_inc(s));             /* à une demi-trame près */
    int n;
    if (s->done != INT64_MIN && (double)s->done > at + 2 * SMP_TICKS)            /* revenu en arrière : autre départ */
        s->done = INT64_MIN;
    if (min <= s->done)
        min = s->done + 1;
    s->e = 0;
    s->k = (int64_t)floor(at / f->len);
    if (s->k < 0)
        s->k = 0;
    for (n = 0; n < (int)f->nev && smp_tick(s) < min; n++)
        smp_next(s);
}

/* La séquence en attente devient celle qui joue. */
static inline void smp_adopt(smp_t *s)
{
    const int old = s->cur, same = s->song[s->alt].f.pat == s->song[old].f.pat;
    int i;
    s->cur = s->alt;
    s->alt = old;
    s->got = 0;
    s->pat = s->song[s->cur].f.pat;
    if (s->pat == s->m.pat && s->pat0 != s->m.pat0) {
        s->pat0 = s->m.pat0;
        s->done = INT64_MIN;
    }
    for (i = 0; same && i < SMP_VOICES; i++) {       /* pad retouché pendant qu'il sonne : volume et hauteur suivent */
        smp_v_t *v = &s->v[i];
        if (!v->on)
            continue;
        smp_pitch(v, s->song[s->cur].ratio[v->pad]);
        if (!v->stop)
            smp_ramp(v, v->vel * s->song[s->cur].gain[v->pad], (int)(0.005 * s->fs));
        if (!v->stop && !s->song[s->cur].f.pad[v->pad].hold && v->back)          /* plus tenu : la boucle finirait jamais */
            v->back = 0;
    }
    if (s->run)
        smp_seek(s);
}

static inline void smp_turn(smp_t *s)                /* séquence en attente : est-ce son heure ? */
{
    const uint32_t p = s->song[s->alt].f.pat;
    if (s->got && (p == s->pat || (p == s->m.pat && !s->pend)))
        smp_adopt(s);
}

static inline void smp_go(smp_t *s, int64_t late)    /* le repère devient l'horloge ; late : trames de retard */
{
    s->tempo = s->m.tempo;
    s->pas = s->m.pas;
    s->fr = late;
    if (!s->run)
        s->done = INT64_MIN;
    s->run = 1;
    s->pend = 0;
    if (s->pat == s->m.pat && s->pat0 != s->m.pat0) {
        s->pat0 = s->m.pat0;
        s->done = INT64_MIN;
    }
    smp_turn(s);
    smp_seek(s);
}

static inline void smp_anchor(smp_t *s, int64_t now)                 /* nouveau repère */
{
    int64_t n;
    int i;
    s->pend = 0;
    if (!s->m.run) {
        for (i = 0; s->run && i < SMP_VOICES; i++)   /* arrêt : les notes tenues par la séquence sont relâchées */
            if (s->v[i].off >= 0)
                smp_fade(s, &s->v[i], 0.008);
        s->run = 0;
        return;
    }
    n = llround((double)(s->m.start - now) * s->fs / 1e9);
    if (n > 0) {
        s->pend = 1;
        s->wait = n;
    } else
        smp_go(s, -n);
}

/* Bloc valable : pris, valeurs bornées ; now : CLOCK_MONOTONIC en ns. Le premier ne déclenche aucune frappe. */
static inline int smp_take(smp_t *s, const smp_msg_t *in, int64_t now)
{
    const smp_msg_t old = s->m;
    const int first = !s->have || s->lost;
    if (in->magic != SMP_MAGIC || in->crc != smp_crc(0, in, offsetof(smp_msg_t, crc))) {
        s->bad++;
        return 0;
    }
    s->m = *in;
    s->m.run = in->run == 1;
    s->m.level = (float)smp_clamp(in->level, -60.0, -3.0);
    if (s->m.run && (!(in->tempo >= SMP_TEMPO_LO && in->tempo <= SMP_TEMPO_HI) || in->start < 0 || in->start - now > SMP_AHEAD_NS)) {
        s->bad++;                                    /* repère absurde : celui d'avant reste, le reste du bloc sert */
        s->m.run = first ? 0 : old.run;
        s->m.start = old.start;
        s->m.pas = old.pas;
        s->m.tempo = old.tempo;
    }
    if (first)
        s->nhit = s->m.nhit;
    s->have = 1;
    s->lost = 0;
    if (first || s->m.run != old.run || s->m.start != old.start || s->m.pas != old.pas || s->m.tempo != old.tempo)
        smp_anchor(s, now);
    return 1;
}

static inline void smp_halt(smp_t *s)                /* plugin disparu : tout s'éteint */
{
    int i;
    for (i = 0; i < SMP_VOICES; i++)
        smp_fade(s, &s->v[i], 0.008);
    s->live = s->run = s->pend = 0;
    s->lost = 1;
}

/* Avant smp_render : ce que le fil de lecture a posé, ce qu'il faut lui demander, position donnée au relevé des niveaux. */
static inline void smp_period(smp_t *s, int64_t now)
{
    int i;
    if (__atomic_load_n(&s->box_song, __ATOMIC_RELAXED) & SMP_NEW) {
        s->alt = __atomic_exchange_n(&s->box_song, s->alt, __ATOMIC_ACQ_REL) & ~SMP_NEW;
        s->seen = s->song[s->alt].f.id;
        s->got = 1;
    }
    if (__atomic_load_n(&s->box_bank, __ATOMIC_RELAXED) & SMP_NEW) {
        for (i = 0; i < SMP_VOICES; i++)             /* elles lisent l'ancienne : coupées, sans clic */
            smp_cut(s, &s->v[i]);
        s->bk = __atomic_exchange_n(&s->box_bank, s->bk, __ATOMIC_ACQ_REL) & ~SMP_NEW;
        s->a_bank = SMP_NONE;                        /* pas celle voulue : redemandée tout de suite, ci-dessous */
        __atomic_store_n(&s->q_bank, SMP_NONE, __ATOMIC_RELAXED);    /* une demande restée là la relirait */
        s->ask = 1;                                  /* l'ancienne est dans la boîte : à libérer */
    }
    if (s->live) {
        const uint32_t b = s->bank[s->bk].f ? s->bank[s->bk].f->id : 0;
        if (s->m.song != s->seen && (now - s->t_song >= SMP_OPEN_NS || s->m.song != s->q_song)) {
            s->t_song = now;
            __atomic_store_n(&s->q_song, s->m.song, __ATOMIC_RELAXED);
            s->ask = 1;
        }
        if (s->m.bank != b && (s->m.bank != s->a_bank || now - s->t_bank >= s->g_bank)) {
            s->g_bank = s->m.bank != s->a_bank ? SMP_BANK_NS : s->g_bank < SMP_BANK_LAST ? s->g_bank * 2 : SMP_BANK_LAST;
            s->t_bank = now;
            s->a_bank = s->m.bank;
            if (!s->m.bank) {                        /* plus de banque : la nôtre passe dans la boîte, sans SMP_NEW, et sera libérée */
                for (i = 0; i < SMP_VOICES; i++)
                    smp_cut(s, &s->v[i]);
                s->bk = __atomic_exchange_n(&s->box_bank, s->bk, __ATOMIC_ACQ_REL) & ~SMP_NEW;
            }
            __atomic_store_n(&s->q_bank, s->m.bank, __ATOMIC_RELAXED);
            s->ask = 1;
        }
    }
    s->now = now;
    s->pos = s->run ? smp_at(s) : -1.0;
}

static inline int smp_asked(smp_t *s)                /* 1 : le moteur réveille le fil de lecture (sem_post) */
{
    const int a = s->ask;
    s->ask = 0;
    return a;
}

/* n trames (une voie) dans out. Renvoie 1 si une voix sonne ; 0 : muet, out n'est pas touché. */
static inline int smp_render(smp_t *s, double *out, int n)
{
    float mix[SMP_CHUNK];
    int i = 0, j, len, any = 0, burst = 0;
    double g, st;
    smp_turn(s);
    if (s->have && s->nhit != s->m.nhit) {
        if (s->m.nhit - s->nhit > SMP_HITS) {        /* plus de frappes que le bloc n'en garde */
            s->nhit = s->m.nhit - SMP_HITS;
            smp_loose(s);
        }
        for (; s->nhit != s->m.nhit; s->nhit++) {
            const uint32_t h = s->m.hit[s->nhit % SMP_HITS], pad = h & 0xFF, vel = h >> 8;
            if (pad < SMP_PADS && vel >= 1 && vel <= 127)
                smp_hit(s, pad, vel, -1);
            else if (pad < SMP_PADS && !vel)
                smp_release(s, pad);                 /* autre valeur : ignorée */
        }
    }
    if (!s->act && !s->run && !s->pend && s->res == 0.0)
        return 0;
    while (i < n) {
        len = n - i < SMP_CHUNK ? n - i : SMP_CHUNK;
        if (s->pend) {
            if (s->wait <= 0) {
                smp_go(s, 0);
                continue;
            }
            if (s->wait < len)
                len = (int)s->wait;
        }
        if (s->run && s->song[s->cur].f.nev) {
            const int64_t t = smp_tick(s), left = smp_left(s, t);
            if (left <= 0) {
                if (++burst <= SMP_BURST) {
                    const smp_ev_t *e = &s->song[s->cur].f.ev[s->e];
                    smp_hit(s, e->pad, e->vel, llround((double)e->len / SMP_TICKS / smp_inc(s)));
                }
                s->done = t;
                smp_next(s);
                continue;
            }
            if (left < len)
                len = (int)left;
        }
        if (s->act || s->res != 0.0) {
            memset(mix, 0, (size_t)len * sizeof *mix);
            s->act = 0;
            for (j = 0; j < SMP_VOICES; j++) {
                smp_v_t *v = &s->v[j];
                if (!v->on)
                    continue;
                if (v->off >= 0 && !v->stop) {       /* relâchement, à SMP_CHUNK trames près */
                    if (v->off <= 0)
                        smp_fade(s, v, 0.008);
                    else
                        v->off = v->off > len ? v->off - len : 0;
                }
                smp_voice(s, v, mix, len);
                s->act += v->on;
            }
            if (!any)
                memset(out, 0, (size_t)i * sizeof *out);
            any = 1;
            g = pow(10.0, s->m.level / 20.0) / 32768.0;
            if (s->lvl <= 0.0)
                s->lvl = g;
            st = (g - s->lvl) * fmin(1.0, len / (0.005 * s->fs)) / len;
            for (j = 0; j < len; j++) {
                double y;
                s->lvl += st;
                y = (mix[j] + s->res) * s->lvl;
                s->res *= s->resk;
                if (y > 0.8 || y < -0.8) {           /* tout frappé à la fois : arrondi, jamais au-delà de 1 */
                    const double x = fmin((fabs(y) - 0.8) * 5.0, 3.0);
                    y = (y > 0.0 ? 1.0 : -1.0) * (0.8 + 0.2 * x * (27.0 + x * x) / (27.0 + 9.0 * x * x));
                }
                out[i + j] = y;
            }
            s->res += s->tail;
            s->tail = 0.0;
            if (fabs(s->res) < 1e-3)                 /* en valeurs de 16 bits */
                s->res = 0.0;
        } else if (any)
            memset(out + i, 0, (size_t)len * sizeof *out);
        if (s->run)
            s->fr += len;
        if (s->pend)
            s->wait -= len;
        i += len;
    }
    return any;
}

/* relevé des niveaux : voix, pas en cours (-1 : arrêté), motif joué, instant de ce relevé, pas où ce motif a commencé, banque */
#define SMP_JSON "[%d,%.3f,%u,%lld,%u,%u]"
#define SMP_JSON_ARGS(s) (s)->act, (s)->pos, (unsigned)(s)->pat, (long long)(s)->now, (unsigned)(s)->pat0, \
                         (unsigned)((s)->bank[(s)->bk].f ? (s)->bank[(s)->bk].f->id : 0)

#ifndef SMP_NO_FILE
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

/* Fichier ordinaire, jamais un lien ni un tube ; sa taille dans *size. -1 : absent ou refusé. */
static inline int smp_open(const char *path, off_t *size)
{
    struct stat st;
    const int fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
    if (fd >= 0 && (fstat(fd, &st) != 0 || !S_ISREG(st.st_mode))) {
        close(fd);
        return -1;
    }
    if (fd >= 0 && size)
        *size = st.st_size;
    return fd;
}

static inline int smp_read(int fd, void *buf, size_t n)              /* 1 : les n octets sont là */
{
    size_t k = 0;
    while (k < n) {
        const ssize_t r = pread(fd, (char *)buf + k, n - k < 65536 ? n - k : 65536, (off_t)k);
        if (r < 0 && errno == EINTR)
            continue;
        if (r <= 0)
            return 0;
        k += (size_t)r;
    }
    return 1;
}

static inline void smp_drop(smp_bank_t *b)           /* plus aucun fil ne la lit */
{
    if (b->f)
        munmap(b->f, b->size);
    b->f = NULL;
}

/* FIL DE LECTURE, sans priorité : appelé par le moteur à chaque réveil. Le seul endroit qui réserve de la mémoire. */
static inline void smp_load(smp_t *s, const char *dir)
{
    char path[256];
    off_t size = 0;
    const uint32_t song = __atomic_load_n(&s->q_song, __ATOMIC_RELAXED), bank = __atomic_exchange_n(&s->q_bank, SMP_NONE, __ATOMIC_RELAXED);
    int fd;
    smp_drop(smp_bank_old(s, bank != SMP_NONE && !smp_bank_there(s, bank)));     /* avant d'en réserver une autre */
    if (bank && bank != SMP_NONE && !smp_bank_there(s, bank) && snprintf(path, sizeof path, "%sbank", dir) < (int)sizeof path && (fd = smp_open(path, &size)) >= 0) {
        if (size >= (off_t)sizeof(smp_bankf_t) && size <= (off_t)SMP_BANK_MAX) {
            void *p = mmap(NULL, (size_t)size, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
            if (p != MAP_FAILED) {
                if (smp_read(fd, p, (size_t)size) && smp_bank_ok((smp_bankf_t *)p, (size_t)size))
                    smp_drop(smp_bank_ready(s, (smp_bankf_t *)p, (size_t)size));
                else
                    munmap(p, (size_t)size);
            }
        }
        close(fd);
    }
    if (song != s->r_song && snprintf(path, sizeof path, "%ssong", dir) < (int)sizeof path && (fd = smp_open(path, &size)) >= 0) {
        if (size == (off_t)sizeof(smp_songf_t) && smp_read(fd, &s->song[s->w_song].f, sizeof(smp_songf_t)))
            smp_song_ready(s);
        close(fd);
    }
}

static inline void smp_close(smp_t *s)
{
    if (s->fd >= 0)
        close(s->fd);
    s->fd = -1;
    smp_halt(s);
}

/* À chaque période, now : CLOCK_MONOTONIC en ns. Jamais bloquant, comme tr8_poll. */
static inline void smp_poll(smp_t *s, const char *path, int64_t now)
{
    smp_msg_t in;
    struct stat st;
    if (now - s->t_open >= SMP_OPEN_NS || now < s->t_open) {
        s->t_open = now;
        if (s->fd >= 0 && (fstat(s->fd, &st) != 0 || st.st_nlink == 0))
            smp_close(s);
        if (s->fd < 0 && (s->fd = smp_open(path, NULL)) >= 0)
            s->have = 0;
    }
    if (s->fd >= 0) {
        if (pread(s->fd, &in, sizeof in, 0) == (ssize_t)sizeof in && (!s->have || in.seq != s->m.seq)
            && fabs((double)now - (double)in.beat) < (double)SMP_STALE_NS)
            smp_take(s, &in, now);
        s->live = s->have && fabs((double)now - (double)s->m.beat) < (double)SMP_STALE_NS;
        if (!s->live && !s->lost)
            smp_halt(s);
    }
    smp_period(s, now);
}
#endif

#endif
