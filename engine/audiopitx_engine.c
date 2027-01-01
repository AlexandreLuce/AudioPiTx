/*
 * audiopitx-engine : moteur audio d'AudioPiTx (Raspberry Pi + ADC I2S), indépendant des protocoles.
 *
 *   ADC (ALSA, S32) -> trame I2S recalée -> gain d'entrée
 *                   -> égaliseur paramétrique 4 bandes (plugin, ou bypass)
 *                   -> égaliseur graphique 10 bandes (plugin, ou bypass) -> filtres résonants, sirène, délai, écho
 *                   puis réverbération (plugins, ou bypass) -> gain général (sortie) -> flux audio commun
 *                   (plugin « Mixage » en service : départs et retours d'effets, au lieu de ces effets en série)
 *
 * Le flux commun (audiobus.h) est un anneau en mémoire partagée, /run/audiopitx/audio : stéréo, 24 bits utiles
 * dans des entiers 32 bits, horodaté. Le moteur l'écrit une seule fois ; VBAN (audiopitx-vban), Sendspin, DLNA,
 * Snapcast, l'écoute de la page web et les plugins le lisent chacun de leur côté, à leur rythme, et le
 * convertissent dans leur format. Le moteur n'envoie rien sur le réseau.
 *
 * - Gain d'entrée (-24 à +12 dB) : appliqué avant les vumètres d'entrée et l'égaliseur, même en bypass ; il
 *   rattrape une source trop faible (les cartes ADC n'ont pas de réglage de gain). Le voyant de saturation de
 *   l'entrée s'allume si la carte sature, ou si le gain fait dépasser la pleine échelle.
 * - Gain général (-24 à +12 dB, EQ_GAIN) : gain de sortie, appliqué en fin de chaîne, après tous les traitements et
 *   avant les vumètres de sortie, avec ou sans égaliseur, même en bypass. Jusqu'au moteur 2.7, il faisait partie de
 *   l'égaliseur paramétrique (sans effet plugin désactivé ou en bypass).
 * - Égaliseur paramétrique en service tant que le plugin « Égaliseur paramétrique » est activé (EQ_ON, écrit par la
 *   page web ; clé absente : en service, comme avant qu'il soit un plugin).
 * - Chaque bande : gain, fréquence, largeur (Q), « kill » (bande coupée à -40 dB) et bypass
 *   (bande neutre), réglages conservés. Bandes 1 et 4 : plateau ou cloche ; 2 et 3 : cloche.
 * - Lit la carte directement (sans dsnoop ni conversion) par périodes entières : le
 *   processus dort entre deux périodes au lieu de tourner en boucle.
 * - Réglages de l'égaliseur relus à chaud (fichier surveillé toutes les 5 ms), avec
 *   transitions lissées : pas de clic quand on tourne un bouton ou que l'on bascule le bypass.
 * - Égaliseur graphique 10 bandes (31 Hz à 16 kHz, une par octave, ±12 dB), en service tant que le plugin
 *   « Égaliseur 10 bandes » est activé (GEQ_ON, écrit par la page web), avec son propre bypass : les deux
 *   égaliseurs marchent ensemble ou séparément.
 * - Filtre résonant (passe-bas, passe-haut ou passe-bande, 12 ou 24 dB par octave, résonance réglable, gain),
 *   en service tant que le plugin « Filtre résonant » est activé (FLT_ON, écrit par la page web), avec son propre
 *   bypass. Filtre à variables d'état (intégrateurs trapézoïdaux) : il reste stable et sans « zip » quand on balaie
 *   la fréquence ou la résonance (bouton MIDI tourné vite) ; coefficients recalculés toutes les 32 trames.
 * - Écho et réverbération, en service tant que le plugin « Écho et réverbération » est activé (FX_ON, écrit par la
 *   page web), avec leur bypass commun (voir « Écho et réverbération ») : écho à bande (temps, répétitions,
 *   tonalité, ping-pong), réverbération à 8 lignes bouclées (taille, durée, amortissement, pré-délai). Les niveaux
 *   sont des envois : bypass ou niveau à zéro, la traîne s'éteint d'elle-même, puis plus rien n'est calculé.
 * - Sirène dub et sons 8 bits, tant que le plugin « Sirène dub » est activé (SIR_ON, écrit par la page web) : générés ici,
 *   seulement sur un geste, avant le délai et l'écho (voir « Sirène dub »).
 * - Synthé (plugin « Synthé », plugins/synth/synth.h) : note et réglages lus à chaque période dans le dossier du plugin, son
 *   ajouté à la voie de la sirène. Basse acid et boîte à rythmes Beat88 (plugins/bass33/bass33.h, plugins/beat88/beat88.h) : de
 *   même, avec leur séquenceur, compté en trames ; les instruments sont additionnés (ins_sum).
 *   Sampler (plugins/sampler/sampler.h) : de même ; ses sons et ses séquences, trop longs à lire dans la boucle audio, sont lus et
 *   vérifiés par un second fil, sans priorité temps réel, créé avant elle et qui dort le reste du temps.
 *   Relevé des niveaux, « proto » : version du bloc
 *   attendue de chacun (MAGIC de son .h) ; un plugin d'une autre version le dit, au lieu de rester muet sans raison.
 * - Mixage, en service tant que le plugin « Mixage » est activé (MIX_ON, écrit par la page web), avec son bypass : l'entrée
 *   son et la sirène deviennent deux voies (fader, coupure, un départ vers chaque effet), le filtre, le délai, l'écho et la
 *   réverbération quatre effets avec leur retour ; routage réglable (voir « Mixage »).
 * - Limiteur (LIM_ON, éteint par défaut), dernier traitement, après le gain général : retient les crêtes vraies à -1 dBTP au lieu
 *   de les couper net à 0 dBFS ; 1,4 à 1,8 ms de retard quand il est en service (voir « Limiteur »).
 * - Niveau de la sortie dans chaque bande des deux égaliseurs (indicateurs), calculé seulement tant qu'une
 *   page l'affiche (fichier témoin rafraîchi par la page web) ; en simple précision, quatre bandes à la fois
 *   (NEON sur les Pi 2 et suivants).
 * - Égaliseur paramétrique en bypass depuis plus de 10 s : plus calculé ; à son retour, ses filtres tournent
 *   0,1 s à blanc avant le fondu, pour repartir sans transitoire.
 * - Égaliseurs, filtre, écho et réverbération en bypass (traîne finie), gains d'entrée et de sortie nuls, limiteur éteint : les 24 bits de la carte
 *   passent tels quels, au bit près (« bitperfect » à 1 dans le relevé des niveaux). Sinon, le résultat (calculé en
 *   double) est arrondi à 24 bits.
 * - Trame I2S décalée d'un échantillon par le contrôleur du Pi (voies inversées, droite en avance) : reconnue sur
 *   le signal et corrigée avant tout traitement (voir « Trame I2S décalée »).
 * - Publie 20 fois par seconde les niveaux d'entrée et de sortie et ses compteurs dans un
 *   petit fichier JSON (tmpfs) lu par la page web : plus besoin d'un second lecteur audio.
 *
 * Compilation : gcc -O2 -Wall -pthread -o audiopitx-engine audiopitx_engine.c -lasound -lm
 *   (Raspberry Pi OS 32 bits sur Pi 2 ou 3 : ajouter -march=armv7-a -mfpu=neon-vfpv4 pour NEON, comme install.sh)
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
#ifndef MCL_ONFAULT
#define MCL_ONFAULT 4                                /* Linux 4.4 et plus */
#endif
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#include "audiobus.h"
#include "sampler_reader.h"
#include "watchdog.h"
#include "../plugins/synth/synth.h"
#include "../plugins/bass33/bass33.h"
#include "../plugins/beat88/beat88.h"
#if defined(__ARM_NEON) || defined(__ARM_NEON__)
#include <arm_neon.h>                                /* indicateurs de bandes : 4 filtres par instruction */
#endif

#define VERSION "2.19.0"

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

/* Mixage : voies, effets, et place du filtre résonant */
enum { MX_IN, MX_SIR, MX_CH };                       /* entrée son, sirène */
enum { MX_FLT, MX_DLY, MX_ECHO, MX_REV, MX_FX };     /* effets, dans l'ordre où l'un peut alimenter le suivant */
enum { MXF_SEND, MXF_IN, MXF_SIR };                  /* filtre : départ et retour, ou en série sur une voie */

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
    int    fx_on;               /* écho et réverbération en service : plugin « Écho et réverbération » activé (page) */
    int    fx_bypass;           /* écho et réverbération en bypass (envois coupés, traîne laissée s'éteindre) */
    double echo_level;          /* envoi vers l'écho, 0 à 100 % (100 % : premier écho au niveau du son) */
    double echo_time;           /* temps entre deux échos, ms */
    double echo_fb;             /* répétitions : contre-réaction, 0 à 95 % */
    double echo_tone;           /* tonalité : coupure du passe-bas des répétitions, Hz */
    int    echo_ping;           /* 1 = ping-pong (échos alternés à gauche et à droite) */
    double rev_level;           /* envoi vers la réverbération, 0 à 100 % (100 % : traîne aussi forte que le son) */
    double rev_size;            /* taille de la salle, 0 à 100 % */
    double rev_time;            /* durée de la réverbération (RT60 : -60 dB), s */
    double rev_damp;            /* amortissement des aigus, 0 à 100 % */
    double rev_pre;             /* pré-délai, ms */
    int    dly_on;              /* délai analogique en service : plugin « Délai analogique » activé (écrit par la page) */
    int    dly_bypass;          /* délai en bypass (son direct seul ; les répétitions déjà là s'éteignent d'elles-mêmes) */
    int    dly_mode;            /* DLY_TAPE (écho à bande) ou DLY_BBD (délai à puces) */
    double dly_time;            /* temps, ms */
    double dly_fb;              /* répétitions : contre-réaction, 0 à 110 % (au-delà de 100 % : auto-oscillation) */
    double dly_mix;             /* mélange : 0 % son direct seul, 50 % autant de l'un que de l'autre, 100 % retardé seul */
    double dly_tone;            /* tonalité : coupure du passe-bas de la boucle, Hz */
    double dly_low;             /* coupe-bas de la boucle, Hz */
    double dly_drive;           /* saturation de la boucle, 0 à 100 % */
    double dly_mod;             /* modulation (pleurage et scintillement, ou vibrato des puces), 0 à 100 % */
    int    flt_kill;            /* filtre 1 : kill, la bande qu'il laisse passer est retirée (voir flt_unit) */
    int    flt2_bypass;         /* filtre 2 (en série après le filtre 1) : mêmes réglages que le filtre 1 */
    int    flt2_type;
    int    flt2_slope;
    double flt2_freq;
    double flt2_res;
    double flt2_gain;
    int    flt2_kill;
    int    sir_on;              /* sirène dub en service : plugin « Sirène dub » activé (écrit par la page) */
    int    sir_wave;            /* oscillateur : SIR_SINE, SIR_TRI, SIR_SQUARE, SIR_SAW */
    double sir_pitch;           /* hauteur de base, Hz */
    int    sir_lfo;             /* forme de la modulation : LFO_SINE, LFO_TRI, LFO_SQUARE, LFO_UP, LFO_DOWN */
    double sir_rate;            /* vitesse de la modulation, Hz */
    double sir_depth;           /* profondeur de la modulation, demi-tons (de part et d'autre de la hauteur) */
    double sir_sweep;           /* glissé de hauteur pendant le relâchement, demi-tons (négatif : vers le grave) */
    double sir_attack;          /* attaque, ms */
    double sir_release;         /* relâchement, ms */
    double sir_tone;            /* tonalité : passe-bas de la sirène, Hz */
    double sir_level;           /* niveau, dBFS (crête de l'oscillateur) */
    int    chp_wave;            /* sons 8 bits (même plugin), son en cours : onde, CHP_P12 à CHP_METAL */
    double chp_pitch;           /* hauteur de départ, Hz */
    double chp_slide;           /* glissé de la hauteur du début à la fin du son, demi-tons */
    int    chp_seq;             /* motif : suite de notes jouée par le son (CHP_SEQ) */
    double chp_rate;            /* vitesse du motif, notes par seconde */
    double chp_len;             /* durée du son, ms */
    double chp_hold;            /* tenue : part de la durée à plein niveau, avant la descente, 0 à 100 % */
    double chp_level;           /* niveau, dBFS (crête), commun à tous les sons */
    int    chp_sel;             /* numéro du son choisi (0 : aucun) : pour l'affichage seulement */
    int    lim_on;              /* limiteur de sortie en service */
    int    mix_on;              /* mixage en service : plugin « Mixage » activé (écrit par la page) */
    int    mix_bypass;          /* mixage en bypass : effets en série, comme sans le plugin */
    double mix_level[MX_CH];    /* fader de chaque voie, dB (MIX_OFF : fermé) */
    int    mix_mute[MX_CH];     /* voie coupée, départs compris */
    double mix_send[MX_CH][MX_FX];   /* départ de chaque voie vers chaque effet, 0 à 100 % */
    int    mix_pre[MX_CH];      /* 1 = départs pris avant le fader */
    double mix_ret[MX_FX];      /* retour de chaque effet, dB (MIX_OFF : fermé) */
    int    mix_rmute[MX_FX];    /* retour coupé */
    int    mix_flt;             /* place du filtre : MXF_SEND, MXF_IN, MXF_SIR */
    int    mix_feed[MX_FX][MX_FX];   /* [a][b] = 1 : le retour de a part aussi dans l'effet b (b après a) */
} eq_t;

enum { FLT_LP, FLT_HP, FLT_BP, FLT_NOTCH };   /* FLT_NOTCH : kill du passe-bande seulement */
#define FLT_QMAX   12.0         /* Q à 100 % de résonance : bosse de +21,6 dB en passe-bas et passe-haut */
#define FLT_SUB    32           /* trames entre deux calculs des coefficients du filtre */
#define ECHO_MIN_MS  10.0       /* temps de l'écho */
#define ECHO_MAX_MS  2000.0
#define REV_PRE_MAX  250.0      /* pré-délai de la réverbération, ms */
enum { DLY_TAPE, DLY_BBD };
#define DLY_MIN_MS   10.0       /* temps du délai */
#define DLY_MAX_MS   2000.0
#define DLY_FB_MAX   110.0
enum { SIR_SINE, SIR_TRI, SIR_SQUARE, SIR_SAW };
enum { LFO_SINE, LFO_TRI, LFO_SQUARE, LFO_UP, LFO_DOWN };
#define SIR_LEVEL_MAX  (-3.0)   /* niveau le plus fort de la sirène et des sons 8 bits, dBFS */
enum { CHP_P12, CHP_P25, CHP_P50, CHP_TRI, CHP_NOISE, CHP_METAL, CHP_NWAVE };   /* impulsion 12,5, 25 et 50 %, triangle, bruits */
#define CHP_NSEQ       8        /* motifs des sons 8 bits */
#define CHP_NSEL       8        /* sons mémorisés par le plugin */
#define MIX_OFF        (-40.0)  /* fader ou retour tout en bas : fermé (silence) */
#define MIX_MAX        6.0
#define SIR_GATE_MAX_S 600.0    /* déclenchement maintenu le plus long accepté d'un client, s */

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
    1 /* paramétrique : en service si la page ne dit rien (EQ_ON absent) */,
    /* écho et réverbération : hors service, en bypass ; écho 20 %, 350 ms, 30 %, 6 kHz ; réverbération 25 %,
     * taille 60 %, 2 s, amortissement 40 %, pré-délai 20 ms */
    0, 1, 20.0, 350.0, 30.0, 6000.0, 0, 25.0, 60.0, 2.0, 40.0, 20.0,
    /* délai analogique : hors service, en bypass ; bande, 350 ms, répétitions 35 %, mélange 30 %, tonalité 4,5 kHz,
     * coupe-bas 80 Hz, saturation 20 %, modulation 20 % */
    0, 1, DLY_TAPE, 350.0, 35.0, 30.0, 4500.0, 80.0, 20.0, 20.0,
    /* kill du filtre 1 ; filtre 2 : en bypass, passe-haut 12 dB 150 Hz, résonance 25 %, gain 0 dB, sans kill */
    0, 1, FLT_HP, 0, 150.0, 25.0, 0.0, 0,
    /* sirène dub : hors service ; carré 600 Hz, modulation triangle 4 Hz ± 5 demi-tons, glissé -12 demi-tons,
     * attaque 5 ms, relâchement 600 ms, tonalité 6 kHz, -18 dBFS */
    0, SIR_SQUARE, 600.0, LFO_TRI, 4.0, 5.0, -12.0, 5.0, 600.0, 6000.0, -18.0,
    /* son 8 bits : carré 880 Hz, deux notes à 14 par seconde, 450 ms dont 15 % de tenue, -18 dBFS, premier son */
    CHP_P50, 880.0, 0.0, 1, 14.0, 450.0, 15.0, -18.0, 1,
    /* limiteur : éteint */
    0,
    /* mixage : hors service, en bypass ; faders et retours à 0 dB, départs fermés sauf sirène vers l'écho (50 %) et la
     * réverbération (30 %) ; départs après le fader, filtre en départ et retour, aucun effet dans un autre */
    0, 1, { 0.0, 0.0 }, { 0, 0 }, { { 0, 0, 0, 0 }, { 0, 0, 50.0, 30.0 } }, { 0, 0 }, { 0, 0, 0, 0 }, { 0, 0, 0, 0 },
    MXF_SEND, { { 0 } } };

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
    e->fx_on = e->fx_on ? 1 : 0;
    e->fx_bypass = e->fx_bypass ? 1 : 0;
    e->echo_level = clampd(e->echo_level, 0.0, 100.0);
    e->echo_time = clampd(e->echo_time, ECHO_MIN_MS, ECHO_MAX_MS);
    e->echo_fb = clampd(e->echo_fb, 0.0, 95.0);
    e->echo_tone = clampd(e->echo_tone, 500.0, fmin(20000.0, fs * 0.45));
    e->echo_ping = e->echo_ping ? 1 : 0;
    e->rev_level = clampd(e->rev_level, 0.0, 100.0);
    e->rev_size = clampd(e->rev_size, 0.0, 100.0);
    e->rev_time = clampd(e->rev_time, 0.2, 10.0);
    e->rev_damp = clampd(e->rev_damp, 0.0, 100.0);
    e->rev_pre = clampd(e->rev_pre, 0.0, REV_PRE_MAX);
    e->dly_on = e->dly_on ? 1 : 0;
    e->dly_bypass = e->dly_bypass ? 1 : 0;
    e->dly_mode = e->dly_mode == DLY_BBD ? DLY_BBD : DLY_TAPE;
    e->dly_time = clampd(e->dly_time, DLY_MIN_MS, DLY_MAX_MS);
    e->dly_fb = clampd(e->dly_fb, 0.0, DLY_FB_MAX);
    e->dly_mix = clampd(e->dly_mix, 0.0, 100.0);
    e->dly_tone = clampd(e->dly_tone, 500.0, fmin(20000.0, fs * 0.45));
    e->dly_low = clampd(e->dly_low, 20.0, 1000.0);
    e->dly_drive = clampd(e->dly_drive, 0.0, 100.0);
    e->dly_mod = clampd(e->dly_mod, 0.0, 100.0);
    e->flt_kill = e->flt_kill ? 1 : 0;
    e->flt2_bypass = e->flt2_bypass ? 1 : 0;
    e->flt2_type = e->flt2_type == FLT_LP || e->flt2_type == FLT_BP ? e->flt2_type : FLT_HP;
    e->flt2_slope = e->flt2_slope ? 1 : 0;
    e->flt2_freq = clampd(e->flt2_freq, 20.0, fmin(20000.0, fs * 0.45));
    e->flt2_res = clampd(e->flt2_res, 0.0, 100.0);
    e->flt2_gain = clampd(e->flt2_gain, -24.0, 12.0);
    e->flt2_kill = e->flt2_kill ? 1 : 0;
    e->sir_on = e->sir_on ? 1 : 0;
    e->sir_wave = e->sir_wave >= SIR_SINE && e->sir_wave <= SIR_SAW ? e->sir_wave : SIR_SQUARE;
    e->sir_pitch = clampd(e->sir_pitch, 30.0, fmin(5000.0, fs * 0.2));
    e->sir_lfo = e->sir_lfo >= LFO_SINE && e->sir_lfo <= LFO_DOWN ? e->sir_lfo : LFO_TRI;
    e->sir_rate = clampd(e->sir_rate, 0.05, 40.0);
    e->sir_depth = clampd(e->sir_depth, 0.0, 24.0);
    e->sir_sweep = clampd(e->sir_sweep, -36.0, 36.0);
    e->sir_attack = clampd(e->sir_attack, 1.0, 2000.0);
    e->sir_release = clampd(e->sir_release, 5.0, 8000.0);
    e->sir_tone = clampd(e->sir_tone, 200.0, fmin(20000.0, fs * 0.45));
    e->sir_level = clampd(e->sir_level, -60.0, SIR_LEVEL_MAX);
    e->chp_wave = e->chp_wave >= 0 && e->chp_wave < CHP_NWAVE ? e->chp_wave : CHP_P50;
    e->chp_pitch = clampd(e->chp_pitch, 30.0, 5000.0);
    e->chp_slide = clampd(e->chp_slide, -48.0, 48.0);
    e->chp_seq = e->chp_seq >= 0 && e->chp_seq < CHP_NSEQ ? e->chp_seq : 0;
    e->chp_rate = clampd(e->chp_rate, 1.0, 40.0);
    e->chp_len = clampd(e->chp_len, 20.0, 3000.0);
    e->chp_hold = clampd(e->chp_hold, 0.0, 100.0);
    e->chp_level = clampd(e->chp_level, -60.0, SIR_LEVEL_MAX);
    e->chp_sel = e->chp_sel >= 0 && e->chp_sel <= CHP_NSEL ? e->chp_sel : 0;
    e->lim_on = e->lim_on ? 1 : 0;
    e->mix_on = e->mix_on ? 1 : 0;
    e->mix_bypass = e->mix_bypass ? 1 : 0;
    for (i = 0; i < MX_CH; i++) {
        int j;
        e->mix_level[i] = clampd(e->mix_level[i], MIX_OFF, MIX_MAX);
        e->mix_mute[i] = e->mix_mute[i] ? 1 : 0;
        e->mix_pre[i] = e->mix_pre[i] ? 1 : 0;
        for (j = 0; j < MX_FX; j++)
            e->mix_send[i][j] = clampd(e->mix_send[i][j], 0.0, 100.0);
    }
    for (i = 0; i < MX_FX; i++) {
        int j;
        e->mix_ret[i] = clampd(e->mix_ret[i], MIX_OFF, MIX_MAX);
        e->mix_rmute[i] = e->mix_rmute[i] ? 1 : 0;
        for (j = 0; j < MX_FX; j++)                  /* jamais vers lui-même ni en arrière : pas de boucle possible */
            e->mix_feed[i][j] = j > i && e->mix_feed[i][j] ? 1 : 0;
    }
    e->mix_flt = e->mix_flt == MXF_IN || e->mix_flt == MXF_SIR ? e->mix_flt : MXF_SEND;
}

/* Clés du mixage : MIX_<voie>_LEVEL, _MUTE, _PRE et _<effet> (départ) ; MIX_<effet>_RET, _MUTE et _<effet> (l'un dans
 * l'autre) ; MIX_FLT_POS (place du filtre). Voies : IN, SIR ; effets : FLT, DLY, ECHO, REV. */
static const char *const MX_CN[MX_CH] = { "IN", "SIR" }, *const MX_FN[MX_FX] = { "FLT", "DLY", "ECHO", "REV" };

static void mix_key(eq_t *e, const char *k, double d)    /* k : la clé, sans « MIX_ » */
{
    const char *p = strchr(k, '_');
    int i, j;
    if (!strcmp(k, "ON"))      { e->mix_on = d != 0; return; }
    if (!strcmp(k, "BYPASS"))  { e->mix_bypass = d != 0; return; }
    if (!strcmp(k, "FLT_POS")) { e->mix_flt = (int)lrint(clampd(d, -1, 9)); return; }
    if (!p)
        return;
    for (i = 0; i < MX_CH; i++) {
        if (strlen(MX_CN[i]) != (size_t)(p - k) || strncmp(k, MX_CN[i], p - k))
            continue;
        if (!strcmp(p, "_LEVEL"))     e->mix_level[i] = d;
        else if (!strcmp(p, "_MUTE")) e->mix_mute[i] = d != 0;
        else if (!strcmp(p, "_PRE"))  e->mix_pre[i] = d != 0;
        else
            for (j = 0; j < MX_FX; j++)
                if (!strcmp(p + 1, MX_FN[j]))
                    e->mix_send[i][j] = d;
        return;
    }
    for (i = 0; i < MX_FX; i++) {
        if (strlen(MX_FN[i]) != (size_t)(p - k) || strncmp(k, MX_FN[i], p - k))
            continue;
        if (!strcmp(p, "_RET"))       e->mix_ret[i] = d;
        else if (!strcmp(p, "_MUTE")) e->mix_rmute[i] = d != 0;
        else
            for (j = 0; j < MX_FX; j++)
                if (!strcmp(p + 1, MX_FN[j]))
                    e->mix_feed[i][j] = d != 0;
        return;
    }
}

/* Fichier KEY=VALUE (IN_GAIN, EQ_BYPASS, EQ_GAIN, EQ_B1_GAIN, EQ_B1_FREQ, EQ_B1_Q, EQ_B1_KILL, EQ_B1_BYPASS,
 * EQ_B1_SHELF..., GEQ_ON, GEQ_BYPASS, GEQ_1 à GEQ_10, FLT_ON, FLT_BYPASS, FLT_TYPE, FLT_SLOPE, FLT_FREQ, FLT_RES,
 * FLT_GAIN, EQ_ON, FX_ON, FX_BYPASS, ECHO_LEVEL, ECHO_TIME, ECHO_FB, ECHO_TONE, ECHO_PING, REV_LEVEL, REV_SIZE,
 * REV_TIME, REV_DAMP, REV_PRE, DLY_ON, DLY_BYPASS, DLY_MODE, DLY_TIME, DLY_FB, DLY_MIX, DLY_TONE, DLY_LOW, DLY_DRIVE,
 * DLY_MOD, FLT_KILL, FLT2_BYPASS, FLT2_TYPE, FLT2_SLOPE, FLT2_FREQ, FLT2_RES, FLT2_GAIN, FLT2_KILL, SIR_ON, SIR_WAVE,
 * SIR_PITCH, SIR_LFO, SIR_RATE, SIR_DEPTH, SIR_SWEEP, SIR_ATTACK, SIR_RELEASE, SIR_TONE, SIR_LEVEL, CHP_WAVE,
 * CHP_PITCH, CHP_SLIDE, CHP_SEQ, CHP_RATE, CHP_LEN, CHP_HOLD, CHP_LEVEL, CHP_SEL,
 * LIM_ON, MIX_... : voir mix_key).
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
        else if (!strcmp(k, "FX_ON"))      e->fx_on = d != 0;
        else if (!strcmp(k, "FX_BYPASS"))  e->fx_bypass = d != 0;
        else if (!strcmp(k, "ECHO_LEVEL")) e->echo_level = d;
        else if (!strcmp(k, "ECHO_TIME"))  e->echo_time = d;
        else if (!strcmp(k, "ECHO_FB"))    e->echo_fb = d;
        else if (!strcmp(k, "ECHO_TONE"))  e->echo_tone = d;
        else if (!strcmp(k, "ECHO_PING"))  e->echo_ping = d != 0;
        else if (!strcmp(k, "REV_LEVEL"))  e->rev_level = d;
        else if (!strcmp(k, "REV_SIZE"))   e->rev_size = d;
        else if (!strcmp(k, "REV_TIME"))   e->rev_time = d;
        else if (!strcmp(k, "REV_DAMP"))   e->rev_damp = d;
        else if (!strcmp(k, "REV_PRE"))    e->rev_pre = d;
        else if (!strcmp(k, "DLY_ON"))     e->dly_on = d != 0;
        else if (!strcmp(k, "DLY_BYPASS")) e->dly_bypass = d != 0;
        else if (!strcmp(k, "DLY_MODE"))   e->dly_mode = (int)lrint(d);
        else if (!strcmp(k, "DLY_TIME"))   e->dly_time = d;
        else if (!strcmp(k, "DLY_FB"))     e->dly_fb = d;
        else if (!strcmp(k, "DLY_MIX"))    e->dly_mix = d;
        else if (!strcmp(k, "DLY_TONE"))   e->dly_tone = d;
        else if (!strcmp(k, "DLY_LOW"))    e->dly_low = d;
        else if (!strcmp(k, "DLY_DRIVE"))  e->dly_drive = d;
        else if (!strcmp(k, "DLY_MOD"))    e->dly_mod = d;
        else if (!strcmp(k, "FLT_KILL"))   e->flt_kill = d != 0;
        else if (!strcmp(k, "FLT2_BYPASS")) e->flt2_bypass = d != 0;
        else if (!strcmp(k, "FLT2_TYPE"))  e->flt2_type = (int)lrint(d);
        else if (!strcmp(k, "FLT2_SLOPE")) e->flt2_slope = d != 0;
        else if (!strcmp(k, "FLT2_FREQ"))  e->flt2_freq = d;
        else if (!strcmp(k, "FLT2_RES"))   e->flt2_res = d;
        else if (!strcmp(k, "FLT2_GAIN"))  e->flt2_gain = d;
        else if (!strcmp(k, "FLT2_KILL"))  e->flt2_kill = d != 0;
        else if (!strcmp(k, "SIR_ON"))     e->sir_on = d != 0;
        else if (!strcmp(k, "SIR_WAVE"))   e->sir_wave = (int)lrint(d);
        else if (!strcmp(k, "SIR_PITCH"))  e->sir_pitch = d;
        else if (!strcmp(k, "SIR_LFO"))    e->sir_lfo = (int)lrint(d);
        else if (!strcmp(k, "SIR_RATE"))   e->sir_rate = d;
        else if (!strcmp(k, "SIR_DEPTH"))  e->sir_depth = d;
        else if (!strcmp(k, "SIR_SWEEP"))  e->sir_sweep = d;
        else if (!strcmp(k, "SIR_ATTACK")) e->sir_attack = d;
        else if (!strcmp(k, "SIR_RELEASE")) e->sir_release = d;
        else if (!strcmp(k, "SIR_TONE"))   e->sir_tone = d;
        else if (!strcmp(k, "SIR_LEVEL"))  e->sir_level = d;
        else if (!strcmp(k, "CHP_WAVE"))   e->chp_wave = (int)lrint(d);
        else if (!strcmp(k, "CHP_PITCH"))  e->chp_pitch = d;
        else if (!strcmp(k, "CHP_SLIDE"))  e->chp_slide = d;
        else if (!strcmp(k, "CHP_SEQ"))    e->chp_seq = (int)lrint(d);
        else if (!strcmp(k, "CHP_RATE"))   e->chp_rate = d;
        else if (!strcmp(k, "CHP_LEN"))    e->chp_len = d;
        else if (!strcmp(k, "CHP_HOLD"))   e->chp_hold = d;
        else if (!strcmp(k, "CHP_LEVEL"))  e->chp_level = d;
        else if (!strcmp(k, "CHP_SEL"))    e->chp_sel = (int)lrint(d);
        else if (!strcmp(k, "LIM_ON"))     e->lim_on = d != 0;
        else if (!strncmp(k, "MIX_", 4))   mix_key(e, k + 4, d);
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
typedef struct { double z1, z2, x1, x2, y1, y2; } bq_t;     /* mémoire ; deux dernières trames d'entrée et de sortie (x1, y1 : la dernière) */
enum { LOWSHELF, PEAK, HIGHSHELF, BANDPASS, LOWPASS, HIGHPASS };

/* Filtres du « Audio EQ Cookbook » (R. Bristow-Johnson) ; plateaux réglés par Q (0,71 = pente S 1). Égaliseurs : design_eq(). */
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

/* |H|² du filtre analogique d'une bande d'égaliseur : cloche ou plateau de gain db = 40 log10(A) à x fois sa fréquence. */
static double eq_h2(int type, double A, double q, double x)
{
    const double x2 = x * x;
    double e, n, m;
    if (type == PEAK) {
        e = (1 - x2) * (1 - x2);
        return (e + x2 * A * A / (q * q)) / (e + x2 / (A * A * q * q));
    }
    e = A * x2 / (q * q);
    n = (A - x2) * (A - x2) + e;                     /* plateau grave ; aigu : les deux facteurs échangés */
    m = (1 - A * x2) * (1 - A * x2) + e;
    return type == LOWSHELF ? A * A * n / m : A * A * m / n;
}

#define EQ_FIT      8               /* fréquences d'ajustement */
#define EQ_FIT_MIN  (1.0 / 500.0)   /* f / fs en dessous de quoi la transformation bilinéaire suffit (< 0,01 dB) */

/* Cloches et plateaux des égaliseurs, au plus près de leur courbe analogique jusqu'à 20 kHz. La transformation bilinéaire
 * de design() écrase les aigus contre fs/2 : cloche de 12 dB à 16 kHz, 7 dB de moins que prévu à 20 kHz en 44,1 kHz, et
 * 1,2 dB en 96 kHz. Ici (méthode de M. Vicanek, « Matched Second Order Digital Filters ») : pôles du
 * filtre analogique, exacts, et numérateur ajusté sur |H|² (moindres carrés, exact en continu). Écart, tous réglages
 * permis : 0,04 dB au plus dès 88,2 kHz, 0,6 dB en 44,1 kHz (voir test_filtres). Le filtre calculé est celui des deux
 * sens (renforcer, atténuer) dont les pôles sont les plus bas ; l'autre est son inverse exact : +6 dB puis -6 dB
 * s'annulent. */
static coef_t design_eq(int type, double fs, double f, double db, double q)
{
    const int up = type == HIGHSHELF ? db < 0 : db > 0;      /* sens calculé ; sinon : son inverse */
    const double A = pow(10.0, (type == HIGHSHELF ? -fabs(db) : fabs(db)) / 40.0), w0 = 2.0 * M_PI * f / fs;
    const double top = fmin(20000.0, 0.49 * fs), lo = fmin(f, top) / 8.0, step = pow(top / lo, 1.0 / (EQ_FIT - 1));
    double wp, d, e, a1, a2, A0, A1, A2, s11 = 0, s12 = 0, s22 = 0, t1 = 0, t2 = 0, det, B1, B2, w, z, b0, b1, b2, h = lo;
    int i;

    if (db == 0.0 || f < EQ_FIT_MIN * fs)            /* 0 dB : neutre (numérateur = dénominateur) */
        return design(type, fs, f, db, q);
    wp = type == PEAK ? w0 : type == LOWSHELF ? w0 / sqrt(A) : w0 * sqrt(A);     /* pôles : fréquence et amortissement */
    d = 1.0 / (2.0 * (type == PEAK ? q * A : q));
    e = exp(-d * wp);
    a1 = -2.0 * e * (d <= 1.0 ? cos(sqrt(1.0 - d * d) * wp) : cosh(sqrt(d * d - 1.0) * wp));
    a2 = e * e;
    /* |A|² et |B|² sur la base 1 - u, u = sin²(w/2), v = 4 u (1 - u) */
    A0 = (1 + a1 + a2) * (1 + a1 + a2);
    A1 = (1 - a1 + a2) * (1 - a1 + a2);
    A2 = -4.0 * a2;
    z = eq_h2(type, A, q, 0.0) * A0;                 /* |B|² en continu, exact */
    for (i = 0; i < EQ_FIT; i++, h *= step) {
        double u = sin(M_PI * h / fs), v, t, r;
        u *= u;
        v = 4.0 * u * (1.0 - u);
        t = eq_h2(type, A, q, h / f) * (A0 * (1.0 - u) + A1 * u + A2 * v);       /* |B|² voulu */
        r = (t - z * (1.0 - u)) / t;
        u /= t;
        v /= t;
        s11 += u * u; s12 += u * v; s22 += v * v; t1 += u * r; t2 += v * r;
    }
    det = s11 * s22 - s12 * s12;
    B1 = (t1 * s22 - t2 * s12) / det;
    B2 = (t2 * s11 - t1 * s12) / det;
    w = 0.5 * (sqrt(z) + sqrt(fmax(0.0, B1)));
    if (!(B1 >= 0.0) || !(w * w + B2 > 0.0))         /* pas de numérateur réel (kill de l'aigu vers 13 kHz, Q 2, en 96 kHz) : filtre d'origine */
        return design(type, fs, f, db, q);
    b0 = 0.5 * (w + sqrt(w * w + B2));
    b1 = 0.5 * (sqrt(z) - sqrt(B1));
    b2 = -B2 / (4.0 * b0);
    if (up)
        return (coef_t){ b0, b1, b2, a1, a2 };
    if (!(fabs(b2 / b0) < 1.0) || !(fabs(b1 / b0) < 1.0 + b2 / b0))      /* inverse instable : idem */
        return design(type, fs, f, db, q);
    return (coef_t){ 1.0 / b0, a1 / b0, a2 / b0, b1 / b0, b2 / b0 };
}

/* Forme directe transposée II, en double : stable et silencieuse même à 30 Hz / 96 kHz. */
static inline double biquad(const coef_t *c, bq_t *s, double x)
{
    double y = c->b0 * x + s->z1;
    s->z1 = c->b1 * x - c->a1 * y + s->z2;
    s->z2 = c->b2 * x - c->a2 * y;
    return y;
}

/* Deux dernières trames d'un bloc : a la dernière, b la précédente. */
static inline void bq_seen(double *a, double *b, const double *x, int n)
{
    *b = n > 1 ? x[n - 2] : *a;
    *a = x[n - 1];
}

/* Coefficients changés en cours de lecture : la mémoire z1, z2 a été calculée avec les anciens et ferait sauter la sortie (un
 * claquement, d'autant plus fort que plusieurs bandes bougent ensemble : préréglage). Elle est refaite avec les nouveaux à
 * partir du son lui-même, comme si le filtre était en forme directe I. */
static void bq_adapt(const coef_t *c, bq_t *s)
{
    s->z1 = c->b1 * s->x1 - c->a1 * s->y1 + c->b2 * s->x2 - c->a2 * s->y2;
    s->z2 = c->b2 * s->x1 - c->a2 * s->y1;
}

/* Bande à 0 dB, pas calculée : sa sortie est son entrée. Quand elle repart, sa mémoire suit donc le son qui la traverse. */
static void bq_through(bq_t *s, double x1, double x2)
{
    s->x1 = s->y1 = x1;
    s->x2 = s->y2 = x2;
}

/* Même filtre sur un bloc des deux voies, en place (mêmes opérations que biquad()).
 * Les deux voies sont indépendantes : calculées ensemble, le processeur (Cortex-A7 du Pi 2, sans
 * exécution dans le désordre) n'attend plus chaque résultat avant le suivant. */
static void biquad_block2(const coef_t *c, bq_t *sl, bq_t *sr, double *xl, double *xr, int n)
{
    const double b0 = c->b0, b1 = c->b1, b2 = c->b2, a1 = c->a1, a2 = c->a2;
    double l1 = sl->z1, l2 = sl->z2, r1 = sr->z1, r2 = sr->z2;
    int i;
    bq_seen(&sl->x1, &sl->x2, xl, n);
    bq_seen(&sr->x1, &sr->x2, xr, n);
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
    bq_seen(&sl->y1, &sl->y2, xl, n);
    bq_seen(&sr->y1, &sr->y2, xr, n);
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
        else if (type == FLT_BP) { xl[i] = k * lv1; xr[i] = k * rv1; }
        else                     { xl[i] = u - k * lv1; xr[i] = v - k * rv1; }
    }
    sl->s1 = l1; sl->s2 = l2;
    sr->s1 = r1; sr->s2 = r2;
}

#define BLOCK 256               /* trames traitées d'un coup (process découpe en blocs) */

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

/* ------------------------------------------------------------------ Filtre résonant double
 *
 * Deux filtres en série (filtre 1 puis filtre 2), chacun avec type, pente, fréquence, résonance, gain, bypass et
 * kill. Le kill retire la bande que le filtre laisse passer, façon isolateur de DJ : passe-bas -> passe-haut de même
 * pente et de même fréquence, passe-haut -> passe-bas, passe-bande -> réjecteur de même largeur. Le filtre du kill est
 * de Butterworth (sans la bosse de la résonance) : une coupure franche, sans sifflement. Il n'est calculé que le kill
 * enclenché (et le temps du fondu) : il tourne d'abord FLT_KWARM s à blanc, puis un fondu de FLT_KFADE s passe du
 * filtre au kill, sans clic. Kill tenu : le filtre lui-même n'est plus calculé (il ne s'entend pas) ; au relâchement,
 * il tourne de même FLT_KWARM s à blanc avant le fondu inverse. Un kill tenu ne coûte donc pas plus que le filtre. */
#define FLT_KWARM  0.006
#define FLT_KFADE  0.012

typedef struct { int bypass, type, slope, kill; double freq, res, gain; } fset_t;
typedef struct {
    fset_t cur;             /* réglage appliqué (fréquence, résonance, gain lissés) */
    svs_t  st[2][2];        /* état [voie][étage] */
    svs_t  kst[2][2];       /* état du filtre du kill */
    svf_t  c[2], kc[2];     /* coefficients des deux étages, et du kill */
    double mix;             /* 0 = bypass (ou changement de type en cours), 1 = filtre */
    double kmix;            /* 0 = filtre, 1 = kill */
    double glin;            /* gain linéaire appliqué en fin de tranche précédente */
    long   kwarm;           /* trames calculées à blanc par le filtre du kill */
    long   mwarm;           /* trames calculées par le filtre lui-même depuis sa remise en route (kill relâché) */
    int    dirty;           /* coefficients à recalculer */
} fltu_t;

static fset_t fset(const eq_t *e, int i)
{
    if (i == 0)
        return (fset_t){ e->flt_bypass, e->flt_type, e->flt_slope, e->flt_kill, e->flt_freq, e->flt_res, e->flt_gain };
    return (fset_t){ e->flt2_bypass, e->flt2_type, e->flt2_slope, e->flt2_kill, e->flt2_freq, e->flt2_res, e->flt2_gain };
}

static void fltu_init(fltu_t *u, const fset_t *t, int on)
{
    memset(u, 0, sizeof *u);
    u->cur = *t;
    u->mix = t->bypass || !on ? 0.0 : 1.0;
    u->kmix = u->mix && t->kill ? 1.0 : 0.0;
    u->kwarm = u->kmix ? (long)1e9 : 0;
    u->mwarm = u->kmix ? 0 : (long)1e9;
    u->glin = pow(10.0, t->gain / 20.0);
    u->dirty = 1;
}

static void fltu_design(fltu_t *u, double fs)
{
    double q[2];
    flt_q(u->cur.type, u->cur.slope, u->cur.res, q);
    u->c[0] = svf_coef(fs, u->cur.freq, q[0]);
    u->c[1] = svf_coef(fs, u->cur.freq, q[1]);
    if (u->cur.type == FLT_BP)                       /* réjecteur : même largeur que le passe-bande */
        u->kc[0] = u->c[0];
    else {
        flt_q(u->cur.type, u->cur.slope, 0.0, q);
        u->kc[0] = svf_coef(fs, u->cur.freq, q[0]);
        u->kc[1] = svf_coef(fs, u->cur.freq, q[1]);
    }
    u->dirty = 0;
}

/* Un filtre sur n trames, en place sur y. on : plugin activé. Renvoie 1 s'il a modifié le son. */
static int flt_unit(fltu_t *u, const fset_t *t, int on, double fs, double tau, double (*y)[BLOCK], int n)
{
    const double ks = 1.0 - exp(-FLT_SUB / tau), fstep = n / (0.020 * fs), kstep = n / (FLT_KFADE * fs);
    double f0, f1, k0, k1, x[2][BLOCK], w[2][BLOCK];
    int want = on && !t->bypass, retype = u->cur.type != t->type || u->cur.slope != t->slope, kw, kon, mon, s0, ch, i;

    /* type ou pente changés : le filtre repasse par le bypass (fondu de 20 ms vers le son qui lui arrive), change,
     * puis revient ; sinon fondu vers l'état demandé */
    if (retype && u->mix == 0.0) {
        u->cur.type = t->type;
        u->cur.slope = t->slope;
        memset(u->st, 0, sizeof u->st);
        memset(u->kst, 0, sizeof u->kst);
        u->kwarm = 0;
        u->mwarm = (long)1e9;
        u->dirty = 1;
        retype = 0;
    }
    f0 = u->mix;
    f1 = want && !retype ? fmin(1.0, f0 + fstep) : fmax(0.0, f0 - fstep);
    if (f0 == 0.0 && f1 == 0.0) {                    /* hors service : réglages suivis sans lissage, état à zéro */
        u->cur.freq = t->freq;
        u->cur.res = t->res;
        u->cur.gain = t->gain;
        u->glin = pow(10.0, u->cur.gain / 20.0);
        memset(u->st, 0, sizeof u->st);
        memset(u->kst, 0, sizeof u->kst);
        u->kmix = 0.0;
        u->kwarm = 0;
        u->mwarm = (long)1e9;
        u->dirty = 1;
        return 0;
    }
    kw = t->kill && want && !retype;
    k0 = u->kmix;
    if (kw)
        k1 = u->kwarm >= (long)(FLT_KWARM * fs) ? fmin(1.0, k0 + kstep) : k0;
    else                                             /* relâché : le filtre se réchauffe d'abord s'il était arrêté */
        k1 = k0 == 1.0 && u->mwarm < (long)(FLT_KWARM * fs) ? k0 : fmax(0.0, k0 - kstep);
    kon = kw || k0 != 0.0 || k1 != 0.0;              /* filtre du kill calculé */
    mon = !(kw && k0 == 1.0 && k1 == 1.0);           /* filtre lui-même calculé (pas pendant un kill tenu) */
    if (!kon) {
        memset(u->kst, 0, sizeof u->kst);
        u->kwarm = 0;
    }
    if (!mon) {
        memset(u->st, 0, sizeof u->st);
        u->mwarm = 0;
    }
    for (ch = 0; ch < 2; ch++)
        for (i = 0; i < n; i++)
            x[ch][i] = w[ch][i] = y[ch][i] + 1e-18;
    for (s0 = 0; s0 < n; s0 += FLT_SUB) {
        int len = n - s0 < FLT_SUB ? n - s0 : FLT_SUB, two = u->cur.slope, type = u->cur.type;
        double gl0 = u->glin, gl1;
        if (approach_log(&u->cur.freq, t->freq, ks) | approach(&u->cur.res, t->res, ks, 0.01))
            u->dirty = 1;
        if (approach(&u->cur.gain, t->gain, ks, 0.005))
            u->glin = pow(10.0, u->cur.gain / 20.0);
        gl1 = u->glin;
        if (u->dirty)
            fltu_design(u, fs);
        if (mon) {
            svf_block2(&u->c[0], type, &u->st[0][0], &u->st[1][0], x[0] + s0, x[1] + s0, len);
            if (two)
                svf_block2(&u->c[1], type, &u->st[0][1], &u->st[1][1], x[0] + s0, x[1] + s0, len);
        }
        if (kon) {
            int kt = type == FLT_LP ? FLT_HP : type == FLT_HP ? FLT_LP : FLT_NOTCH;
            svf_block2(&u->kc[0], kt, &u->kst[0][0], &u->kst[1][0], w[0] + s0, w[1] + s0, len);
            if (two && kt != FLT_NOTCH)
                svf_block2(&u->kc[1], kt, &u->kst[0][1], &u->kst[1][1], w[0] + s0, w[1] + s0, len);
            if (k0 == 1.0 && k1 == 1.0)              /* kill seul (tenu, ou filtre qui se réchauffe) */
                for (ch = 0; ch < 2; ch++)
                    memcpy(x[ch] + s0, w[ch] + s0, len * sizeof(double));
            else
                for (ch = 0; ch < 2; ch++)
                    for (i = s0; i < s0 + len; i++)
                        x[ch][i] += (w[ch][i] - x[ch][i]) * (k0 + (k1 - k0) * (i + 1.0) / n);
        }
        if (gl0 == gl1 && f0 == 1.0 && f1 == 1.0) {  /* cas courant : réglage stable, filtre en service */
            for (ch = 0; ch < 2; ch++)
                for (i = s0; i < s0 + len; i++)
                    y[ch][i] = x[ch][i] * gl1;
        } else
            for (ch = 0; ch < 2; ch++)
                for (i = s0; i < s0 + len; i++) {
                    double g = gl0 + (gl1 - gl0) * (i - s0 + 1.0) / len, mx = f0 + (f1 - f0) * (i + 1.0) / n;
                    y[ch][i] += (x[ch][i] * g - y[ch][i]) * mx;
                }
    }
    if (kw && u->kwarm < (long)(FLT_KWARM * fs))
        u->kwarm += n;
    if (mon && u->mwarm < (long)(FLT_KWARM * fs))
        u->mwarm += n;
    u->mix = f1;
    u->kmix = k1;
    return 1;
}

/* ------------------------------------------------------------------ Sirène dub
 *
 * Générateur ajouté au son après les filtres, avant le délai et l'écho : la sirène part dans les répétitions, comme
 * une sirène branchée sur une voie de la table de mixage, envoyée vers l'écho. Oscillateur (sinus, triangle, carré
 * et dent de scie sans repliement : PolyBLEP), hauteur modulée par un oscillateur lent (sinus, triangle, carré,
 * rampe montante ou descendante) de part et d'autre de la hauteur de base, en demi-tons ; glissé de hauteur pendant
 * le relâchement ; attaque linéaire, relâchement exponentiel (-60 dB au bout du temps réglé, puis fin 8 fois plus
 * rapide) ; passe-bas de tonalité 12 dB. Niveau : crête de l'oscillateur (le carré filtré déborde d'environ 1 dB).
 * Hauteur, niveau et tonalité lissés (~20 ms) : tourner un bouton pendant qu'elle sonne ne fait aucun clic.
 * Déclenchement : fichier RUN_DIR/siren écrit par la page (« 1 <échéance> » ou « 0 »), relu à chaque période ;
 * l'échéance (CLOCK_MONOTONIC, ns ; 0 = maintenu) coupe la sirène si le client qui la tient disparaît. Rien n'est
 * calculé tant qu'elle se tait : le son reste alors identique au bit près. */
#define SIR_CTL  16             /* trames entre deux calculs de la hauteur (modulation, glissé) */

/* Sons 8 bits, joués par la même voie que la sirène (donc aussi envoyés dans le délai et l'écho) : une voix, comme sur
 * les puces des consoles 8 bits. Impulsion de 12,5, 25 ou 50 % (PolyBLEP), triangle en 32 marches, bruit d'un registre à
 * décalage de 15 bits, long (souffle, explosion) ou court (93 pas : métallique) ; volume en 15 pas. Un son : hauteur de
 * départ, glissé jusqu'à la fin, motif (notes en demi-tons, joué une fois ou en boucle), durée et tenue à plein niveau
 * avant la descente. Réglages pris au déclenchement ; seul le niveau est suivi pendant le son. Un nouveau son coupe le
 * précédent ; amplitude lissée (~0,7 ms), donc sans claquement.
 * Son maintenu : rejoué du début dès qu'il finit, sans silence ni saut de phase ; tous ses réglages sont suivis, une
 * nouvelle onde après un bref creux (~5 ms). Arrêté, il s'éteint en quelques millisecondes.
 * Déclenchement : fichier RUN_DIR/chip écrit par la page après les réglages du son : « <instant de la demande> » (joué une
 * fois), « <instant> <échéance> » (maintenu jusque-là) ou « 0 » (arrêt). */
#define CHP_REST (-128)         /* silence dans un motif */
static const struct { int n, loop; signed char st[12]; } CHP_SEQ[CHP_NSEQ] = {
    { 1, 0, { 0 } },                                                /* une note */
    { 2, 0, { 0, 7 } },                                             /* deux notes */
    { 7, 0, { 0, 4, 7, 12, 16, 19, 24 } },                          /* montée */
    { 4, 0, { 0, -4, -7, -12 } },                                   /* chute */
    { 11, 0, { 0, CHP_REST, 0, 0, 4, 4, 7, 7, CHP_REST, 4, 12 } },  /* fanfare */
    { 3, 1, { 0, 4, 7 } },                                          /* arpège, en boucle */
    { 2, 1, { 0, 12 } },                                            /* alternance d'octaves, en boucle */
    { 8, 1, { 0, 12, -5, 7, 3, 15, -9, 10 } },                      /* ordinateur, en boucle */
};

typedef struct {
    int      act;           /* en calcul */
    int      loop;          /* maintenu : rejoué jusqu'à l'arrêt */
    int      wave, seq;     /* réglages du son, pris au déclenchement */
    double   pitch, slide, rate, hold;
    long     pos, len;      /* trames jouées, durée */
    int      semi;          /* note en cours du motif, demi-tons */
    double   amp;           /* amplitude appliquée (lissée) */
    double   ph;            /* phase de l'oscillateur, ou de l'horloge du bruit, 0 à 1 */
    uint32_t reg;           /* registre à décalage du bruit */
    double   n0, n1;        /* bruit : valeurs avant et après le dernier pas */
} chp_t;

typedef struct {
    int    gate;            /* déclenchée (fichier de commande, échéance comprise) */
    int    act;             /* en calcul : sirène ou son 8 bits */
    int    osc;             /* sirène en calcul : déclenchée, ou relâchement pas fini */
    chp_t  chp;             /* son 8 bits */
    const double *ext;      /* instruments des plugins (ins_sum) : la suite de leur période, NULL s'ils se taisent */
    double env;             /* enveloppe, 0 à 1 */
    double ph, lph;         /* phases de l'oscillateur et de la modulation, 0 à 1 */
    double sw;              /* glissé en cours, demi-tons */
    double pitch, lvl, tone;    /* hauteur, niveau linéaire et tonalité appliqués (lissés) */
    double dt;              /* pas de phase en cours (hauteur instantanée / fs) */
    svs_t  ts;              /* passe-bas de tonalité */
    svf_t  tc;
} sir_t;

static void sir_init(sir_t *s) { memset(s, 0, sizeof *s); }

static double sir_lfo_at(int shape, double p)
{
    switch (shape) {
    case LFO_SINE:   return sin(2.0 * M_PI * p);
    case LFO_SQUARE: return p < 0.5 ? 1.0 : -1.0;
    case LFO_UP:     return 2.0 * p - 1.0;
    case LFO_DOWN:   return 1.0 - 2.0 * p;
    default:         return p < 0.5 ? 4.0 * p - 1.0 : 3.0 - 4.0 * p;
    }
}

static inline double polyblep(double t, double dt)
{
    if (t < dt) { t /= dt; return t + t - t * t - 1.0; }
    if (t > 1.0 - dt) { t = (t - 1.0) / dt; return t * t + t + t + 1.0; }
    return 0.0;
}

/* Réglages du son, sauf l'onde. */
static void chp_take(chp_t *c, const eq_t *t, double fs)
{
    c->seq = t->chp_seq;
    c->pitch = t->chp_pitch;
    c->slide = t->chp_slide;
    c->rate = t->chp_rate;
    c->hold = t->chp_hold * 0.01;
    c->len = (long)fmax(1.0, t->chp_len * 0.001 * fs);
}

/* Déclenche le son 8 bits réglé dans t, joué une fois (loop mis à 1 ensuite : maintenu). */
static void chp_start(sir_t *s, const eq_t *t, double fs)
{
    chp_t *c = &s->chp;
    if (!t->sir_on)
        return;
    if (!c->act)
        c->ph = c->amp = 0.0;
    c->loop = 0;
    c->wave = t->chp_wave;
    chp_take(c, t, fs);
    c->pos = 0;
    c->semi = 0;
    c->reg = 7;                                      /* départ où la suite courte n'a presque pas de composante continue */
    c->n0 = c->n1 = 0.0;
    c->act = s->act = 1;
}

/* Arrête le son en cours : fin en quelques millisecondes. */
static void chp_stop(chp_t *c)
{
    c->loop = 0;
    c->pos = c->len;
}

/* Triangle des puces 8 bits : 32 marches (15 à 0, puis 0 à 15), chaque marche adoucie par PolyBLEP. Trop aigu pour que ses
 * marches s'entendent : triangle ordinaire. */
static double chp_tri(double p, double dt)
{
    const double d32 = dt * 32.0, w = clampd((0.5 - d32) * 5.0, 0.0, 1.0);
    const double tri = p < 0.5 ? 1.0 - 4.0 * p : 4.0 * p - 3.0;
    double x = p * 32.0, v;
    int k = (int)x & 31, m;
    if (w == 0.0)
        return tri;
    x -= floor(x);
    v = (k < 16 ? 15 - k : k - 16) / 7.5 - 1.0;
    m = x < 0.5 ? k : (k + 1) & 31;                  /* marche la plus proche : descendante de 1 à 15, montante de 17 à 31 */
    if (m & 15)
        v += (m < 16 ? -1.0 : 1.0) / 15.0 * polyblep(x, d32);
    return tri + (v - tri) * w;
}

/* Ajoute le son 8 bits aux deux voies de y, jusqu'à sa fin. */
static void chp_block(chp_t *c, const eq_t *t, double fs, double (*y)[BLOCK], int n)
{
    const double ka = 1.0 - exp(-1.0 / (0.0007 * fs)), lvl = pow(10.0, t->chp_level / 20.0);
    double duty;
    int i, c0, dip;

    if (!t->sir_on)                                  /* plugin désactivé : fin tout de suite */
        chp_stop(c);
    if (c->loop) {
        chp_take(c, t, fs);
        c->pos %= c->len;
        if (c->wave != t->chp_wave && c->amp < 0.002 * lvl)
            c->wave = t->chp_wave;
    }
    dip = c->loop && c->wave != t->chp_wave;         /* nouvelle onde : le son s'efface d'abord, le changement ne s'entend pas */
    duty = c->wave == CHP_P12 ? 0.125 : c->wave == CHP_P25 ? 0.25 : 0.5;
    for (c0 = 0; c0 < n; c0 += SIR_CTL) {
        const int len = n - c0 < SIR_CTL ? n - c0 : SIR_CTL;
        const double x = (double)c->pos / c->len;
        double env = 0.0, dt, goal;
        if (x < 1.0) {
            const long k = (long)(c->pos * c->rate / fs);
            const int sn = CHP_SEQ[c->seq].n, st = CHP_SEQ[c->seq].st[CHP_SEQ[c->seq].loop ? k % sn : k < sn ? k : sn - 1];
            if (st != CHP_REST) {
                c->semi = st;
                env = x < c->hold ? 1.0 : fmin(15.0, ceil(15.0 * (1.0 - x) / (1.0 - c->hold))) / 15.0;
            }
        }
        dt = clampd(c->pitch * exp2((c->semi + c->slide * x) / 12.0), 5.0, fmin(12000.0, fs * 0.2)) / fs;
        if (c->wave >= CHP_NOISE)                    /* horloge du bruit : 16 pas par période */
            dt = fmin(1.0, dt * 16.0);
        goal = dip ? 0.0 : env * lvl;
        for (i = c0; i < c0 + len; i++) {
            const double p = c->ph;
            double v;
            if (c->wave >= CHP_NOISE) {
                v = c->n1;
                c->ph = p + dt;
                if (c->ph >= 1.0) {                  /* pas du registre pendant cette trame : moyenne des deux valeurs */
                    c->ph -= 1.0;
                    c->n0 = c->n1;
                    c->reg |= ((c->reg ^ (c->reg >> (c->wave == CHP_METAL ? 6 : 1))) & 1) << 15;
                    c->reg >>= 1;
                    c->n1 = c->reg & 1 ? -1.0 : 1.0;
                    v = c->n0 + (c->n1 - c->n0) * fmin(1.0, c->ph / dt);
                }
            } else {
                if (c->wave == CHP_TRI)
                    v = chp_tri(p, dt);
                else {                               /* impulsion sans composante continue, crête à 1 */
                    double q = p - duty;
                    q -= floor(q);
                    v = ((p < duty ? 1.0 : -1.0) + polyblep(p, dt) - polyblep(q, dt) + 1.0 - 2.0 * duty) / (2.0 - 2.0 * duty);
                }
                c->ph = p + dt;
                if (c->ph >= 1.0)
                    c->ph -= 1.0;
            }
            c->amp += (goal - c->amp) * ka;
            v *= c->amp;
            y[0][i] += v;
            y[1][i] += v;
        }
        if (c->pos < c->len)
            c->pos += len;
        if (c->loop && c->pos >= c->len)             /* maintenu : le son repart du début */
            c->pos %= c->len;
    }
    if (c->pos >= c->len && c->amp < 1e-6) {         /* fini : plus rien à calculer */
        c->act = 0;
        c->amp = 0.0;
    }
}

/* Ajoute la sirène aux deux voies de y. Renvoie 1 si elle a sonné pendant ce bloc. */
static int sir_osc(sir_t *s, const eq_t *t, double fs, double (*y)[BLOCK], int n)
{
    const int gate = s->gate && t->sir_on;
    const double up = 1.0 / (t->sir_attack * 0.001 * fs), rel = exp(-6.907755 / (t->sir_release * 0.001 * fs));
    const double swstep = t->sir_sweep / (t->sir_release * 0.001 * fs), ksm = 1.0 - exp(-SIR_CTL / (0.020 * fs));
    const double lvl_t = pow(10.0, t->sir_level / 20.0), rel8 = pow(rel, 8.0);
    int i, c0;

    if (!gate && !s->osc)
        return 0;
    if (gate && !s->osc) {                           /* départ : réglages pris tels quels, sans lissage */
        s->osc = 1;
        s->pitch = t->sir_pitch;
        s->lvl = lvl_t;
        s->tone = t->sir_tone;
        s->tc = svf_coef(fs, s->tone, M_SQRT1_2);
        s->ts = (svs_t){ 0, 0 };
        s->sw = 0.0;
        s->lph = 0.0;
    }
    for (c0 = 0; c0 < n; c0 += SIR_CTL) {
        int len = n - c0 < SIR_CTL ? n - c0 : SIR_CTL;
        double semis, f;
        approach_log(&s->pitch, t->sir_pitch, ksm);
        approach(&s->lvl, lvl_t, ksm, 1e-7);
        if (approach_log(&s->tone, t->sir_tone, ksm))
            s->tc = svf_coef(fs, s->tone, M_SQRT1_2);
        semis = t->sir_depth * sir_lfo_at(t->sir_lfo, s->lph) + s->sw;
        f = fmin(s->pitch * exp2(semis / 12.0), fs * 0.45);
        s->dt = f / fs;
        s->lph += t->sir_rate * len / fs;
        s->lph -= floor(s->lph);
        if (gate)
            s->sw = 0.0;
        else if (s->sw != t->sir_sweep) {            /* glissé pendant le relâchement, jusqu'à la valeur réglée */
            s->sw += swstep * len;
            if ((swstep > 0 && s->sw > t->sir_sweep) || (swstep < 0 && s->sw < t->sir_sweep))
                s->sw = t->sir_sweep;
        }
        for (i = c0; i < c0 + len; i++) {
            const double dt = s->dt, p = s->ph, a1 = s->tc.a1, a2 = s->tc.a2, a3 = s->tc.a3;
            double v, v1, v2, v3;
            switch (t->sir_wave) {
            case SIR_SINE:   v = sin(2.0 * M_PI * p); break;
            case SIR_TRI:    v = p < 0.5 ? 4.0 * p - 1.0 : 3.0 - 4.0 * p; break;
            case SIR_SAW:    v = 2.0 * p - 1.0 - polyblep(p, dt); break;
            default: {
                double q = p + 0.5;
                q -= floor(q);
                v = (p < 0.5 ? 1.0 : -1.0) + polyblep(p, dt) - polyblep(q, dt);
            }
            }
            s->ph = p + dt;
            if (s->ph >= 1.0)
                s->ph -= 1.0;
            if (gate)
                s->env = fmin(1.0, s->env + up);
            else                                     /* sous -60 dB (fin du temps réglé) : fin 8 fois plus rapide */
                s->env *= s->env > 1e-3 ? rel : rel8;
            v *= s->env * s->lvl;
            v3 = v - s->ts.s2;                       /* passe-bas de tonalité (filtre à variables d'état) */
            v1 = a1 * s->ts.s1 + a2 * v3;
            v2 = s->ts.s2 + a2 * s->ts.s1 + a3 * v3;
            s->ts.s1 = 2 * v1 - s->ts.s1;
            s->ts.s2 = 2 * v2 - s->ts.s2;
            y[0][i] += v2;
            y[1][i] += v2;
        }
    }
    if (!gate && s->env < 1e-6 && fabs(s->ts.s1) + fabs(s->ts.s2) < 1e-6) {   /* éteinte : plus rien à calculer */
        s->osc = 0;
        s->env = 0.0;
    }
    return 1;
}

/* Instruments des plugins (synthé, basse acid, boîte à rythmes, sampler) : chacun calcule sa période dans son tampon b[k], on[k] : il l'a remplie.
 * Renvoie leur somme, dans le premier qui sonne ; un seul sonne : son tampon tel quel ; aucun : NULL. */
enum { INS_SYNTH, INS_BASS33, INS_BEAT88, INS_SAMPLER, INS_N };
static double *ins_sum(double *const *b, const int *on, int n)
{
    double *sum = NULL;
    int k, i;
    for (k = 0; k < INS_N; k++) {
        if (!on[k])
            continue;
        if (!sum)
            sum = b[k];
        else
            for (i = 0; i < n; i++)
                sum[i] += b[k][i];
    }
    return sum;
}

/* Sirène, son 8 bits et instruments, ajoutés aux deux voies de y. Renvoie 1 si l'un d'eux a sonné pendant ce bloc. */
static int sir_block(sir_t *s, const eq_t *t, double fs, double (*y)[BLOCK], int n)
{
    int on = sir_osc(s, t, fs, y, n);
    if (s->chp.act) {
        chp_block(&s->chp, t, fs, y, n);
        on = 1;
    }
    if (s->ext) {
        int i;
        for (i = 0; i < n; i++) {
            y[0][i] += s->ext[i];
            y[1][i] += s->ext[i];
        }
        s->ext += n;
        on = 1;
    }
    s->act = s->osc || s->chp.act;
    return on;
}

/* ------------------------------------------------------------------ Écho et réverbération
 *
 * Après le filtre résonant, l'écho puis la réverbération (l'écho est donc réverbéré, comme avec deux pédales en
 * série). Le son direct passe toujours à 0 dB ; chaque effet y ajoute son « retour ».
 *
 * - Niveaux : des envois. Bypass ou niveau ramené à zéro, plus rien n'entre dans l'effet mais ce qui y est déjà
 *   s'éteint naturellement (répétitions de l'écho, traîne de la réverbération). Une fois la traîne passée sous le
 *   demi-bit de poids faible (2^-25 de la pleine échelle) pendant un tour complet de l'effet, plus rien n'est
 *   calculé ; la sortie redevient alors identique au bit près au son qui arrive (au plus 30 s après l'arrêt de
 *   l'envoi : au-delà, la traîne est coupée par un fondu de 20 ms). Plugin désactivé : retours coupés en 20 ms.
 * - Lignes à retard en float, une seule réservation au démarrage (≈ 3 Mo à 96 kHz, pages touchées seulement une fois
 *   l'effet en service). Remise à zéro sans tout effacer : une ligne lit 0 au-delà de ce qu'elle a reçu depuis.
 * - Écho « à bande » : changer le temps fait glisser la tête de lecture (approche en ~50 ms, vitesse de lecture
 *   entre 0,5 et 1,5 fois la normale), d'où l'effet de hauteur d'un écho à bande quand on tourne le bouton ; temps
 *   arrêté : retard entier, lecture sans interpolation. Tonalité : passe-bas à un pôle (trapézoïdal) sur chaque
 *   répétition, de plus en plus sombre. Ping-pong : son mono envoyé à gauche, répétitions croisées gauche, droite,
 *   gauche… (passage de l'un à l'autre par un fondu de 20 ms).
 * - Réverbération : pré-délai, 4 diffuseurs passe-tout par voie, puis réseau de 8 lignes bouclées par une matrice de
 *   Hadamard (sans perte), longueurs de 37 à 85 ms à taille 100 % (20 % de cela à taille 0), en trames entières
 *   (interpolées seulement le temps d'un changement de taille : l'interpolation linéaire, répétée à chaque tour,
 *   assombrirait la traîne, et d'autant plus que la fréquence d'échantillonnage est basse). Calcul par tranches de
 *   32 trames, ligne par ligne (aucune ligne n'est plus courte qu'une tranche). Gain de chaque ligne calculé d'après sa longueur : la
 *   durée réglée est la vraie RT60 (temps de décroissance de 60 dB) aux basses fréquences ; un passe-bas à un pôle
 *   par ligne donne à 4 kHz une RT60 réduite par l'amortissement (100 % : 8 % de la durée). Gauche entre dans les
 *   lignes paires et en ressort, droite dans les impaires : l'image stéréo est gardée au début de la traîne. Sortie
 *   normalisée d'après les gains : changer la durée ne change pas le niveau de la traîne (100 % : même énergie que
 *   le son direct). */
#define FX_SUB      32                  /* trames entre deux mises à jour des réglages lissés */
#define FX_QUIET    (1.0 / 33554432.0)  /* 2^-25 : traîne sous le demi-bit de poids faible, considérée éteinte */
#define FX_TRAIL_S  30.0                /* traîne la plus longue après l'arrêt de l'envoi, s */
#define REV_N       8                   /* lignes de la réverbération */
#define REV_FREF    4000.0              /* fréquence où l'amortissement est défini, Hz */
#define REV_DAMP_MAX 0.92               /* amortissement 100 % : RT60 à 4 kHz = 8 % de la durée */

static const double REV_LEN_MS[REV_N] = { 37.3, 41.9, 47.3, 53.1, 59.5, 67.1, 75.7, 85.1 };
static const double REV_AP_MS[2][4] = { { 4.77, 3.60, 12.73, 9.31 }, { 5.03, 3.83, 13.37, 9.79 } };
static const double REV_AP_G[4] = { 0.75, 0.75, 0.625, 0.625 };

typedef struct {
    float   *buf;
    uint32_t mask;              /* taille - 1 (puissance de 2) */
    uint32_t w;                 /* position de la prochaine écriture */
    uint32_t filled;            /* échantillons écrits depuis la remise à zéro (au-delà : la ligne lit 0) */
} dline_t;

/* Échantillon écrit il y a i écritures (i >= 1) ; 0 s'il date d'avant la remise à zéro. */
static inline double dl_tap(const dline_t *l, uint32_t i)
{
    return i <= l->filled ? l->buf[(l->w - i) & l->mask] : 0.0;
}

/* Lecture à un retard fractionnaire d >= 1 (interpolation linéaire ; exacte si d est entier). */
static inline double dl_read(const dline_t *l, double d)
{
    uint32_t i = (uint32_t)d;
    double f = d - i, a = dl_tap(l, i);
    return f == 0.0 ? a : a + (dl_tap(l, i + 1) - a) * f;
}

static inline void dl_write(dline_t *l, double v)
{
    l->buf[l->w & l->mask] = (float)v;
    l->w++;
    if (l->filled <= l->mask)
        l->filled++;
}

static uint32_t pow2_at_least(double n)
{
    uint32_t s = 16;
    while (s < n && s < (1u << 28))
        s <<= 1;
    return s;
}

typedef struct {
    int     ok;                 /* mémoire réservée (sinon : écho et réverbération indisponibles) */
    float  *mem;
    /* écho */
    int     eact;               /* en calcul ; sinon lignes considérées vides */
    dline_t el[2];
    double  emax;               /* retard le plus long possible, trames */
    double  ed;                 /* retard appliqué, trames (glisse vers celui demandé) */
    double  es[2], eg;          /* tonalité : état du passe-bas de chaque voie, coefficient */
    double  esend, eout, eping; /* envoi, retour (fondu), routage ping-pong (fondu) appliqués */
    long    equiet, etrail;     /* trames de traîne sous le seuil, trames depuis l'arrêt de l'envoi */
    /* réverbération */
    int     ract;
    dline_t rp[2], ra[2][4], rl[REV_N];
    uint32_t rad[2][4];         /* longueurs des diffuseurs, trames */
    double  rlen[REV_N];        /* longueurs appliquées des lignes, trames (glissent quand la taille change) */
    double  rpre;               /* pré-délai appliqué, trames */
    double  rs[REV_N];          /* état du passe-bas d'amortissement de chaque ligne */
    double  rka[REV_N], rkb[REV_N];   /* coefficients : s = a * x + b * s (gain de la ligne et amortissement) */
    double  rn;                 /* normalisation de la sortie */
    double  rsend, rout;
    long    rquiet, rtrail;
    int     rdirty;             /* coefficients à recalculer */
} fx_t;

/* ------------------------------------------------------------------ Délai analogique
 *
 * Après le filtre résonant, avant l'écho et la réverbération (comme un délai de studio inséré avant la réverbération).
 * Une ligne par voie, lue à un retard fractionnaire (interpolation d'Hermite à 4 points : la modulation ne ternit pas
 * les aigus). Boucle à la manière des machines analogiques : ce qui est enregistré (son qui entre + répétitions)
 * passe par un coupe-bas, un passe-bas et une saturation douce ; la première répétition est donc déjà colorée, et
 * chacune l'est un peu plus que la précédente.
 * - Mélange : son direct cos(m), son retardé sin(m) (m de 0 à 90° : puissance constante ; 50 % : -3 dB chacun).
 * - Bande (DLY_TAPE) : passe-bas à 12 dB par octave, saturation asymétrique (harmoniques paires), pleurage (0,55 Hz),
 *   scintillement (6,3 Hz) et dérive lente au hasard, les mêmes sur les deux voies (une seule bande).
 * - Puces BBD (DLY_BBD) : passe-bas à 24 dB par octave, abaissé quand le temps s'allonge comme sur un BBD de 4096
 *   cellules (horloge plus lente : 300 ms -> 2,7 kHz), saturation symétrique, vibrato triangulaire (0,7 Hz) décalé
 *   d'un quart de tour entre les voies.
 * - Temps changé : la lecture accélère ou ralentit jusqu'au nouveau retard (0,5 à 1,5 fois la vitesse), comme une
 *   bande : le son glisse en hauteur, sans clic.
 * - Saturation : petit signal transmis tel quel (les répétitions s'éteignent selon le réglage), niveau plafonné
 *   (1/g de la pleine échelle) ; au-delà de 100 %, la boucle monte jusqu'à ce plafond et s'y tient (auto-oscillation).
 * - Bypass : plus rien n'entre, le son direct revient à 0 dB, les répétitions s'éteignent d'elles-mêmes (coupées en
 *   fondu au bout de 30 s, auto-oscillation comprise). Plugin désactivé : retour coupé en 20 ms. Une fois éteint, plus
 *   rien n'est calculé : la sortie redevient identique au bit près. */
#define DLY_STAGES   4096.0             /* cellules du BBD imité */
#define DLY_MOD_MS   12.0               /* écart de modulation le plus grand, ms */

typedef struct {
    int     ok;                 /* mémoire réservée */
    int     act;                /* en calcul */
    float  *mem;
    dline_t l[2];
    double  dmax;               /* retard le plus long lisible, trames */
    double  dd;                 /* retard appliqué, trames (glisse vers celui demandé) */
    double  send, dry, wet;     /* entrée dans la boucle, son direct, son retardé : appliqués (fondus) */
    double  mix, fb, tone, low, drive, mod;   /* réglages lissés */
    double  hs[2];              /* coupe-bas : état de chaque voie */
    svs_t   ls[2][2];           /* passe-bas : état [voie][étage] */
    double  ph, phf;            /* phases (tours) : pleurage ou vibrato, scintillement */
    double  rt, rv;             /* dérive de la bande : cible au hasard, valeur lissée */
    double  rclock;             /* trames avant le prochain tirage de la dérive */
    double  m[2];               /* écart de modulation appliqué en fin de tranche, trames, par voie */
    uint32_t seed;
    long    quiet, trail;       /* trames sous le seuil, trames depuis l'arrêt de l'entrée */
} dly_t;

static void dly_alloc(dly_t *x, double fs)
{
    uint32_t s = pow2_at_least((DLY_MAX_MS + DLY_MOD_MS) * fs / 1000.0 + FX_SUB + 8);
    x->mem = calloc(2 * (size_t)s, sizeof(float));   /* pages vierges : rien de résident avant usage */
    if (!x->mem)
        return;
    x->l[0].buf = x->mem;
    x->l[1].buf = x->mem + s;
    x->l[0].mask = x->l[1].mask = s - 1;
    x->dmax = s - 4;
    x->seed = 0x9E3779B9u;
    x->ok = 1;
}

/* Lecture à un retard fractionnaire d >= 2 : interpolation d'Hermite sur 4 échantillons (exacte si d est entier). */
static inline double dl_read4(const dline_t *l, double d)
{
    uint32_t i = (uint32_t)d;
    double f = d - i, xm = dl_tap(l, i - 1), x0 = dl_tap(l, i), x1 = dl_tap(l, i + 1), x2 = dl_tap(l, i + 2);
    double c1 = 0.5 * (x1 - xm), c2 = xm - 2.5 * x0 + 2.0 * x1 - 0.5 * x2, c3 = 0.5 * (x2 - xm) + 1.5 * (x0 - x1);
    return f == 0.0 ? x0 : ((c3 * f + c2) * f + c1) * f + x0;
}

/* Même lecture en simple précision (boucle du délai) : les échantillons de la ligne sont déjà en float. */
static inline float dl_tapf(const dline_t *l, uint32_t i)
{
    return i <= l->filled ? l->buf[(l->w - i) & l->mask] : 0.0f;
}

static inline float dl_read4f(const dline_t *l, double d)
{
    uint32_t i = (uint32_t)d, j = (l->w - i - 2) & l->mask;
    float f = (float)(d - i), xm, x0, x1, x2;
    if (i + 2 <= l->filled && j + 3 <= l->mask) {   /* cas courant : quatre échantillons à la suite, sans tour */
        const float *p = l->buf + j;
        x2 = p[0]; x1 = p[1]; x0 = p[2]; xm = p[3];
    } else {
        xm = dl_tapf(l, i - 1); x0 = dl_tapf(l, i); x1 = dl_tapf(l, i + 1); x2 = dl_tapf(l, i + 2);
    }
    float c1 = 0.5f * (x1 - xm), c2 = xm - 2.5f * x0 + 2.0f * x1 - 0.5f * x2, c3 = 0.5f * (x2 - xm) + 1.5f * (x0 - x1);
    return f == 0.0f ? x0 : ((c3 * f + c2) * f + c1) * f + x0;
}

static inline float softf(float x)
{
    float x2;
    if (x >= 3.0f) return 1.0f;
    if (x <= -3.0f) return -1.0f;
    x2 = x * x;
    return x * (27.0f + x2) / (27.0f + 9.0f * x2);
}

/* Tangente hyperbolique approchée (Padé), bornée à ±1 et sans cassure à ±3 ; écart avec tanh < 0,025. */
static inline double soft(double x)
{
    double x2;
    if (x >= 3.0) return 1.0;
    if (x <= -3.0) return -1.0;
    x2 = x * x;
    return x * (27.0 + x2) / (27.0 + 9.0 * x2);
}

/* Pente de soft() en x (|x| < 3). */
static double soft_slope(double x)
{
    double x2 = x * x, q = 27.0 + 9.0 * x2;
    return fabs(x) >= 3.0 ? 0.0 : ((27.0 + 3.0 * x2) * q - 18.0 * x2 * (27.0 + x2)) / (q * q);
}

/* Retard qui rejoint sa cible comme une bande qui accélère ou ralentit : approche exponentielle (k), vitesse de
 * lecture limitée entre 0,5 et 1,5 fois la normale (len trames). */
static double glide(double cur, double tgt, int len, double k)
{
    double step, lim = 0.5 * len;
    if (cur == tgt)
        return cur;
    step = (tgt - cur) * k;
    step = step > lim ? lim : step < -lim ? -lim : step;
    cur += step;
    return fabs(tgt - cur) < 0.002 ? tgt : cur;
}

static double rev_scale(double size) { return 0.2 + 0.8 * size / 100.0; }

/* Lignes réservées d'un bloc pour la fréquence fs ; fx->ok = 0 si la mémoire manque. */
static void fx_alloc(fx_t *x, double fs)
{
    uint32_t se = pow2_at_least(ECHO_MAX_MS * fs / 1000.0 + 4), sp = pow2_at_least(REV_PRE_MAX * fs / 1000.0 + FX_SUB + 4);
    uint32_t sl = pow2_at_least(REV_LEN_MS[REV_N - 1] * fs / 1000.0 + FX_SUB + 4), sa[2][4];
    size_t total = 2 * (size_t)se + 2 * (size_t)sp + REV_N * (size_t)sl, off = 0;
    int c, k, i;
    for (c = 0; c < 2; c++)
        for (k = 0; k < 4; k++) {
            x->rad[c][k] = (uint32_t)fmax(1.0, round(REV_AP_MS[c][k] * fs / 1000.0));
            sa[c][k] = pow2_at_least(x->rad[c][k] + 2);
            total += sa[c][k];
        }
    x->mem = calloc(total, sizeof(float));           /* pages vierges : rien de résident avant usage */
    if (!x->mem)
        return;
#define FX_LINE(l, s) do { (l).buf = x->mem + off; (l).mask = (s) - 1; off += (s); } while (0)
    for (c = 0; c < 2; c++) {
        FX_LINE(x->el[c], se);
        FX_LINE(x->rp[c], sp);
        for (k = 0; k < 4; k++)
            FX_LINE(x->ra[c][k], sa[c][k]);
    }
    for (i = 0; i < REV_N; i++)
        FX_LINE(x->rl[i], sl);
#undef FX_LINE
    x->emax = se - 2;
    x->ok = 1;
}

/* Indicateurs : quatre filtres de mesure à la fois (un par voie d'un vecteur), chacun appliqué deux fois ; énergie de
 * chacun ajoutée à e[0..3]. En simple précision, que NEON (Pi 2 et suivants) calcule quatre par quatre : écarts mesurés par
 * test_filtres.c, les plus grands vers 20 Hz à 192 kHz. Une voie sans filtre (coefficients nuls) donne 0. */
typedef struct { float b0[4], b1[4], b2[4], a1[4], a2[4]; } mcoef4_t;
typedef struct { float p1[4], p2[4], q1[4], q2[4]; } mstate4_t;

/* Dans le grave, le gain d'un passe-bas tient à 1 + a1 + a2, minuscule (4e-7 à 20 Hz et 192 kHz) : arrondis en simple précision, a1 et a2
 * le faussaient, jusqu'à 3 dB. Les b sont donc recalés sur les a arrondis : passe-bas (b1 > 0) à 0 Hz, passe-bande (b1 nul) à son sommet. */
static void meter_set(mcoef4_t *c, int lane, coef_t k)
{
    const double a1 = (float)k.a1, a2 = (float)k.a2;
    const double g = k.b1 > 0 ? (1 + a1 + a2) / (1 + k.a1 + k.a2) : k.b1 == 0 && k.b0 != 0 ? (1 - a2) / (1 - k.a2) : 1;
    k.b0 *= g;
    k.b1 *= g;
    k.b2 *= g;
    c->b0[lane] = (float)k.b0;
    c->b1[lane] = (float)k.b1;
    c->b2[lane] = (float)k.b2;
    c->a1[lane] = (float)k.a1;
    c->a2[lane] = (float)k.a2;
}

static void meter4(const mcoef4_t *c, mstate4_t *s, const float *x, int n, double *e)
{
    int i, j;
#if defined(__ARM_NEON) || defined(__ARM_NEON__)
    const float32x4_t b0 = vld1q_f32(c->b0), b1 = vld1q_f32(c->b1), b2 = vld1q_f32(c->b2);
    const float32x4_t a1 = vld1q_f32(c->a1), a2 = vld1q_f32(c->a2);
    float32x4_t p1 = vld1q_f32(s->p1), p2 = vld1q_f32(s->p2), q1 = vld1q_f32(s->q1), q2 = vld1q_f32(s->q2);
    float32x4_t acc = vdupq_n_f32(0.0f);
    float a[4];
    for (i = 0; i < n; i++) {
        const float32x4_t v = vdupq_n_f32(x[i]);
        const float32x4_t y = vmlaq_f32(p1, b0, v);              /* mêmes opérations que biquad(), deux fois */
        float32x4_t z;
        p1 = vmlsq_f32(vmlaq_f32(p2, b1, v), a1, y);
        p2 = vmlsq_f32(vmulq_f32(b2, v), a2, y);
        z = vmlaq_f32(q1, b0, y);
        q1 = vmlsq_f32(vmlaq_f32(q2, b1, y), a1, z);
        q2 = vmlsq_f32(vmulq_f32(b2, y), a2, z);
        acc = vmlaq_f32(acc, z, z);
    }
    vst1q_f32(s->p1, p1);
    vst1q_f32(s->p2, p2);
    vst1q_f32(s->q1, q1);
    vst1q_f32(s->q2, q2);
    vst1q_f32(a, acc);
    for (j = 0; j < 4; j++)
        e[j] += a[j];
#else
    float p1[4], p2[4], q1[4], q2[4], acc[4] = { 0, 0, 0, 0 };
    memcpy(p1, s->p1, sizeof p1);
    memcpy(p2, s->p2, sizeof p2);
    memcpy(q1, s->q1, sizeof q1);
    memcpy(q2, s->q2, sizeof q2);
    for (i = 0; i < n; i++) {
        const float v = x[i];
        for (j = 0; j < 4; j++) {                    /* quatre filtres indépendants : calculés ensemble */
            const float y = c->b0[j] * v + p1[j], z = c->b0[j] * y + q1[j];
            p1[j] = c->b1[j] * v - c->a1[j] * y + p2[j];
            p2[j] = c->b2[j] * v - c->a2[j] * y;
            q1[j] = c->b1[j] * y - c->a1[j] * z + q2[j];
            q2[j] = c->b2[j] * y - c->a2[j] * z;
            acc[j] += z * z;
        }
    }
    memcpy(s->p1, p1, sizeof p1);
    memcpy(s->p2, p2, sizeof p2);
    memcpy(s->q1, q1, sizeof q1);
    memcpy(s->q2, q2, sizeof q2);
    for (j = 0; j < 4; j++)
        e[j] += acc[j];
#endif
}

/* Quatre nombres à la fois (sur ARM, gcc ne le fait pas de lui-même pour un maximum) */
#if defined(__ARM_NEON) || defined(__ARM_NEON__)
typedef float32x4_t lim_v4;
#define LIM_LD(p)     vld1q_f32(p)
#define LIM_ST(p, v)  vst1q_f32(p, v)
#define LIM_MAX(a, b) vmaxq_f32(a, b)
#define LIM_ABS(a)    vabsq_f32(a)
#define LIM_BEND(a, b, c) vabdq_f32(vaddq_f32(a, c), vaddq_f32(b, b))
#else
typedef struct { float f[4]; } lim_v4;
static inline lim_v4 LIM_LD(const float *p) { lim_v4 v; memcpy(&v, p, sizeof v); return v; }
static inline void LIM_ST(float *p, lim_v4 v) { memcpy(p, &v, sizeof v); }
static inline lim_v4 LIM_MAX(lim_v4 a, lim_v4 b) { int i; for (i = 0; i < 4; i++) a.f[i] = a.f[i] > b.f[i] ? a.f[i] : b.f[i]; return a; }
static inline lim_v4 LIM_ABS(lim_v4 a) { int i; for (i = 0; i < 4; i++) a.f[i] = fabsf(a.f[i]); return a; }
static inline lim_v4 LIM_BEND(lim_v4 a, lim_v4 b, lim_v4 c)
{
    int i;
    for (i = 0; i < 4; i++)
        a.f[i] = fabsf(a.f[i] + c.f[i] - 2 * b.f[i]);
    return a;
}
#endif

/* ------------------------------------------------------------------ Limiteur
 *
 * Dernier traitement, après le gain général : aucune crête ne dépasse LIM_CEIL. Sans lui, un son poussé au-delà de
 * 0 dBFS (gain, égaliseur, effets) est coupé net, ce qui s'entend comme de la saturation.
 * Crête vraie (True Peak) : le son reconstruit par un convertisseur passe entre les échantillons, jusqu'à 3 dB plus haut
 * sur un simple sinus. Elle est cherchée aussi à 7, 3 ou 1 points entre deux échantillons (LIM_TAPS), soit toujours autour
 * de 384 kHz : 8x en 44,1 et 48 kHz, 4x en 88,2 et 96, 2x en 176,4 et 192. Au pire (20 kHz), 0,14 dB échappe à la mesure.
 * Le son est retardé de 2 N - 2 trames (N = 32, 64 ou 128 selon la fréquence), plus la moitié du filtre de mesure :
 * 1,4 à 1,8 ms. Le gain a le temps de descendre en douceur avant la crête. Gain voulu par la crête des deux voies (le même
 * pour les deux : l'image stéréo ne bouge pas) ; son minimum sur 2 N trames (la crête vraie tient les deux échantillons qui
 * l'entourent) ; tenu LIM_HOLD, puis relâché (exponentielle LIM_REL) ; enfin deux moyennes glissantes de N trames (rampe en
 * S). Chaque gain moyenné tient compte de la crête à sortir : le plafond des échantillons est garanti, pas approché.
 * Gains en entiers sur 30 bits : les sommes glissantes restent exactes, sans dérive.
 * Pi 2 : pas de crête vraie (lim_simple), pour ménager son processeur ; seuls les échantillons sont mesurés, le plafond est
 * alors de -1 dBFS et le retard celui des gains seuls (1,3 à 1,4 ms).
 * Rien à retenir : le son sort retardé, sinon identique. Éteint : ni calcul ni retard ; allumé ou éteint en cours de
 * lecture : fondu de 20 ms. */
#define LIM_CEIL   0.891250938          /* -1 dBFS : marge pour les codecs avec perte */
#define LIM_HOLD   0.025                /* s : plus long qu'une demi-période de 20 Hz, le gain ne suit pas l'onde des graves */
#define LIM_REL    0.150                /* s */
#define LIM_ONE    (1 << 30)
#define LIM_NMAX   128
#define LIM_RING   512                  /* puissance de 2, > 2 LIM_NMAX + LIM_TAPS / 2 */
#define LIM_TAPS   32                   /* filtre de mesure, le plus long */

static int lim_simple;                  /* Pi 2 : échantillons seuls, sans suréchantillonnage ; fixé au démarrage */

typedef struct {
    int      sh, n;                     /* N = 1 << sh */
    int      taps, np;                  /* filtre de mesure : longueur ; couples de points (p et L - p), le milieu en dernier */
    float    he[4][LIM_TAPS / 2], ho[4][LIM_TAPS / 2];  /* parties paire et impaire de chaque point */
    double   quiet;                     /* sous ce niveau, aucune crête entre les échantillons n'atteint le plafond */
    double   w1, w2;                    /* crête entre deux échantillons : au plus le plus haut des deux, plus w2 fois la plus
                                           forte courbure du son sous le filtre, plus w1 fois son niveau */
    float    x[2][LIM_TAPS + BLOCK + 4];                /* son reçu, précédé des taps - 1 dernières trames */
    uint32_t win, delay;                /* fenêtre du minimum, retard du son (trames) */
    double   y[2][LIM_RING];            /* son retardé */
    uint32_t w;                         /* trames reçues */
    struct { uint32_t at; int32_t v; } q[LIM_RING];    /* gains voulus de la fenêtre, croissants : le premier est le minimum */
    uint32_t qh, qt;
    int32_t  b1[LIM_NMAX], b2[LIM_NMAX];               /* les deux moyennes glissantes */
    int64_t  s1, s2;
    double   r;                         /* gain tenu puis relâché */
    long     hold, busy;                /* trames avant le relâchement ; avant que tout soit revenu à 1 */
    long     warm;                      /* trames reçues depuis la mise en service, avant le fondu */
    double   mix;                       /* 0 = éteint, 1 = en service */
} lim_t;

/* Fonction de Bessel I0 (fenêtre de Kaiser) */
static double bessel_i0(double x)
{
    double s = 1.0, t = 1.0;
    int k;
    for (k = 1; k < 40; k++) {
        t *= x / (2.0 * k) * (x / (2.0 * k));
        s += t;
    }
    return s;
}

static void lim_init(lim_t *l, double fs, int on)
{
    const int over = fs > 150000 ? 2 : fs > 70000 ? 4 : 8;
    const double beta = over == 8 ? 4.5 : 5.0;       /* fenêtre : écart sous 0,07 dB jusqu'à 20 kHz (0,45 fs à 44,1 kHz) */
    double top = 1.0;
    int i, k, p, half;

    memset(l, 0, sizeof *l);
    l->sh = fs > 150000 ? 7 : fs > 70000 ? 6 : 5;
    l->n = 1 << l->sh;
    l->taps = lim_simple ? 0 : over == 8 ? 32 : 16;
    l->np = lim_simple ? 0 : over / 2;
    half = l->taps / 2;
    for (p = 1; p <= l->np; p++) {                   /* sinus cardinal fenêtré, au point p / over après l'échantillon */
        double h[LIM_TAPS], sum = 0.0, l1 = 0.0;
        for (i = 0; i < l->taps; i++) {
            const double t = i - (half - 1) - (double)p / over, u = t / half;
            h[i] = sin(M_PI * t) / (M_PI * t) * bessel_i0(beta * sqrt(fmax(0.0, 1.0 - u * u)));
            sum += h[i];
        }
        for (i = 0; i < l->taps; i++)
            l1 += fabs(h[i] / sum);
        top = fmax(top, l1);
        for (k = 0; k < 2; k++) {                    /* le filtre moins la droite entre les deux échantillons, sommé deux fois */
            const double u = k ? 1.0 - (double)p / over : (double)p / over;
            double s1 = 0.0, s2 = 0.0, w = 0.0;
            for (i = 0; i < l->taps - 1; i++) {
                s1 += h[k ? l->taps - 1 - i : i] / sum - (i == half - 1 ? 1.0 - u : i == half ? u : 0.0);
                s2 += s1;
                w += i < l->taps - 2 ? fabs(s2) : 0.0;
            }
            l->w1 = fmax(l->w1, 2.0 * fabs(s2));
            l->w2 = fmax(l->w2, w);
        }
        for (i = 0; i < half; i++) {
            l->he[p - 1][i] = (float)((h[i] + h[l->taps - 1 - i]) / (2.0 * sum));
            l->ho[p - 1][i] = (float)((h[i] - h[l->taps - 1 - i]) / (2.0 * sum));
        }
    }
    l->quiet = 0.999 * LIM_CEIL / top;
    l->delay = 2 * (uint32_t)l->n - 2 + (uint32_t)half;
    l->win = 2 * (uint32_t)l->n;
    for (i = 0; i < l->n; i++)
        l->b1[i] = l->b2[i] = LIM_ONE;
    l->s1 = l->s2 = (int64_t)LIM_ONE << l->sh;
    l->r = 1.0;
    l->mix = on ? 1.0 : 0.0;
}

/* Plus haute valeur entre deux échantillons, pour 4 trames de suite : pk[i] = max(pk[i], ...). x : première trame du filtre.
 * Les points p et L - p ont le même filtre, retourné : A + B et A - B, donc au plus |A| + |B|. */
static inline void lim_peak4(const lim_t *l, const float *x, float *pk)
{
    const int half = l->taps / 2, last = l->taps - 1;
    int j, p;
#if defined(__ARM_NEON) || defined(__ARM_NEON__)
    float32x4_t top = vld1q_f32(pk), a[4], b[4];
    for (p = 0; p < l->np; p++)
        a[p] = b[p] = vdupq_n_f32(0);
    for (j = 0; j < half; j++) {
        const float32x4_t u = vld1q_f32(x + j), v = vld1q_f32(x + last - j), s = vaddq_f32(u, v), d = vsubq_f32(u, v);
        for (p = 0; p < l->np; p++) {
            a[p] = vmlaq_n_f32(a[p], s, l->he[p][j]);
            b[p] = vmlaq_n_f32(b[p], d, l->ho[p][j]);
        }
    }
    for (p = 0; p < l->np; p++)
        top = vmaxq_f32(top, vaddq_f32(vabsq_f32(a[p]), vabsq_f32(b[p])));
    vst1q_f32(pk, top);
#else
    int i;
    for (p = 0; p < l->np; p++) {
        float a[4] = { 0, 0, 0, 0 }, b[4] = { 0, 0, 0, 0 };
        for (j = 0; j < half; j++) {
            const float e = l->he[p][j], o = l->ho[p][j];
            for (i = 0; i < 4; i++) {
                a[i] += e * (x[j + i] + x[last - j + i]);
                b[i] += o * (x[j + i] - x[last - j + i]);
            }
        }
        for (i = 0; i < 4; i++)
            if (fabsf(a[i]) + fabsf(b[i]) > pk[i])
                pk[i] = fabsf(a[i]) + fabsf(b[i]);
    }
#endif
}

/* Maximum de w valeurs qui se suivent (v[i] à v[i + w - 1]), pour i de 0 à n - 1 ; v perdu, 4 cases de trop à la fin. */
static void lim_slide(float *v, int n, int w)
{
    int i, k = 1;
    for (; 2 * k <= w; k *= 2)
        for (i = 0; i < n + w - 2 * k; i += 4)
            LIM_ST(v + i, LIM_MAX(LIM_LD(v + i), LIM_LD(v + i + k)));
    for (i = 0; k < w && i < n; i += 4)
        LIM_ST(v + i, LIM_MAX(LIM_LD(v + i), LIM_LD(v + i + w - k)));
}

/* Maximum de chaque groupe de 4 : g[k] = max(v[4 k] à v[4 k + 3]) ; ng groupes, un de trop si ng est impair. */
static void lim_quads(const float *v, float *g, int ng)
{
    int k;
    for (k = 0; k < ng; k += 2, v += 8) {
#if defined(__ARM_NEON) || defined(__ARM_NEON__)
        const float32x4_t a = vld1q_f32(v), b = vld1q_f32(v + 4);
        vst1_f32(g + k, vpmax_f32(vpmax_f32(vget_low_f32(a), vget_high_f32(a)), vpmax_f32(vget_low_f32(b), vget_high_f32(b))));
#else
        int i;
        for (i = 0; i < 2; i++) {
            const float *q = v + 4 * i, a = q[0] > q[1] ? q[0] : q[1], b = q[2] > q[3] ? q[2] : q[3];
            g[k + i] = a > b ? a : b;
        }
#endif
    }
}

/* Crête vraie des deux voies après chaque trame, jusqu'à la suivante : pk[i], pour la trame reçue taps / 2 plus tôt.
 * Le filtre de mesure coûte cher : il n'est calculé, par groupes de 4 trames, que là où il peut changer le gain. Ailleurs, pk
 * garde la crête des échantillons, et le gain est le même au bit près :
 * - la crête possible (w1, w2) reste sous le plafond : rien à retenir ;
 * - ou des échantillons au moins aussi hauts la précèdent et la suivent, dans la même fenêtre du minimum : elle ne le fixe jamais. */
static void lim_peaks(lim_t *l, double (*y)[BLOCK], int n, float *pk)
{
    enum { GRP = BLOCK / 4, NEAR = LIM_NMAX / 4, LEN = LIM_TAPS + BLOCK };   /* groupes ; portée des voisins ; trames, au plus */
    const int keep = l->taps - 1, mid = l->taps / 2 - 1, ng = (n + 3) / 4, near = (int)l->win / 8 - 1, nc = l->taps / 4 + 1;
    const int nx = (keep + n + 3) / 4;
    const float quiet = (float)l->quiet, low = (float)(0.999 * LIM_CEIL), w1 = (float)(1.001 * l->w1), w2 = (float)(1.001 * l->w2);
    float top[2], ends[2][GRP + 4], before[GRP + NEAR + 8], after[GRP + NEAR + 8], ax[LEN + 8], v[LEN + 8], q[LEN / 4 + 8];
    int ch, i, g;

    if (!l->np) {                                    /* Pi 2 : la plus haute des deux voies */
        for (i = 0; i < n; i++)
            pk[i] = (float)fmax(fabs(y[0][i]), fabs(y[1][i]));
        return;
    }
    memset(pk, 0, (BLOCK + 4) * sizeof *pk);
    for (ch = 0; ch < 2; ch++) {
        float *x = l->x[ch];
        for (i = 0; i < n; i++)
            x[keep + i] = (float)y[ch][i];
        memset(x + keep + n, 0, (size_t)(LEN + 4 - keep - n) * sizeof *x);   /* dernier groupe : trames de trop, sans usage */
        for (i = 0; i < 4 * nx; i += 4)
            LIM_ST(ax + i, LIM_ABS(LIM_LD(x + i)));
        memset(ax + 4 * nx, 0, 8 * sizeof *ax);
        lim_quads(ax, q, nx);
        for (g = 0, top[ch] = 0; g < nx; g++)
            top[ch] = q[g] > top[ch] ? q[g] : top[ch];
        if (top[ch] <= quiet)
            continue;
        for (i = 0; i < 4 * ng; i += 4) {
            const lim_v4 a = LIM_LD(ax + mid + i);
            LIM_ST(pk + i, LIM_MAX(LIM_LD(pk + i), a));
            LIM_ST(v + i, LIM_MAX(a, LIM_LD(ax + mid + i + 1)));
        }
        memset(v + 4 * ng, 0, 4 * sizeof *v);
        lim_quads(v, ends[ch], ng);
    }
    if (top[0] > quiet || top[1] > quiet) {
        memset(before, 0, sizeof before);            /* avant et après l'appel : inconnus, donc calculés */
        lim_quads(pk, before + near, ng);
        before[near + ng] = 0;
        memcpy(after, before + near, sizeof before - (size_t)near * sizeof *before);
        memset(after + (GRP + NEAR + 8 - near), 0, (size_t)near * sizeof *after);
        lim_slide(before, ng, near);                 /* groupes g - near à g - 1 */
        lim_slide(after + 1, ng, near);              /* groupes g + 1 à g + near : after[g + 1] */
    }
    for (ch = 0; ch < 2; ch++) {
        float *x = l->x[ch];
        if (top[ch] > quiet) {
            const float add = w1 * top[ch];
            for (i = 0; i < 4 * (ng + nc - 1); i += 4)   /* courbure du son */
                LIM_ST(v + i, LIM_BEND(LIM_LD(x + i), LIM_LD(x + i + 1), LIM_LD(x + i + 2)));
            for (i = keep + n - 2; i < LEN + 8; i++)
                v[i] = 0;
            lim_quads(v, q, ng + nc - 1);
            memset(q + ng + nc - 1, 0, 4 * sizeof *q);
            lim_slide(q, ng, nc);
            for (g = 0; g < ng; g++) {
                const float m = 1.001f * ends[ch][g] + w2 * q[g] + add;
                if (m > low && !(before[g] >= m && after[g + 1] >= m))
                    lim_peak4(l, x + 4 * g, pk + 4 * g);
            }
        }
        memmove(x, x + n, (size_t)keep * sizeof *x);
    }
}

/* n trames, en place ; à appeler seulement en service ou en fondu. Renvoie la plus forte réduction du bloc (0 à 1). */
static double lim_block(lim_t *l, int on, double fs, double (*y)[BLOCK], int n)
{
    const uint32_t m = LIM_RING - 1;
    const double kr = 1.0 - exp(-1.0 / (LIM_REL * fs)), m0 = l->mix, step = n / (0.020 * fs), one = LIM_ONE;
    const long hold = (long)(LIM_HOLD * fs);
    float pk[BLOCK + 4];
    uint32_t nm, win;
    double m1, low = 1.0;
    int i;

    if (m0 == 0.0 && l->warm == 0)
        lim_init(l, fs, 0);
    nm = (uint32_t)l->n - 1;
    win = l->win;
    m1 = !on ? fmax(0.0, m0 - step) : m0 > 0.0 || l->warm > (long)l->delay ? fmin(1.0, m0 + step) : 0.0;
    if (!on && m1 == 0.0)
        l->warm = 0;
    else if (l->warm <= (long)l->delay)
        l->warm += n;
    lim_peaks(l, y, n, pk);
    for (i = 0; i < n; i++) {
        const uint32_t w = l->w++, o = (w - l->delay) & m;
        const double a = y[0][i], b = y[1][i], mx = m0 == 1.0 && m1 == 1.0 ? 1.0 : m0 + (m1 - m0) * ((i + 1.0) / n);
        const double p = pk[i];
        double g = 1.0;
        if (p > LIM_CEIL && !l->busy)
            l->busy = win + 1;
        l->y[0][w & m] = a;
        l->y[1][w & m] = b;
        if (l->busy) {
            const int32_t want = p > LIM_CEIL ? (int32_t)(LIM_CEIL / p * one) : LIM_ONE;
            int32_t v;
            double lo;
            while (l->qt != l->qh && l->q[(l->qt - 1) & m].v >= want)
                l->qt--;
            l->q[l->qt & m].at = w;
            l->q[l->qt++ & m].v = want;
            while (w - l->q[l->qh & m].at >= win)
                l->qh++;
            lo = l->q[l->qh & m].v / one;            /* minimum de la fenêtre */
            if (lo < l->r) {
                l->r = lo;
                l->hold = hold;
            } else if (l->r < 1.0) {
                if (lo < 1.0 && lo < l->r * 1.002)    /* crêtes de même hauteur (son tenu) : le gain ne bouge pas */
                    l->hold = hold;
                else if (l->hold > 0)
                    l->hold--;
                else {
                    l->r = fmin(lo, l->r + (1.0 - l->r) * kr);
                    if (l->r > 0.99999 && lo == 1.0)
                        l->r = 1.0;
                }
            }
            v = (int32_t)(l->r * one);
            l->s1 += v - l->b1[w & nm];
            l->b1[w & nm] = v;
            v = (int32_t)(l->s1 >> l->sh);
            l->s2 += v - l->b2[w & nm];
            l->b2[w & nm] = v;
            v = (int32_t)(l->s2 >> l->sh);
            g = v / one;
            low = fmin(low, g);
            if (l->r < 1.0 || v < LIM_ONE)
                l->busy = win + 1;
            else if (--l->busy == 0)                 /* tout est revenu à 1 : le son passe tel quel */
                l->qh = l->qt = 0;
        }
        if (mx == 1.0) {
            y[0][i] = l->y[0][o] * g;
            y[1][i] = l->y[1][o] * g;
        } else {
            y[0][i] = a + (l->y[0][o] * g - a) * mx;
            y[1][i] = b + (l->y[1][o] * g - b) * mx;
        }
    }
    l->mix = m1;
    return 1.0 - low;
}

/* Mixage (voir « Mixage ») : état de la matrice */
#define MX_SRC  (MX_CH + MX_FX)                      /* sources : voies, puis retours des effets */
#define MX_OUT  MX_FX                                /* destinations : effets, puis sortie */
#define MX_DST  (MX_FX + 1)
typedef struct {
    int    act;             /* en service, ou en route vers les effets en série */
    double g[MX_SRC][MX_DST];   /* gains appliqués en fin de bloc précédent : [source][destination] */
    int    place;           /* place en cours des filtres : MXF_SEND, MXF_IN, MXF_SIR */
    double fon;             /* retour des filtres en départ et retour (fondu avec leur bypass) */
    long   fidle;           /* trames depuis que plus rien n'entre dans les filtres */
} mixer_t;

#define MV (1 + (NG + 3) / 4)                        /* vecteurs de mesure : paramétrique (0), graphique (1 et suivants) */
_Static_assert(NB == 4, "un vecteur de mesure par égaliseur paramétrique");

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
    int    an;              /* bandes mesurables du graphique (centre < 0,45 fs) */
    int    bands_on;        /* niveaux par bande calculés (une page les affiche) */
    mcoef4_t mc[MV];        /* filtres de mesure, appliqués deux fois : vecteur 0, bandes du paramétrique (passe-bande,
                             * ou passe-bas / passe-haut en plateau) ; vecteurs suivants, passe-bandes du graphique */
    mstate4_t ms[MV];
    long   peq_idle;        /* trames depuis que le paramétrique est en bypass, fondu fini */
    long   peq_warm;        /* trames calculées par ses filtres depuis leur dernière remise à zéro */
    fltu_t fu[2];           /* filtre résonant double */
    sir_t  sir;             /* sirène dub */
    fx_t   fx;              /* écho et réverbération */
    dly_t  dly;             /* délai analogique */
    lim_t  lim;             /* limiteur de sortie */
    mixer_t mx;             /* mixage : départs et retours d'effets */
    int    blown;           /* valeur non finie en sortie (calcul instable) : traitements à remettre à zéro */
} dsp_t;

/* Mixage : gains de la matrice (voir « Mixage ») */
static int mx_want(const eq_t *t) { return t->mix_on && !t->mix_bypass; }

static double mx_lin(double db) { return db <= MIX_OFF ? 0.0 : db == 0.0 ? 1.0 : pow(10.0, db / 20.0); }

/* Gains de la matrice : ceux du mixage, ou (on = 0) ceux qui reproduisent les effets en série. */
static void mx_gains(const eq_t *t, int on, double g[MX_SRC][MX_DST])
{
    int c, a, b;
    memset(g, 0, sizeof(double) * MX_SRC * MX_DST);
    if (!on) {
        for (a = 0; a < MX_SRC; a++)
            for (b = MX_DLY; b <= MX_OUT; b++)
                g[a][b] = a != MX_CH + MX_FLT && (a < MX_CH || b > a - MX_CH);
        return;
    }
    for (c = 0; c < MX_CH; c++) {
        const double lv = t->mix_mute[c] ? 0.0 : mx_lin(t->mix_level[c]);
        const double base = t->mix_mute[c] ? 0.0 : t->mix_pre[c] ? 1.0 : lv;
        g[c][MX_OUT] = lv;
        for (b = 0; b < MX_FX; b++)
            g[c][b] = b == MX_FLT && t->mix_flt != MXF_SEND ? 0.0 : base * t->mix_send[c][b] / 100.0;
    }
    for (a = 0; a < MX_FX; a++) {
        const double r = t->mix_rmute[a] ? 0.0 : mx_lin(t->mix_ret[a]);
        if (a == MX_FLT && t->mix_flt != MXF_SEND)
            continue;
        g[MX_CH + a][MX_OUT] = r;
        for (b = a + 1; b < MX_FX; b++)
            g[MX_CH + a][b] = t->mix_feed[a][b] ? r : 0.0;
    }
}

/* Au démarrage du moteur : directement au réglage du mixage, sans passer par les effets en série. */
static void mx_init(mixer_t *x, const eq_t *t)
{
    memset(x, 0, sizeof *x);
    if (!mx_want(t))
        return;
    x->act = 1;
    mx_gains(t, 1, x->g);
    x->place = t->mix_flt;
    x->fon = x->place == MXF_SEND && t->flt_on && (!t->flt_bypass || !t->flt2_bypass) ? 1.0 : 0.0;
}

static void dsp_design(dsp_t *d)
{
    int i;
    for (i = 0; i < NB; i++) {
        const band_t *b = &d->cur.b[i];
        d->c[i] = design_eq(!b->shelf ? PEAK : i == 0 ? LOWSHELF : HIGHSHELF, d->fs, b->freq, b->gain, b->q);
        bq_adapt(&d->c[i], &d->st[0][i]);
        bq_adapt(&d->c[i], &d->st[1][i]);
        /* indicateur de la bande : une octave autour de sa fréquence, ou tout ce que couvre son plateau */
        meter_set(&d->mc[0], i, design(!b->shelf ? BANDPASS : i == 0 ? LOWPASS : HIGHPASS, d->fs,
                                       fmin(b->freq, d->fs * 0.45), 0.0, b->shelf ? M_SQRT1_2 : GEQ_Q));
    }
}

/* Gain que la bande doit atteindre : 0 dB en bypass (filtre neutre), KILL_DB si elle est coupée,
 * sinon celui réglé. */
static double band_target(const band_t *b) { return b->byp ? 0.0 : b->kill ? KILL_DB : b->gain; }

static void geq_design(dsp_t *d, int i)
{
    d->gc[i] = design_eq(PEAK, d->fs, GEQ_F[i], d->cur.geq[i], GEQ_Q);
    bq_adapt(&d->gc[i], &d->gst[0][i]);
    bq_adapt(&d->gc[i], &d->gst[1][i]);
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
    for (i = 0; i < 2; i++) {
        fset_t t = fset(e, i);
        fltu_init(&d->fu[i], &t, e->flt_on);
    }
    sir_init(&d->sir);
    lim_init(&d->lim, fs, e->lim_on);
    mx_init(&d->mx, e);
    dsp_design(d);
    for (i = 0; i < NG; i++) {
        geq_design(d, i);
        if (GEQ_F[i] <= fs * 0.45) {
            meter_set(&d->mc[1 + i / 4], i % 4, design(BANDPASS, fs, GEQ_F[i], 0.0, GEQ_Q));
            d->an = i + 1;
        }
    }
    fx_alloc(&d->fx, fs);
    dly_alloc(&d->dly, fs);
}

static void dsp_free(dsp_t *d)
{
    free(d->fx.mem);
    d->fx.mem = NULL;
    d->fx.ok = 0;
    free(d->dly.mem);
    d->dly.mem = NULL;
    d->dly.ok = 0;
}

/* ------------------------------------------------------------------ Mesures */

typedef struct { double peak, sum; int clip; } meter_t;

typedef struct {
    meter_t in[2], out[2];
    double  band[NG];       /* somme des carrés par bande de l'égaliseur graphique (sortie, G+D)/2 */
    double  pband[NB];      /* idem, bandes de l'égaliseur paramétrique */
    long    frames;
    long    processed;      /* trames calculées (pas recopiées au bit près) : 0 = sortie bit-perfect */
    double  lim;            /* limiteur : plus forte réduction, 0 à 1 */
    double  mix[MX_SRC];    /* mixage : crête de chaque voie et de chaque retour, après fader */
} meters_t;

static double to_db(double x) { return x > 1e-6 ? 20.0 * log10(x) : -120.0; }

/* ------------------------------------------------------------------ Traitement */

/* Traite n trames stéréo (entiers 32 bits normalisés) et écrit le flux commun : stéréo, entiers 32 bits à
 * 24 bits utiles (octet de poids faible nul). */
#define PEQ_COOL 10.0           /* s de bypass après lesquelles les filtres du paramétrique ne sont plus calculés */
#define PEQ_WARM 0.1            /* s de calcul à blanc de filtres froids avant le fondu de retour */

/* Envoi demandé vers un effet (0 à 1) : coupé en bypass et quand le plugin est désactivé. */
static double fx_send(const eq_t *t, double level) { return t->fx_on && !t->fx_bypass ? level / 100.0 : 0.0; }

/* Écho, sur n trames : x y entre, son retour s'ajoute à y (x et y peuvent être le même son : effets en série). send_t :
 * envoi demandé (0 à 1). fed = 0 : x n'est que du silence (départs du mixage fermés) ; l'effet s'arrête une fois sa traîne
 * éteinte, et repart sans fondu d'entrée dès que du son lui arrive. Renvoie 1 si l'écho a été calculé. */
static int echo_block(dsp_t *d, double (*in)[BLOCK], double (*y)[BLOCK], int n, double send_t, int fed)
{
    fx_t *x = &d->fx;
    const eq_t *t = &d->tgt;
    const double fs = d->fs, ks = 1.0 - exp(-FX_SUB / (0.010 * fs)), kd = 1.0 - exp(-FX_SUB / (0.050 * fs));
    const double fade = FX_SUB / (0.020 * fs);
    const double dt = clampd(round(t->echo_time * fs / 1000.0), 1.0, x->emax);
    double peak = 0.0;
    int out_t, s0, i;

    if (!x->eact) {
        if (send_t <= 0.0 || !fed) {
            x->esend = fed ? 0.0 : send_t;
            return 0;
        }
        x->eact = 1;                                 /* départ : lignes vides, réglages pris tels quels */
        x->el[0].filled = x->el[1].filled = 0;
        x->es[0] = x->es[1] = 0.0;
        x->ed = dt;
        x->eout = 1.0;
        x->eping = t->echo_ping;
        x->equiet = x->etrail = 0;
        d->cur.echo_fb = t->echo_fb;
        d->cur.echo_tone = t->echo_tone;
    }
    x->etrail = x->esend == 0.0 && send_t == 0.0 ? x->etrail + n : 0;
    out_t = t->fx_on && x->etrail < FX_TRAIL_S * fs;
    for (s0 = 0; s0 < n; s0 += FX_SUB) {
        const int len = n - s0 < FX_SUB ? n - s0 : FX_SUB;
        const double e0 = x->esend, o0 = x->eout, p0 = x->eping, d0 = x->ed, inv = 1.0 / len;
        double e1, o1, p1, d1, fb, g;
        approach(&x->esend, send_t, ks, 0.0005);
        e1 = x->esend;
        o1 = x->eout = out_t ? fmin(1.0, o0 + fade) : fmax(0.0, o0 - fade);
        p1 = x->eping = t->echo_ping ? fmin(1.0, p0 + fade) : fmax(0.0, p0 - fade);
        d1 = x->ed = glide(d0, dt, len, kd);
        approach(&d->cur.echo_fb, t->echo_fb, ks, 0.01);
        approach_log(&d->cur.echo_tone, t->echo_tone, ks);
        fb = d->cur.echo_fb / 100.0;
        g = tan(M_PI * d->cur.echo_tone / fs);
        g /= 1.0 + g;
        for (i = 0; i < len; i++) {
            const double u = (i + 1) * inv, es = e0 + (e1 - e0) * u, p = p0 + (p1 - p0) * u, o = o0 + (o1 - o0) * u;
            const double xl = in[0][s0 + i], xr = in[1][s0 + i], dd = d0 == d1 ? d0 : d0 + (d1 - d0) * u;
            double tl = dl_read(&x->el[0], dd), tr = dl_read(&x->el[1], dd), v, wl, wr;
            v = (tl - x->es[0]) * g; tl = v + x->es[0]; x->es[0] = tl + v;   /* tonalité : passe-bas trapézoïdal */
            v = (tr - x->es[1]) * g; tr = v + x->es[1]; x->es[1] = tr + v;
            wl = es * xl + fb * tl;                  /* stéréo : chaque voie dans sa ligne */
            wr = es * xr + fb * tr;
            if (p != 0.0) {                          /* ping-pong : son mono à gauche, répétitions croisées */
                wl += (es * 0.5 * (xl + xr) + fb * tr - wl) * p;
                wr += (fb * tl - wr) * p;
            }
            dl_write(&x->el[0], wl);
            dl_write(&x->el[1], wr);
            y[0][s0 + i] += o * tl;
            y[1][s0 + i] += o * tr;
            v = fmax(fabs(tl), fabs(tr));
            if (v > peak)
                peak = v;
        }
    }
    /* fin : retour coupé, ou plus rien n'entre et la traîne est éteinte depuis un tour complet de la ligne */
    if (((x->esend == 0.0 && send_t == 0.0) || !fed) && peak < FX_QUIET)
        x->equiet += n;
    else
        x->equiet = 0;
    if (x->eout == 0.0)
        x->esend = 0.0;
    if (x->eout == 0.0 || x->equiet > x->ed + n)
        x->eact = 0;
    return 1;
}

/* Délai analogique (voir en tête des effets) demandé : plugin activé et hors bypass. */
static int dly_want(const eq_t *t) { return t->dly_on && !t->dly_bypass; }

static uint32_t dly_rand(dly_t *x)                  /* xorshift32 */
{
    uint32_t s = x->seed;
    s ^= s << 13; s ^= s >> 17; s ^= s << 5;
    return x->seed = s;
}

/* Écart de modulation en fin de tranche (trames) pour chaque voie ; fait avancer les oscillateurs de len trames. */
static void dly_lfo(dly_t *x, double fs, int mode, double tms, int len, double m[2])
{
    const double depth = x->mod / 100.0 * fs / 1000.0;   /* ms -> trames */
    int c;
    if (mode == DLY_TAPE) {
        double w;
        x->ph += 0.55 * len / fs;
        x->phf += 6.3 * len / fs;
        x->ph -= floor(x->ph);
        x->phf -= floor(x->phf);
        if ((x->rclock -= len) <= 0) {               /* dérive : nouvelle cible au hasard toutes les 0,3 à 0,7 s */
            x->rt = dly_rand(x) / 2147483648.0 - 1.0;
            x->rclock = (0.3 + 0.4 * (dly_rand(x) / 4294967296.0)) * fs;
        }
        x->rv += (x->rt - x->rv) * (1.0 - exp(-len / (0.25 * fs)));
        w = depth * ((0.25 + 0.004 * tms) * sin(2 * M_PI * x->ph) + 0.04 * sin(2 * M_PI * x->phf)
                     + (0.08 + 0.0012 * tms) * x->rv);
        m[0] = m[1] = w;
    } else {
        x->ph += 0.7 * len / fs;
        x->ph -= floor(x->ph);
        for (c = 0; c < 2; c++) {
            double ph = x->ph + 0.25 * c, tri;
            ph -= floor(ph);
            tri = ph < 0.5 ? 4.0 * ph - 1.0 : 3.0 - 4.0 * ph;
            m[c] = depth * (0.3 + 0.003 * tms) * tri;
        }
    }
}

/* Délai analogique, sur n trames. Effets en série (dry nul) : in et y sont le même son, mélangé en place au son retardé.
 * Mixage (dry : BLOCK valeurs) : y reçoit le son retardé seul, à son niveau plein, et dry le gain à donner au son direct :
 * 1, sauf pendant le fondu avec les effets en série, où le mélange du délai le règle. fed : voir echo_block ; mixer : 1 =
 * réglage visé celui du mixage. Renvoie 1 si le délai a été calculé. */
static int dly_block(dsp_t *d, double (*in)[BLOCK], double (*y)[BLOCK], int n, double *dry, int fed, int mixer)
{
    dly_t *x = &d->dly;
    const eq_t *t = &d->tgt;
    const double fs = d->fs, ks = 1.0 - exp(-FX_SUB / (0.010 * fs)), kd = 1.0 - exp(-FX_SUB / (0.050 * fs));
    const double fade = FX_SUB / (0.020 * fs);
    const double dt = clampd(t->dly_time * fs / 1000.0, 2.0, x->dmax - DLY_MOD_MS * fs / 1000.0 - 2.0);
    const int want = dly_want(t), mode = t->dly_mode;
    float peak = 0.0f;
    int s0, i, c, idle;

    if (!x->act) {
        if (!want || !fed) {
            x->send = fed ? 0.0 : want;
            return 0;
        }
        x->act = 1;                                  /* départ : lignes vides, réglages pris tels quels, fondu d'entrée */
        x->l[0].filled = x->l[1].filled = 0;
        memset(x->hs, 0, sizeof x->hs);
        memset(x->ls, 0, sizeof x->ls);
        x->dd = dt;
        x->dry = 1.0;
        x->wet = mixer ? 1.0 : 0.0;
        x->mix = t->dly_mix;
        x->fb = t->dly_fb;
        x->tone = t->dly_tone;
        x->low = t->dly_low;
        x->drive = t->dly_drive;
        x->mod = t->dly_mod;
        x->ph = x->phf = x->rv = x->rt = x->rclock = 0.0;
        x->m[0] = x->m[1] = 0.0;
        x->quiet = x->trail = 0;
    }
    x->trail = x->send == 0.0 && !want ? x->trail + n : 0;
    for (s0 = 0; s0 < n; s0 += FX_SUB) {
        const int len = n - s0 < FX_SUB ? n - s0 : FX_SUB;
        const double inv = 1.0 / len, e0 = x->send, w0 = x->wet, r0 = x->dry, d0 = x->dd;
        double e1, w1, r1, d1, mt[2], m0[2] = { x->m[0], x->m[1] }, a, wt, rt, fb, g, bias, z0, nz, gl, fc, tms;
        svf_t lc[2];
        int two = mode == DLY_BBD;
        approach(&x->mix, t->dly_mix, ks, 0.01);
        approach(&x->fb, t->dly_fb, ks, 0.01);
        approach_log(&x->tone, t->dly_tone, ks);
        approach_log(&x->low, t->dly_low, ks);
        approach(&x->drive, t->dly_drive, ks, 0.01);
        approach(&x->mod, t->dly_mod, ks, 0.01);
        a = x->mix / 100.0 * M_PI_2;
        wt = mixer ? 1.0 : sin(a);
        rt = mixer ? 1.0 : cos(a);
        e1 = x->send = want ? fmin(1.0, e0 + fade) : fmax(0.0, e0 - fade);
        /* répétitions laissées s'éteindre en bypass, coupées au bout de FX_TRAIL_S ; plugin désactivé : coupées */
        w1 = x->wet = t->dly_on && x->trail < FX_TRAIL_S * fs ? (w0 < wt ? fmin(wt, w0 + fade) : fmax(wt, w0 - fade))
                                                           : fmax(0.0, w0 - fade);
        r1 = x->dry = want ? (r0 < rt ? fmin(rt, r0 + fade) : fmax(rt, r0 - fade)) : fmin(1.0, r0 + fade);
        d1 = x->dd = glide(d0, dt, len, kd);
        tms = d1 * 1000.0 / fs;
        dly_lfo(x, fs, mode, tms, len, mt);
        x->m[0] = mt[0];
        x->m[1] = mt[1];
        fb = x->fb / 100.0;
        g = 1.0 + 2.0 * x->drive / 100.0;            /* saturation : gain d'entrée, plafond 1/g */
        bias = mode == DLY_TAPE ? 0.05 * x->drive / 100.0 : 0.0;   /* bande : légère asymétrie (harmoniques paires) */
        z0 = soft(g * bias);                         /* sortie au repos, retirée (pas de continu) */
        nz = 1.0 / (g * soft_slope(g * bias));       /* pente au repos ramenée à 1 */
        gl = tan(M_PI * x->low / fs);
        gl /= 1.0 + gl;
        fc = x->tone;
        if (two)                                     /* BBD : bande passante de l'horloge, d'après le temps */
            fc = fmin(fc, 0.8 * DLY_STAGES / (4.0 * fmax(tms, 1.0) / 1000.0));
        fc = fmin(fc, fs * 0.45);
        lc[0] = svf_coef(fs, fc, two ? 0.5411961 : M_SQRT1_2);
        lc[1] = svf_coef(fs, fc, 1.3065630);
        {
            /* boucle en simple précision : sur le Cortex-A7 du Pi 2, le calcul en double n'est pas pipeliné et
             * coûtait deux fois plus ; position de lecture et mélange de sortie restent en double */
            const float ffb = (float)fb, fg = (float)g, fbias = (float)bias, fz0 = (float)z0, fnz = (float)nz;
            const float fgl = (float)gl;
            float hs[2] = { (float)x->hs[0], (float)x->hs[1] }, s1[2][2], s2[2][2], qa1[2], qa2[2], qa3[2];
            for (c = 0; c < 2; c++) {
                int st;
                for (st = 0; st < 2; st++) {
                    s1[c][st] = (float)x->ls[c][st].s1;
                    s2[c][st] = (float)x->ls[c][st].s2;
                }
                qa1[c] = (float)lc[c].a1; qa2[c] = (float)lc[c].a2; qa3[c] = (float)lc[c].a3;   /* étage c */
            }
            /* rampes linéaires sur la tranche, avancées pas à pas (position de lecture en double) */
            const double dws = (w1 - w0) * inv, drs = (r1 - r0) * inv;
            const float des = (float)((e1 - e0) * inv);
            double ws = w0, rs = r0, pos[2], dpos[2];
            float es = (float)e0;
            for (c = 0; c < 2; c++) {
                pos[c] = d0 + m0[c];
                dpos[c] = (d1 - d0 + mt[c] - m0[c]) * inv;
            }
            for (i = 0; i < len; i++) {
                ws += dws; rs += drs; es += des;
                if (dry)
                    dry[s0 + i] = rs;
                for (c = 0; c < 2; c++) {
                    const double xin = in[c][s0 + i];
                    const float r = dl_read4f(&x->l[c], clampd(pos[c] += dpos[c], 2.0, x->dmax));
                    float v = es * (float)xin + ffb * r, lo, lp;
                    int st;
                    lo = (v - hs[c]) * fgl;              /* coupe-bas : passe-haut trapézoïdal à un pôle */
                    lp = lo + hs[c];
                    hs[c] = lp + lo;
                    v -= lp;
                    for (st = 0; st <= two; st++) {      /* passe-bas : un étage (bande), deux (BBD) */
                        const int q = two ? st : 0;
                        float v3 = v - s2[c][st], v1 = qa1[q] * s1[c][st] + qa2[q] * v3;
                        float v2 = s2[c][st] + qa2[q] * s1[c][st] + qa3[q] * v3;
                        s1[c][st] = 2.0f * v1 - s1[c][st];
                        s2[c][st] = 2.0f * v2 - s2[c][st];
                        v = v2;
                    }
                    v = (softf(fg * (v + fbias)) - fz0) * fnz;   /* saturation douce, pente 1 au repos */
                    x->l[c].buf[x->l[c].w & x->l[c].mask] = v + 1e-18f;
                    x->l[c].w++;
                    if (x->l[c].filled <= x->l[c].mask)
                        x->l[c].filled++;
                    y[c][s0 + i] = dry ? ws * r : rs * xin + ws * r;
                    if (fabsf(r) > peak)
                        peak = fabsf(r);
                }
            }
            for (c = 0; c < 2; c++) {
                int st;
                x->hs[c] = hs[c];
                for (st = 0; st < 2; st++) {
                    x->ls[c][st].s1 = s1[c][st];
                    x->ls[c][st].s2 = s2[c][st];
                }
            }
        }
    }
    /* fin : plus rien n'entre, son direct revenu, et ligne éteinte depuis un tour complet (ou retour coupé) */
    idle = ((x->send == 0.0 && !want) || !fed) && x->dry == 1.0;
    if (idle && peak < FX_QUIET)
        x->quiet += n;
    else
        x->quiet = 0;
    if (idle && (x->wet == 0.0 || x->quiet > x->dd + DLY_MOD_MS * fs / 1000.0 + n))
        x->act = 0;
    return 1;
}

/* Sortie : énergie de la traîne (gauche + droite) = celle du son qui y entre. Le calcul d'après le gain moyen des
 * lignes (0,5 x racine de (1 - g²) / g²) la surestime de 1 à 1,8 dB (lignes de gains inégaux) : 0,425, mesuré. */
#define REV_OUT 0.425

/* Gain et amortissement de chaque ligne d'après sa longueur, la durée et l'amortissement lissés. */
static void rev_coefs(dsp_t *d)
{
    fx_t *x = &d->fx;
    const double fs = d->fs, T = d->cur.rev_time, Th = T * (1.0 - REV_DAMP_MAX * d->cur.rev_damp / 100.0);
    const double c = cos(2.0 * M_PI * fmin(REV_FREF, 0.4 * fs) / fs);
    double g2 = 0.0;
    int i;
    for (i = 0; i < REV_N; i++) {
        const double L = x->rlen[i] / fs, g = pow(10.0, -3.0 * L / T);   /* -60 dB en T secondes */
        const double m = pow(10.0, -3.0 * L * (1.0 / Th - 1.0 / T));     /* atténuation de plus à 4 kHz, par tour */
        double b = 0.0;
        if (m < 0.999999) {                          /* passe-bas (1 - b) / (1 - b z^-1) : |H(4 kHz)| = m */
            const double m2 = m * m, p = 1.0 - m2 * c, q = 1.0 - m2;
            b = fmin(0.9999, (p - sqrt(fmax(0.0, p * p - q * q))) / q);
        }
        x->rka[i] = g * (1.0 - b);
        x->rkb[i] = b;
        g2 += g * g;
    }
    g2 /= REV_N;
    x->rn = REV_OUT * sqrt((1.0 - g2) / g2);
    x->rdirty = 0;
}

static void rev_clear(dline_t *l) { memset(l->buf, 0, (l->mask + 1) * sizeof(float)); }

/* Lecture d'une tranche de ligne : t[j] = échantillon écrit (d0 + (d1 - d0) (j + 1) / len) écritures avant la
 * position w + j. Retard entier constant : sans interpolation. */
static void rl_read(const dline_t *l, double d0, double d1, int len, double *t)
{
    const float *b = l->buf;
    const uint32_t m = l->mask, w = l->w;
    int j;
    if (d0 == d1 && d0 == floor(d0)) {
        const uint32_t k = (uint32_t)d0;
        for (j = 0; j < len; j++)
            t[j] = b[(w + j - k) & m];
    } else
        for (j = 0; j < len; j++) {
            const double dd = d0 + (d1 - d0) * (j + 1) / len;
            const uint32_t k = (uint32_t)dd;
            const double f = dd - k, a = b[(w + j - k) & m];
            t[j] = a + (b[(w + j - k - 1) & m] - a) * f;
        }
}

/* Réverbération, sur n trames : in y entre, son retour s'ajoute à y (mêmes règles qu'echo_block). */
static int rev_block(dsp_t *d, double (*in)[BLOCK], double (*y)[BLOCK], int n, double send_t, int fed)
{
    fx_t *x = &d->fx;
    const eq_t *t = &d->tgt;
    const double fs = d->fs, ks = 1.0 - exp(-FX_SUB / (0.010 * fs)), kd = 1.0 - exp(-FX_SUB / (0.050 * fs));
    const double fade = FX_SUB / (0.020 * fs), sc = rev_scale(t->rev_size) * fs / 1000.0;
    const double pre_t = fmax(1.0, round(t->rev_pre * fs / 1000.0)), H = 0.35355339059327373;
    double peak = 0.0, lt[REV_N];
    int out_t, s0, i, j, k, c;

    for (i = 0; i < REV_N; i++)
        lt[i] = round(REV_LEN_MS[i] * sc);
    if (!x->ract) {
        if (send_t <= 0.0 || !fed) {
            x->rsend = fed ? 0.0 : send_t;
            return 0;
        }
        x->ract = 1;                                 /* départ : lignes effacées (≈ 0,8 Mo à 96 kHz), réglages pris tels quels */
        for (i = 0; i < REV_N; i++) {
            rev_clear(&x->rl[i]);
            x->rs[i] = 0.0;
            x->rlen[i] = lt[i];
        }
        for (c = 0; c < 2; c++) {
            rev_clear(&x->rp[c]);
            for (k = 0; k < 4; k++)
                rev_clear(&x->ra[c][k]);
        }
        x->rpre = pre_t;
        x->rout = 1.0;
        x->rquiet = x->rtrail = 0;
        d->cur.rev_time = t->rev_time;
        d->cur.rev_damp = t->rev_damp;
        x->rdirty = 1;
    }
    x->rtrail = x->rsend == 0.0 && send_t == 0.0 ? x->rtrail + n : 0;
    out_t = t->fx_on && x->rtrail < FX_TRAIL_S * fs;
    for (s0 = 0; s0 < n; s0 += FX_SUB) {
        const int len = n - s0 < FX_SUB ? n - s0 : FX_SUB;
        const double e0 = x->rsend, o0 = x->rout, p0 = x->rpre, inv = 1.0 / len;
        double e1, o1, p1, u[2][FX_SUB], tp[REV_N][FX_SUB];
        approach(&x->rsend, send_t, ks, 0.0005);
        e1 = x->rsend;
        o1 = x->rout = out_t ? fmin(1.0, o0 + fade) : fmax(0.0, o0 - fade);
        p1 = x->rpre = glide(p0, pre_t, len, kd);
        if (approach_log(&d->cur.rev_time, t->rev_time, ks) | approach(&d->cur.rev_damp, t->rev_damp, ks, 0.01))
            x->rdirty = 1;
        /* 1. pré-délai : la tranche est écrite, puis lue (retard d'au moins une trame) */
        for (c = 0; c < 2; c++) {
            dline_t *l = &x->rp[c];
            for (j = 0; j < len; j++)
                l->buf[(l->w + j) & l->mask] = (float)((e0 + (e1 - e0) * (j + 1) * inv) * in[c][s0 + j]);
            rl_read(l, p0, p1, len, u[c]);           /* relative au début de la tranche, déjà écrite */
            l->w += len;
        }
        /* 2. diffuseurs passe-tout, l'un après l'autre sur la tranche */
        for (c = 0; c < 2; c++)
            for (k = 0; k < 4; k++) {
                dline_t *l = &x->ra[c][k];
                const double g = REV_AP_G[k];
                const uint32_t D = x->rad[c][k], m = l->mask, w = l->w;
                float *b = l->buf;
                for (j = 0; j < len; j++) {
                    const double z = b[(w + j - D) & m], v = u[c][j] + g * z;
                    b[(w + j) & m] = (float)v;
                    u[c][j] = z - g * v;
                }
                l->w += len;
            }
        /* 3. sortie des lignes (lues avant d'être écrites : chacune est plus longue qu'une tranche), gain et
         *    amortissement de chaque ligne */
        for (i = 0; i < REV_N; i++) {
            const double l0 = x->rlen[i];
            if (l0 != lt[i]) {                       /* taille changée : la longueur glisse, gains recalculés */
                x->rlen[i] = glide(l0, lt[i], len, kd);
                x->rdirty = 1;
            }
            rl_read(&x->rl[i], l0, x->rlen[i], len, tp[i]);
        }
        if (x->rdirty)
            rev_coefs(d);
        for (i = 0; i < REV_N; i++) {
            const double a = x->rka[i], bb = x->rkb[i];
            double st = x->rs[i];
            for (j = 0; j < len; j++)
                tp[i][j] = st = a * tp[i][j] + bb * st;
            x->rs[i] = st;
        }
        /* 4. matrice de Hadamard 8 x 8 (rapide), écriture dans les lignes avec l'entrée, sortie */
        for (j = 0; j < len; j++) {
            const double o = (o0 + (o1 - o0) * (j + 1) * inv) * x->rn, pl = u[0][j], pr = u[1][j];
            const double a0 = tp[0][j] + tp[1][j], a1 = tp[0][j] - tp[1][j], a2 = tp[2][j] + tp[3][j], a3 = tp[2][j] - tp[3][j];
            const double a4 = tp[4][j] + tp[5][j], a5 = tp[4][j] - tp[5][j], a6 = tp[6][j] + tp[7][j], a7 = tp[6][j] - tp[7][j];
            const double b0 = a0 + a2, b2 = a0 - a2, b1 = a1 + a3, b3 = a1 - a3;
            const double b4 = a4 + a6, b6 = a4 - a6, b5 = a5 + a7, b7 = a5 - a7;
            const double h[REV_N] = { b0 + b4, b1 + b5, b2 + b6, b3 + b7, b0 - b4, b1 - b5, b2 - b6, b3 - b7 };
            for (i = 0; i < REV_N; i++) {
                dline_t *l = &x->rl[i];
                l->buf[(l->w + j) & l->mask] = (float)(h[i] * H + (i & 1 ? pr : pl));
            }
            y[0][s0 + j] += o * (tp[0][j] + tp[2][j] + tp[4][j] + tp[6][j]);
            y[1][s0 + j] += o * (tp[1][j] + tp[3][j] + tp[5][j] + tp[7][j]);
        }
        for (i = 0; i < REV_N; i++)
            x->rl[i].w += len;
        /* 5. plus rien n'entre : énergie restant dans l'effet (sans compensation possible), pour l'arrêter */
        if ((e0 == 0.0 && e1 == 0.0) || !fed)
            for (j = 0; j < len; j++) {
                double e = u[0][j] * u[0][j] + u[1][j] * u[1][j];
                for (i = 0; i < REV_N; i++)
                    e += tp[i][j] * tp[i][j];
                if (e > peak)
                    peak = e;
            }
        else
            peak = 1.0;
    }
    if (((x->rsend == 0.0 && send_t == 0.0) || !fed) && peak < FX_QUIET * FX_QUIET)
        x->rquiet += n;
    else
        x->rquiet = 0;
    if (x->rout == 0.0)
        x->rsend = 0.0;
    if (x->rout == 0.0 || x->rquiet > x->rpre + 2.0 * x->rlen[REV_N - 1] + 50.0 * fs / 1000.0 + n)
        x->ract = 0;
    return 1;
}

/* ------------------------------------------------------------------ Mixage
 *
 * Plugin « Mixage » en service et hors bypass : les effets ne sont plus en série dans le son, mais branchés comme sur une
 * table de mixage. Deux voies, l'entrée son (après les égaliseurs) et la sirène, avec chacune un fader, une coupure et un
 * départ vers chaque effet ; quatre effets (filtres résonants, délai, écho, réverbération), chacun avec un retour réglable
 * et une coupure. La sortie est la somme des deux voies et des quatre retours.
 * - Les effets ne rendent ici que leur son propre : les départs remplacent l'envoi de l'écho et de la réverbération
 *   (« niveau ») et le mélange du délai, sans effet tant que le mixage est en service. Un effet en bypass ou dont le plugin
 *   est arrêté ne reçoit plus rien et se tait (répétitions et traîne s'éteignent d'elles-mêmes, comme d'habitude).
 * - Départs pris après le fader (la voie baissée, ses départs baissent avec elle) ou avant (l'effet seul s'entend, fader
 *   fermé). Voie coupée : ses départs aussi, dans les deux cas ; ce qui est déjà dans les effets s'y éteint.
 * - Filtres résonants : en départ et retour, ou en série sur une des deux voies, avant son fader et ses départs.
 * - Un effet peut en alimenter un autre, placé après lui (filtre, délai, écho, réverbération) : son retour, réglage et
 *   coupure compris, part aussi dans l'autre. Jamais en arrière : aucune boucle, donc aucun accrochage possible.
 * - Passage des effets en série au mixage, et retour : les effets en série sont un cas particulier de cette matrice
 *   (filtres sur l'entrée, tous les chemins vers l'avant ouverts). Le mixage part donc de ces gains-là et glisse vers les
 *   siens en quelques dizaines de ms, sans clic et sans vider les effets ; pareil au retour.
 * - Un effet qui ne reçoit rien n'est plus calculé une fois éteint ; entrée à 0 dB et effets muets : son au bit près. */
#define MX_IDLE 5.0                                  /* s sans son à l'entrée des filtres avant de ne plus les calculer */

/* Somme dans b les sources qui partent vers dst, chacune avec sa rampe de gain de g0 à g1 ; dry : gain du son direct des
 * voies (NULL : 1). peak (facultatif) : crête de chaque source dans cette somme. Renvoie 1 si une source y entre. */
static int mx_bus(double (*const src[MX_SRC])[BLOCK], const int act[MX_SRC], int nsrc, int dst,
                  double g0[MX_SRC][MX_DST], double g1[MX_SRC][MX_DST], const double *dry, double (*b)[BLOCK], int n, double *peak)
{
    const double rn = 1.0 / n;
    int s, ch, i, fed = 0;
    memset(b[0], 0, n * sizeof(double));
    memset(b[1], 0, n * sizeof(double));
    for (s = 0; s < nsrc; s++) {
        const double a = g0[s][dst], st = (g1[s][dst] - a) * rn;
        double pk = 0.0;
        if (!act[s] || (a == 0.0 && st == 0.0))
            continue;
        fed = 1;
        for (ch = 0; ch < 2; ch++) {
            const double *x = src[s][ch];
            double *o = b[ch];
            if (st == 0.0 && !(dry && s < MX_CH))    /* cas courant : gain stable */
                for (i = 0; i < n; i++) {
                    const double v = x[i] * a;
                    o[i] += v;
                    if (peak && fabs(v) > pk) pk = fabs(v);
                }
            else
                for (i = 0; i < n; i++) {
                    const double v = x[i] * (a + st * (i + 1)) * (dry && s < MX_CH ? dry[i] : 1.0);
                    o[i] += v;
                    if (peak && fabs(v) > pk) pk = fabs(v);
                }
        }
        if (peak && pk > peak[s])
            peak[s] = pk;
    }
    return fed;
}

/* Voies, effets et retours, sur les n trames de y (en place), à la place des effets en série. sra : la sirène sonne.
 * Renvoie 1 si le son a été modifié. */
static int mix_block(dsp_t *d, meters_t *m, double (*y)[BLOCK], int n, int sra)
{
    mixer_t *x = &d->mx;
    const eq_t *t = &d->tgt;
    const double fs = d->fs, tau = 0.010 * fs, k = 1.0 - exp(-n / tau), fstep = n / (0.020 * fs);
    const int want = mx_want(t), place = want ? t->mix_flt : MXF_IN;
    const double fxs = t->fx_on && !t->fx_bypass ? 1.0 : 0.0;
    double tg[MX_SRC][MX_DST], g0[MX_SRC][MX_DST], sig[MX_SRC][2][BLOCK], b[2][BLOCK], dry[BLOCK], f0, f1;
    double (*src[MX_SRC])[BLOCK], (*fl)[BLOCK];
    int act[MX_SRC] = { 1 }, i, j, ch, fed, fon, same = 1, mod;
    const double *dr = NULL;
    fset_t fs2[2] = { fset(t, 0), fset(t, 1) };

    for (i = 0; i < MX_SRC; i++)
        src[i] = i == MX_IN ? y : sig[i];
    if (!x->act) {                                   /* départ : gains des effets en série, filtres sur l'entrée */
        mx_gains(t, 0, x->g);
        x->act = 1;
        x->place = MXF_IN;
        x->fon = 0.0;
        x->fidle = 0;
    }
    mx_gains(t, want, tg);
    memcpy(g0, x->g, sizeof g0);
    for (i = 0; i < MX_SRC; i++)
        for (j = 0; j < MX_DST; j++) {
            approach(&x->g[i][j], tg[i][j], k, 1e-4);
            same &= x->g[i][j] == tg[i][j];
        }

    /* sirène : sa voie */
    if (sra) {
        memset(sig[MX_SIR], 0, sizeof sig[MX_SIR]);
        sir_block(&d->sir, t, fs, sig[MX_SIR], n);
        act[MX_SIR] = 1;
    }
    /* filtres : sur leur départ, ou en série sur une voie. Place changée : fondu vers le son sans filtre (retour fermé, en
     * départ et retour), puis reprise à l'autre place */
    fon = t->flt_on && place == x->place;
    f0 = f1 = x->fon;
    if (x->place == MXF_SEND) {
        fl = sig[MX_CH + MX_FLT];
        fed = mx_bus(src, act, MX_CH, MX_FLT, g0, x->g, NULL, fl, n, NULL);
        f1 = fon && (!t->flt_bypass || !t->flt2_bypass) ? fmin(1.0, f0 + fstep) : fmax(0.0, f0 - fstep);
    } else {
        fed = x->place == MXF_IN || sra;
        fl = src[x->place == MXF_IN ? MX_IN : MX_SIR];
    }
    x->fidle = fed ? 0 : x->fidle + n;
    if (x->fidle > (long)(MX_IDLE * fs)) {           /* plus rien n'entre, résonance éteinte : prêts à repartir, sans calcul */
        x->fidle = (long)(MX_IDLE * fs) + 1;
        for (j = 0; j < 2; j++)
            fltu_init(&d->fu[j], &fs2[j], fon);
        x->fon = x->place == MXF_SEND && (d->fu[0].mix != 0.0 || d->fu[1].mix != 0.0) ? 1.0 : 0.0;
        mod = 0;
    } else {
        if (x->place == MXF_SIR && !act[MX_SIR]) {   /* sirène muette : la résonance du filtre s'éteint */
            memset(sig[MX_SIR], 0, sizeof sig[MX_SIR]);
            act[MX_SIR] = d->fu[0].mix != 0.0 || d->fu[1].mix != 0.0;
        }
        mod = flt_unit(&d->fu[0], &fs2[0], fon, fs, tau, fl, n);
        mod |= flt_unit(&d->fu[1], &fs2[1], fon, fs, tau, fl, n);
        mod &= x->place == MXF_IN;                   /* ailleurs, l'entrée son n'est pas touchée : leur retour compte à part */
        x->fon = f1;
        if (x->place == MXF_SEND) {
            act[MX_CH + MX_FLT] = f0 != 0.0 || f1 != 0.0;
            if (f0 != 1.0 || f1 != 1.0)
                for (ch = 0; ch < 2; ch++)
                    for (i = 0; i < n; i++)
                        fl[ch][i] *= f0 + (f1 - f0) * (i + 1.0) / n;
        }
    }
    if (place != x->place && d->fu[0].mix == 0.0 && d->fu[1].mix == 0.0 && x->fon == 0.0) {
        x->place = place;
        x->fidle = 0;
        for (j = 0; j < 2; j++)
            fltu_init(&d->fu[j], &fs2[j], 0);
    }
    /* délai, écho, réverbération : chacun sur la somme de ses départs */
    if (d->dly.ok) {
        const double r0 = d->dly.act ? d->dly.dry : 1.0;
        fed = mx_bus(src, act, MX_CH + MX_DLY, MX_DLY, g0, x->g, NULL, b, n, NULL);
        act[MX_CH + MX_DLY] = dly_block(d, b, sig[MX_CH + MX_DLY], n, dry, fed, want);
        if (act[MX_CH + MX_DLY] && (r0 != 1.0 || d->dly.dry != 1.0))
            dr = dry;
    }
    if (d->fx.ok) {
        const double es = want ? fxs : fx_send(t, t->echo_level), rs = want ? fxs : fx_send(t, t->rev_level);
        fed = mx_bus(src, act, MX_CH + MX_ECHO, MX_ECHO, g0, x->g, dr, b, n, NULL);
        memset(sig[MX_CH + MX_ECHO], 0, sizeof sig[0]);
        act[MX_CH + MX_ECHO] = echo_block(d, b, sig[MX_CH + MX_ECHO], n, es, fed);
        fed = mx_bus(src, act, MX_CH + MX_REV, MX_REV, g0, x->g, dr, b, n, NULL);
        memset(sig[MX_CH + MX_REV], 0, sizeof sig[0]);
        act[MX_CH + MX_REV] = rev_block(d, b, sig[MX_CH + MX_REV], n, rs, fed);
    }
    /* sortie ; entrée à 0 dB et rien d'autre : y reste tel quel */
    mod |= dr != NULL || g0[MX_IN][MX_OUT] != 1.0 || x->g[MX_IN][MX_OUT] != 1.0;
    for (i = 1; i < MX_SRC; i++)
        mod |= act[i] && (g0[i][MX_OUT] != 0.0 || x->g[i][MX_OUT] != 0.0);
    mx_bus(src, act, MX_SRC, MX_OUT, g0, x->g, dr, b, n, m->mix);
    if (mod)
        for (ch = 0; ch < 2; ch++)
            memcpy(y[ch], b[ch], n * sizeof(double));
    if (!want && same && x->place == MXF_IN)         /* revenu aux effets en série : ils reprennent là où ils en sont */
        x->act = 0;
    return mod;
}

/* Traite au plus BLOCK trames, par étapes : chaque filtre passe sur tout le bloc. */
static void process_block(dsp_t *d, meters_t *m, const int32_t *in, int n, int32_t *out)
{
    const double tau = 0.010 * d->fs;                /* lissage des réglages : ~10 ms */
    const double k = 1.0 - exp(-n / tau);
    const double inv = 1.0 / 2147483648.0;
    double g0, g1, m0, m1, i0, i1, q0, q1, xb[2][BLOCK], yb[2][BLOCK], gin[2][2];
    const double rn = 1.0 / n;                       /* rampes de gain et fondus : (i + 1) / n */
    int i, j, ch, exact, changed = 0, ga[NG], gn = 0, pon, fxa, dla, pwant, fla, sra, lim, mxa;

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
    }

    g0 = d->gain_lin;
    g1 = d->cur.gain == 0.0 ? 1.0 : pow(10.0, d->cur.gain / 20.0);
    i0 = d->in_lin;
    i1 = d->cur.in_gain == 0.0 ? 1.0 : pow(10.0, d->cur.in_gain / 20.0);
    m0 = d->mix;                                     /* fondu enchaîné bypass ~20 ms */
    pwant = d->tgt.eq_on && !d->tgt.bypass;
    /* filtres froids (bypass prolongé, plugin réactivé) : ils tournent d'abord PEQ_WARM s à blanc, puis le fondu part */
    m1 = !pwant ? fmax(0.0, m0 - n / (0.020 * d->fs))
       : m0 > 0.0 || d->peq_warm >= (long)(PEQ_WARM * d->fs) ? fmin(1.0, m0 + n / (0.020 * d->fs)) : 0.0;
    q0 = d->gmix;                                    /* idem pour l'égaliseur graphique */
    q1 = d->tgt.geq_bypass || !d->tgt.geq_on ? fmax(0.0, q0 - n / (0.020 * d->fs)) : fmin(1.0, q0 + n / (0.020 * d->fs));
    if (q0 == 0.0 && q1 == 0.0) {                    /* en bypass, ou plugin désactivé : pas calculé, repart de zéro */
        gn = 0;
        memset(d->gst, 0, sizeof d->gst);
    }
    /* délai analogique : en calcul (répétitions comprises), ou qui démarre */
    dla = d->dly.ok && (d->dly.act || dly_want(&d->tgt));
    /* écho et réverbération : en calcul (traîne comprise), ou qui démarrent */
    fxa = d->fx.ok && (d->fx.eact || d->fx.ract || fx_send(&d->tgt, d->tgt.echo_level) > 0.0
                       || fx_send(&d->tgt, d->tgt.rev_level) > 0.0);
    /* filtres : en service ou en fondu ; sirène : déclenchée ou qui s'éteint */
    fla = d->fu[0].mix != 0.0 || d->fu[1].mix != 0.0 || (d->tgt.flt_on && (!d->tgt.flt_bypass || !d->tgt.flt2_bypass));
    sra = d->sir.act || d->sir.ext || (d->sir.gate && d->tgt.sir_on);
    /* limiteur : en service ou en fondu (même sans rien retenir, il retarde le son) */
    lim = d->tgt.lim_on || d->lim.mix != 0.0;
    if (!lim)
        d->lim.warm = 0;
    /* mixage : en service, ou en route vers les effets en série ; il dit lui-même s'il a touché au son */
    mxa = d->mx.act || mx_want(&d->tgt);
    /* égaliseurs, filtres et effets en bypass (ou le graphique à plat), gains d'entrée et de sortie nuls, sirène muette : copie
     * au bit près */
    exact = m0 == 0.0 && m1 == 0.0 && gn == 0 && i0 == 1.0 && i1 == 1.0 && g0 == 1.0 && g1 == 1.0
            && (mxa || (!fla && !fxa && !dla && !sra)) && !lim;

    /* 1. gain d'entrée et vumètres d'entrée ; xb : signal sec, yb : copie filtrée par le paramétrique.
     * Les filtres tournent aussi en bypass : leur état reste chaud pour le retour. */
    for (i = 0; i < n; i++) {
        double gi = i0 + (i1 - i0) * ((i + 1) * rn);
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
    /* 2. égaliseur paramétrique, fondu avec le signal sec (bypass). Ses filtres tournent aussi en
     *    bypass pendant PEQ_COOL s : leur état reste chaud pour un retour sans transitoire ; au-delà (et plugin
     *    désactivé, fondu fini), plus calculés, ils repartent de zéro */
    if (pwant || m0 != 0.0 || m1 != 0.0)
        d->peq_idle = 0;
    else if (d->peq_idle < (long)(PEQ_COOL * d->fs))
        d->peq_idle += n;
    pon = pwant || m0 != 0.0 || m1 != 0.0 || (d->tgt.eq_on && d->peq_idle < (long)(PEQ_COOL * d->fs));
    if (pon) {
        for (j = 0; j < NB; j++)
            biquad_block2(&d->c[j], &d->st[0][j], &d->st[1][j], yb[0], yb[1], n);
        if (d->peq_warm < (long)(PEQ_WARM * d->fs))
            d->peq_warm += n;
    } else {
        memset(d->st, 0, sizeof d->st);
        d->peq_warm = 0;
    }
    if (m0 == 0.0 && m1 == 0.0)                      /* bypass : le son sec */
        for (ch = 0; ch < 2; ch++)
            memcpy(yb[ch], xb[ch], n * sizeof(double));
    else if (m0 != 1.0 || m1 != 1.0)                 /* fondu (bypass basculé) ; en service : yb tel quel */
        for (ch = 0; ch < 2; ch++)
            for (i = 0; i < n; i++) {
                double mx = m0 + (m1 - m0) * ((i + 1) * rn), x = xb[ch][i];
                yb[ch][i] = x + (yb[ch][i] - x) * mx;
            }
    /* 3. égaliseur graphique (bandes à 0 dB sautées), fondu de même avec son bypass */
    for (ch = 0; ch < 2; ch++) {
        gin[ch][0] = d->gst[ch][0].x1;               /* bloc d'une trame : la précédente vient du bloc d'avant */
        bq_seen(&gin[ch][0], &gin[ch][1], yb[ch], n);
    }
    if (gn) {
        for (ch = 0; ch < 2; ch++)
            for (i = 0; i < n; i++)
                xb[ch][i] = yb[ch][i] + 1e-18;
        for (j = 0; j < gn; j++)
            biquad_block2(&d->gc[ga[j]], &d->gst[0][ga[j]], &d->gst[1][ga[j]], xb[0], xb[1], n);
        if (q0 == 1.0 && q1 == 1.0)                  /* en service, hors fondu */
            for (ch = 0; ch < 2; ch++)
                memcpy(yb[ch], xb[ch], n * sizeof(double));
        else
            for (ch = 0; ch < 2; ch++)
                for (i = 0; i < n; i++)
                    yb[ch][i] += (xb[ch][i] - yb[ch][i]) * (q0 + (q1 - q0) * ((i + 1) * rn));
    }
    if (q0 != 0.0 || q1 != 0.0)                      /* bandes à 0 dB : le son qui les traverse, pour repartir sans saut */
        for (ch = 0; ch < 2; ch++) {
            double x1 = gin[ch][0], x2 = gin[ch][1];
            for (j = 0; j < NG; j++) {
                if (d->cur.geq[j] == 0.0)
                    bq_through(&d->gst[ch][j], x1, x2);
                x1 = d->gst[ch][j].y1;
                x2 = d->gst[ch][j].y2;
            }
        }
    if (mxa) {
        /* 3 bis. mixage (plugin) : voies, départs et retours */
        if (mix_block(d, m, yb, n, sra))
            exact = 0;
    } else {
        /* 3 bis. filtres résonants 1 puis 2, par tranches de FLT_SUB trames : fréquence, résonance et gain lissés
         *        (~10 ms), coefficients recalculés à chaque tranche ; fondu avec le son qui leur arrive (bypass) */
        for (j = 0; j < 2; j++) {
            fset_t t = fset(&d->tgt, j);
            flt_unit(&d->fu[j], &t, d->tgt.flt_on, d->fs, tau, yb, n);
        }
        /* 3 bis 2. sirène dub et sons 8 bits (plugin), après les filtres, avant le délai et l'écho */
        if (sra)
            sir_block(&d->sir, &d->tgt, d->fs, yb, n);
        /* 3 ter. délai analogique (plugin), puis écho et réverbération (plugin), sur le son qui leur arrive */
        if (dla)
            dly_block(d, yb, yb, n, NULL, 1, 0);
        if (fxa) {
            echo_block(d, yb, yb, n, fx_send(&d->tgt, d->tgt.echo_level), 1);
            rev_block(d, yb, yb, n, fx_send(&d->tgt, d->tgt.rev_level), 1);
        }
    }
    /* 3 quater. gain général (sortie), lissé sur le bloc quand il change ; 0 dB : rien à calculer */
    if (g0 != 1.0 || g1 != 1.0) {
        if (g0 == g1)
            for (ch = 0; ch < 2; ch++)
                for (i = 0; i < n; i++)
                    yb[ch][i] *= g1;
        else
            for (ch = 0; ch < 2; ch++)
                for (i = 0; i < n; i++)
                    yb[ch][i] *= g0 + (g1 - g0) * ((i + 1) * rn);
    }
    /* 3 quinquies. limiteur, en dernier : la suite mesure et publie le son qui sort vraiment */
    if (lim)
        m->lim = fmax(m->lim, lim_block(&d->lim, d->tgt.lim_on, d->fs, yb, n));
    /* 4. niveau de chaque bande de la sortie (indicateurs), seulement si une page les affiche */
    if (d->bands_on) {
        float xm[BLOCK];
        for (i = 0; i < n; i++)
            xm[i] = (float)(0.5 * (yb[0][i] + yb[1][i])) + 1e-18f;
        if (d->tgt.eq_on)
            meter4(&d->mc[0], &d->ms[0], xm, n, m->pband);
        for (j = 0; d->tgt.geq_on && j < d->an; j += 4) {
            double e4[4] = { 0, 0, 0, 0 };
            int l;
            meter4(&d->mc[1 + j / 4], &d->ms[1 + j / 4], xm, n, e4);
            for (l = 0; l < 4 && j + l < d->an; l++)
                m->band[j + l] += e4[l];
        }
    }
    /* 5. vumètres de sortie, flux commun (24 bits utiles : chaque protocole les envoie tels quels, ou les
     *    réduit à 16 bits avec un tramage, voir audiobus.h) */
    for (i = 0; i < n; i++) {
        for (ch = 0; ch < 2; ch++) {
            double y = yb[ch][i], ay;
            meter_t *mo = &m->out[ch];
            if (!isfinite(y)) {                      /* filet : jamais de NaN dans le flux (lrint donnerait un
                                                      * claquement à pleine échelle), traitements remis à zéro ensuite */
                y = 0.0;
                d->blown = 1;
            }
            ay = fabs(y);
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

/* Nombres dénormalisés (traînes qui s'éteignent) remplacés par zéro : sur certains processeurs, ils ralentissent
 * beaucoup les calculs. Sans effet sur le son (bien en dessous du dernier bit des 24). */
static void fp_flush_denormals(void)
{
#if defined(__aarch64__)
    uint64_t r;
    __asm__ __volatile__("mrs %0, fpcr" : "=r"(r));
    r |= 1u << 24;                                   /* FZ */
    __asm__ __volatile__("msr fpcr, %0" : : "r"(r));
#elif defined(__arm__) && defined(__ARM_FP)
    uint32_t r;
    __asm__ __volatile__("vmrs %0, fpscr" : "=r"(r));
    r |= 1u << 24;                                   /* FZ */
    __asm__ __volatile__("vmsr fpscr, %0" : : "r"(r));
#elif defined(__SSE2__)
    __builtin_ia32_ldmxcsr(__builtin_ia32_stmxcsr() | 0x8040);   /* FTZ et DAZ */
#endif
}

/* ------------------------------------------------------------------ ALSA */

/* Tampon (bufsize) : marge contre les débordements si le Pi est momentanément occupé. Période
 * (persize) : quantité lue à chaque réveil, donc retard de capture ; les deux sont indépendants. */
static snd_pcm_t *open_capture(const char *dev, unsigned rate, unsigned bufsize, unsigned persize,
                               snd_pcm_format_t *fmt, snd_pcm_uframes_t *period, snd_pcm_uframes_t *buffer)
{
    /* S24_3LE : 24 bits sur 3 octets, seul format 24 bits de la plupart des cartes son USB */
    static const snd_pcm_format_t fmts[] = { SND_PCM_FORMAT_S32_LE, SND_PCM_FORMAT_S24_LE, SND_PCM_FORMAT_S24_3LE,
                                             SND_PCM_FORMAT_S16_LE };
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
        logmsg("%s : aucun format S32/S24/S24_3LE/S16 accepté", dev);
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
    else if (fmt == SND_PCM_FORMAT_S24_3LE) {
        const unsigned char *b = raw;
        for (i = 0; i < samples; i++, b += 3)
            dst[i] = (int32_t)((uint32_t)b[0] << 8 | (uint32_t)b[1] << 16 | (uint32_t)b[2] << 24);
    } else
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
 * des voies sans rapport, ne donnent pas d'avis. Une voie seule non plus : l'autre ne porte que la diaphonie, vers
 * −70 dB, et sur un sinus aigu sa phase peut tomber à un échantillon près (plage 66 du disque de test, 20 kHz à droite
 * seule : fausse correction de 30 s avant la 2.4.1). Il faut donc les deux voies à moins de 20 dB l'une de l'autre
 * (énergies des dérivées).
 *
 * La musique peut avoir elle-même un écart proche d'un échantillon : prise de son à deux micros, ou vieux
 * enregistrement numérique à un seul convertisseur pour les deux voies (un demi-échantillon à 44,1 kHz, soit 11,3 µs :
 * 1,09 échantillon ici). Jusqu'à la 2.11.1, un tel morceau faisait inverser les voies à tort (2026-12-29, carte
 * vérifiée en débranchant une fiche RCA). D'où trois gardes : les deux voies doivent se ressembler beaucoup
 * (LR_MIN_R), l'écart doit être entier à 5 % près (LR_MAX_D), et des fenêtres nettes mais à un écart non entier
 * comptent comme un doute. Sans certitude, pas de correction : un vrai décalage, rare, dure tant que la
 * capture reste ouverte, et un morceau plus net le révélera.
 *
 * Il faut LR_NEED fenêtres concordantes sur les LR_HIST dernières, aucune contraire et peu de douteuses, pour changer
 * d'état. L'alignement ne change pas tant que la capture reste ouverte : si la correction est retirée, c'est qu'elle
 * était fausse, et elle n'est plus remise avant la prochaine ouverture. Correction : gauche(n) = droite reçue(n-1),
 * droite(n) = gauche reçue(n), avec un fondu de 20 ms (pas de clic). Une réouverture de la capture repart sans
 * correction (cas le plus fréquent), la détection reprend. */
#define LR_WIN_S   0.5
#define LR_HIST    60          /* fenêtres gardées : 30 s */
#define LR_NEED    10          /* fenêtres concordantes pour changer d'état */
#define LR_MIN_R   0.8         /* corrélation minimale des dérivées */
#define LR_MIN_C   0.01        /* le pic dépasse ses voisins d'au moins autant */
#define LR_MAX_D   0.05        /* sommet interpolé à moins de 5 % d'un échantillon du décalage entier */
#define LR_DOUBT   4           /* au plus une fenêtre douteuse pour 4 concordantes */
#define LR_MAX_E   100.0       /* rapport des énergies des dérivées des deux voies : 20 dB au plus */

typedef struct {
    double s[4], el, er;       /* sommes de la fenêtre : décalages -1, 0, 1, 2 ; énergies des dérivées */
    double l1, r1, dl1, dr1, dr2;
    long   n, win;
    signed char hist[LR_HIST];
    int    pos, n_slip, n_ok, n_off;
    int    fix;                /* 1 = correction en service */
    int    lock;               /* correction retirée : plus remise avant la prochaine ouverture */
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
    z->pos = z->n_slip = z->n_ok = z->n_off = 0;
    z->fix = z->lock = 0;
    z->mix = 0;
}

static void lr_init(lrfix_t *z, unsigned rate)
{
    memset(z, 0, sizeof *z);
    z->win = (long)(rate * LR_WIN_S);
    z->step = 1.0 / (0.020 * rate);
    lr_reset(z);
}

/* Avis d'une fenêtre : 1 = trame décalée, -1 = trame juste, 2 = douteuse (écart net mais non entier), 0 = pas d'avis. */
static int lr_verdict(const double s[4], double el, double er)
{
    double e = sqrt(el * er), r[4], g;
    int k, kmax = 0, res = 0;
    if (!(e > 0) || el > LR_MAX_E * er || er > LR_MAX_E * el)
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
        if (c >= LR_MIN_C)
            res = fabs(d) > LR_MAX_D ? 2 : k == 2 ? 1 : -1;
    }
    return res;
}

/* Fin de fenêtre : avis gardé, changement d'état si les avis concordent. Renvoie 1 si l'état change. */
static int lr_window(lrfix_t *z)
{
    int v = lr_verdict(z->s, z->el, z->er), old = z->hist[z->pos];
    z->n_slip -= old == 1;
    z->n_ok -= old == -1;
    z->n_off -= old == 2;
    z->hist[z->pos] = (signed char)v;
    z->n_slip += v == 1;
    z->n_ok += v == -1;
    z->n_off += v == 2;
    z->pos = (z->pos + 1) % LR_HIST;
    memset(z->s, 0, sizeof z->s);
    z->el = z->er = 0;
    z->n = 0;
    if (z->n_off * LR_DOUBT > z->n_slip + z->n_ok)
        return 0;
    if (z->n_ok == 0 && z->n_slip >= LR_NEED && !z->fix && !z->lock) {
        z->fix = 1;
    } else if (z->n_slip == 0 && z->n_ok >= LR_NEED && z->fix) {
        z->fix = 0;
        z->lock = 1;
    } else
        return 0;
    memset(z->hist, 0, sizeof z->hist);              /* nouveaux avis pour le changement suivant */
    z->n_slip = z->n_ok = z->n_off = 0;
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
    unsigned long blown;                             /* remises à zéro après une valeur non finie */
    int synth;                                       /* synthé : il sonne */
    const tb3_t *tb3;                                /* basse acid : elle sonne, pas en cours */
    const tr8_t *tr8;                                /* boîte à rythmes : de même */
    const smp_t *smp;                                /* sampler : voix, pas en cours, banque */
} stats_t;

static void write_levels(const char *path, meters_t *m, const dsp_t *d, const stats_t *s, unsigned rate,
                         snd_pcm_uframes_t period, snd_pcm_uframes_t buffer, snd_pcm_format_t fmt)
{
    char buf[7500], eqs[4800], bands[256], pbands[96], mix[96];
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
    if (el > 0 && el < (int)sizeof eqs)
        el += snprintf(eqs + el, sizeof eqs - el, ",\"fx_on\":%d,\"fx_bypass\":%d,\"echo_level\":%.3f,\"echo_time\":%.3f,"
                       "\"echo_fb\":%.3f,\"echo_tone\":%.3f,\"echo_ping\":%d,\"rev_level\":%.3f,\"rev_size\":%.3f,"
                       "\"rev_time\":%.3f,\"rev_damp\":%.3f,\"rev_pre\":%.3f", e->fx_on, e->fx_bypass, e->echo_level,
                       e->echo_time, e->echo_fb, e->echo_tone, e->echo_ping, e->rev_level, e->rev_size, e->rev_time,
                       e->rev_damp, e->rev_pre);
    if (el > 0 && el < (int)sizeof eqs)
        el += snprintf(eqs + el, sizeof eqs - el, ",\"dly_on\":%d,\"dly_bypass\":%d,\"dly_mode\":%d,\"dly_time\":%.3f,"
                       "\"dly_fb\":%.3f,\"dly_mix\":%.3f,\"dly_tone\":%.3f,\"dly_low\":%.3f,\"dly_drive\":%.3f,"
                       "\"dly_mod\":%.3f", e->dly_on, e->dly_bypass, e->dly_mode, e->dly_time, e->dly_fb, e->dly_mix,
                       e->dly_tone, e->dly_low, e->dly_drive, e->dly_mod);
    if (el > 0 && el < (int)sizeof eqs)
        el += snprintf(eqs + el, sizeof eqs - el, ",\"flt_kill\":%d,\"flt2_bypass\":%d,\"flt2_type\":%d,\"flt2_slope\":%d,"
                       "\"flt2_freq\":%.1f,\"flt2_res\":%.1f,\"flt2_gain\":%.2f,\"flt2_kill\":%d", e->flt_kill,
                       e->flt2_bypass, e->flt2_type, e->flt2_slope, e->flt2_freq, e->flt2_res, e->flt2_gain, e->flt2_kill);
    if (el > 0 && el < (int)sizeof eqs)
        el += snprintf(eqs + el, sizeof eqs - el, ",\"sir_on\":%d,\"sir_wave\":%d,\"sir_pitch\":%.2f,\"sir_lfo\":%d,"
                       "\"sir_rate\":%.3f,\"sir_depth\":%.2f,\"sir_sweep\":%.2f,\"sir_attack\":%.1f,"
                       "\"sir_release\":%.1f,\"sir_tone\":%.1f,\"sir_level\":%.2f,\"sir_gate\":%d,\"sir_act\":%d",
                       e->sir_on, e->sir_wave, e->sir_pitch, e->sir_lfo, e->sir_rate, e->sir_depth, e->sir_sweep,
                       e->sir_attack, e->sir_release, e->sir_tone, e->sir_level, d->sir.gate && e->sir_on, d->sir.act);
    if (el > 0 && el < (int)sizeof eqs)
        el += snprintf(eqs + el, sizeof eqs - el, ",\"chp_wave\":%d,\"chp_pitch\":%.2f,\"chp_slide\":%.2f,\"chp_seq\":%d,"
                       "\"chp_rate\":%.3f,\"chp_len\":%.1f,\"chp_hold\":%.1f,\"chp_level\":%.2f,\"chp_sel\":%d,\"chp_gate\":%d", e->chp_wave,
                       e->chp_pitch, e->chp_slide, e->chp_seq, e->chp_rate, e->chp_len, e->chp_hold, e->chp_level, e->chp_sel,
                       d->sir.chp.act && d->sir.chp.loop);
    if (el > 0 && el < (int)sizeof eqs)
        el += snprintf(eqs + el, sizeof eqs - el, ",\"lim_on\":%d,\"mix_on\":%d,\"mix_bypass\":%d,\"mix_flt_pos\":%d", e->lim_on,
                       e->mix_on, e->mix_bypass, e->mix_flt);
    for (i = 0; i < MX_CH && el > 0 && el < (int)sizeof eqs; i++) {
        static const char *const cn[MX_CH] = { "in", "sir" };
        const double *q = e->mix_send[i];
        el += snprintf(eqs + el, sizeof eqs - el, ",\"mix_%s_level\":%.2f,\"mix_%s_mute\":%d,\"mix_%s_pre\":%d,\"mix_%s_flt\":%.2f,"
                       "\"mix_%s_dly\":%.2f,\"mix_%s_echo\":%.2f,\"mix_%s_rev\":%.2f", cn[i], e->mix_level[i], cn[i], e->mix_mute[i],
                       cn[i], e->mix_pre[i], cn[i], q[MX_FLT], cn[i], q[MX_DLY], cn[i], q[MX_ECHO], cn[i], q[MX_REV]);
    }
    for (i = 0; i < MX_FX && el > 0 && el < (int)sizeof eqs; i++) {
        static const char *const fn[MX_FX] = { "flt", "dly", "echo", "rev" };
        int j;
        el += snprintf(eqs + el, sizeof eqs - el, ",\"mix_%s_ret\":%.2f,\"mix_%s_mute\":%d", fn[i], e->mix_ret[i], fn[i], e->mix_rmute[i]);
        for (j = i + 1; j < MX_FX && el > 0 && el < (int)sizeof eqs; j++)
            el += snprintf(eqs + el, sizeof eqs - el, ",\"mix_%s_%s\":%d", fn[i], fn[j], e->mix_feed[i][j]);
    }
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

    /* mixage : crête de l'entrée, de la sirène et des retours (filtre, délai, écho, réverbération), dBFS ; null hors service */
    el = snprintf(mix, sizeof mix, d->mx.act ? "[" : "null");
    for (i = 0; d->mx.act && i < MX_SRC && el > 0 && el < (int)sizeof mix; i++)
        el += snprintf(mix + el, sizeof mix - el, "%s%.1f", i ? "," : "", s->stall ? -120.0 : fmin(to_db(m->mix[i]), 99.9));
    if (el <= 0 || el + 2 > (int)sizeof mix)
        return;
    if (d->mx.act)
        strcpy(mix + el, "]");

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
        "\"period\":%lu,\"buffer\":%lu,\"fmt\":\"%s\",\"xrun\":%lu,\"blown\":%lu,\"stall\":%d,\"mix\":%.3f,"
        "\"mclk\":%d,\"adc\":%d,\"lr_fix\":%d,\"lr_switches\":%lu,\"eq_src\":\"%s\",\"eq\":%s,\"gmix\":%.3f,\"fmix\":%.3f,\"fmix2\":%.3f,\"sir\":%d,\"synth\":%d,\"bass33\":" TB3_JSON ",\"beat88\":" TR8_JSON ",\"sampler\":" SMP_JSON ",\"proto\":{\"synth\":%u,\"bass33\":%u,\"beat88\":%u,\"sampler\":%u},\"fx\":[%d,%d],\"dly\":%d,\"lim\":%.1f,\"mixer\":%s,\"bitperfect\":%d,\"bands\":%s,\"pbands\":%s,"
        "\"in\":[[%.1f,%.1f,%d],[%.1f,%.1f,%d]],\"out\":[[%.1f,%.1f,%d],[%.1f,%.1f,%d]]}\n",
        ts.tv_sec + ts.tv_nsec / 1e9, (int)getpid(), rate, BUS_VALID_BITS, s->bus, (unsigned long)s->frames,
        (unsigned long)period, (unsigned long)buffer, snd_pcm_format_name(fmt),
        s->xruns, s->blown, s->stall, d->mix, s->mclk, s->adc, s->lr_fix, s->lr_switches, s->eq_src, eqs, d->gmix, d->fu[0].mix, d->fu[1].mix, d->sir.act, s->synth, TB3_JSON_ARGS(s->tb3), TR8_JSON_ARGS(s->tr8), SMP_JSON_ARGS(s->smp), SYN_MAGIC, TB3_MAGIC, TR8_MAGIC, SMP_MAGIC, d->fx.eact, d->fx.ract, d->dly.act, -20.0 * log10(fmax(1.0 - m->lim, 1e-6)), mix, !s->stall && m->frames && !m->processed, bands, pbands,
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

/* Déclenchement de la sirène : fichier « 1 <échéance en ns, CLOCK_MONOTONIC ; 0 = maintenu> » ou « 0 », écrit par la
 * page web (jamais enregistré : au démarrage, la sirène se tait). Relu seulement quand il change ; l'échéance est
 * vérifiée à chaque appel. */
typedef struct { struct stat st; int seen, flag; long long deadline; } sirwatch_t;

/* Contenu du fichier et état de ce même fichier (fstat du descripteur) : remplacé entre-temps par la page web, il
 * serait sinon pris pour déjà lu. Longueur lue, -1 si le fichier manque. */
static int sir_read(const char *path, char *buf, size_t size, struct stat *st)
{
    int len = -1, fd = open(path, O_RDONLY | O_CLOEXEC);
    if (fd < 0)
        return -1;
    if (fstat(fd, st) == 0)
        len = (int)read(fd, buf, size - 1);
    close(fd);
    return len;
}

static int sir_poll(sirwatch_t *w, const char *path)
{
    struct stat st;
    struct timespec now;
    if (stat(path, &st) != 0) {
        w->seen = 0;
        w->flag = 0;
    } else if (!w->seen || st.st_ino != w->st.st_ino || st.st_size != w->st.st_size
               || st.st_mtim.tv_sec != w->st.st_mtim.tv_sec || st.st_mtim.tv_nsec != w->st.st_mtim.tv_nsec) {
        char buf[64];
        int len = sir_read(path, buf, sizeof buf, &st);
        long long flag = 0, dl = 0;
        w->seen = 1;
        w->st = st;
        w->flag = 0;
        w->deadline = 0;
        if (len > 0) {
            buf[len] = 0;
            if (sscanf(buf, "%lld %lld", &flag, &dl) >= 1 && flag == 1) {
                w->flag = 1;
                w->deadline = dl > 0 ? dl : 0;
            }
        }
    }
    if (!w->flag)
        return 0;
    if (w->deadline) {
        clock_gettime(CLOCK_MONOTONIC, &now);
        if ((long long)now.tv_sec * 1000000000LL + now.tv_nsec >= w->deadline)
            return 0;                                /* client disparu : la sirène se relâche */
    }
    return 1;
}

/* Son 8 bits demandé ? Fichier « <instant de la demande> », « <instant> <échéance> » (son maintenu jusque-là) ou « 0 »
 * (arrêt), écrit par la page web ; ns, CLOCK_MONOTONIC. Un son se joue tout de suite : une demande de plus d'une seconde
 * (moteur ou plugin qui vient de démarrer) est ignorée, sauf maintenue et pas encore échue, comme pour la sirène.
 * Renvoie CHP_ONCE, CHP_HELD ou CHP_STOP une seule fois par demande (CHP_STOP aussi à l'échéance), sinon 0. */
#define CHP_FRESH_NS 1000000000LL
enum { CHP_STOP = -1, CHP_ONCE = 1, CHP_HELD = 2 };
static int chp_expired(sirwatch_t *w, long long now)
{
    if (!w->flag || now < w->deadline)
        return 0;
    w->flag = 0;
    return CHP_STOP;
}

static int chp_poll(sirwatch_t *w, const char *path)
{
    struct stat st;
    struct timespec now;
    char buf[64];
    long long t = 0, dl = 0, ns, age;
    int len, held = w->flag;
    clock_gettime(CLOCK_MONOTONIC, &now);
    ns = (long long)now.tv_sec * 1000000000LL + now.tv_nsec;
    if (stat(path, &st) != 0) {
        w->seen = w->flag = 0;
        return held ? CHP_STOP : 0;
    }
    if (w->seen && st.st_ino == w->st.st_ino && st.st_size == w->st.st_size && st.st_mtim.tv_sec == w->st.st_mtim.tv_sec
        && st.st_mtim.tv_nsec == w->st.st_mtim.tv_nsec)
        return chp_expired(w, ns);
    len = sir_read(path, buf, sizeof buf, &st);
    w->seen = 1;
    w->st = st;
    w->flag = 0;
    buf[len > 0 ? len : 0] = 0;
    if (sscanf(buf, "%lld %lld", &t, &dl) < 1 || t < 0)
        return held ? CHP_STOP : 0;                  /* illisible : un son maintenu ne doit pas rester sans fin */
    if (t == 0)
        return CHP_STOP;
    age = ns - t;
    if (age > -CHP_FRESH_NS && dl > ns) {
        w->flag = 1;
        w->deadline = dl;
        return CHP_HELD;
    }
    if (age > -CHP_FRESH_NS && age < CHP_FRESH_NS && dl <= 0)
        return CHP_ONCE;
    return held ? CHP_STOP : 0;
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

/* SCKI laissée en marche par un moteur tué (kill -9, plantage) : GPIO4 en GPCLK0 (ALT0), horloge en marche avec
 * le réglage d'AudioPiTx (source PLLD, MASH 1). Sans cela, la détection suivante voit arriver des échantillons
 * « sans SCKI » et prend la PCM1802 pour une carte à quartz, puis n'arrête plus cette horloge orpheline. Une autre
 * fonction de GPIO4 (1-Wire, entrée…) n'a pas cette signature : elle n'est pas touchée. Renvoie 1 si arrêtée. */
static int mclk_reclaim(void)
{
    uint32_t ctl;
    if (!cm_regs || mclk_running || ((gpio_regs[0] >> 12) & 7u) != 4u)
        return 0;
    ctl = cm_regs[CM_GP0CTL];
    if (!(ctl & CM_ENAB) || (ctl & 0xfu) != CM_SRC_PLLD || (ctl & (3u << 9)) != CM_MASH1)
        return 0;
    mclk_running = 1;                                /* reprise en main, puis arrêt comme à la fin normale */
    mclk_off();
    return 1;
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
    printf("audiopitx-engine " VERSION " : moteur audio d'AudioPiTx (capture, gain, égaliseurs, filtre, écho, réverbération -> flux commun)\n\n"
           "  -d DEV      périphérique ALSA de capture (hw:CARD=I2SADC,DEV=0)\n"
           "  -r HZ       fréquence (48000)\n"
           "  -x TRAMES   tampon ALSA en trames (1024) : marge contre les débordements\n"
           "  -P TRAMES   période ALSA en trames, lue à chaque réveil (0 = auto : 256, au plus tampon / 2) ;\n"
           "              plus petite = moins de retard à la capture\n"
           "  -B FICHIER  flux audio commun, lu par les protocoles et les plugins (" BUS_PATH ")\n"
           "  -e FICHIER  réglage d'égaliseur en direct (" RUN_DIR "/eq)\n"
           "  -E FICHIER  réglage d'égaliseur enregistré (/etc/default/audiopitx-eq)\n"
           "  -L FICHIER  niveaux et compteurs, JSON (/dev/shm/audiopitx-level)\n"
           "  -F FICHIER  témoin des indicateurs de bandes, rafraîchi par la page web (" BANDS_FLAG ")\n"
           "  -k auto|0|1 carte ADC : auto (défaut) = détectée ; 0 = à quartz (elle fournit ses horloges) ;\n"
           "              1 = sans quartz (PCM1802 en maître 256 fs) : horloge système SCKI = 256 x fréquence\n"
           "              fournie par le Pi sur GPIO4 (GPCLK0, broche 7) ; Pi 2, 3 et 4\n\n"
           "Le moteur n'envoie rien sur le réseau : VBAN est le service audiopitx-vban, qui lit le flux commun\n"
           "comme Sendspin, DLNA, Snapcast, l'écoute et les plugins.\n");
}

/* « Raspberry Pi 2 Model B Rev 1.1 » ; ni le Pi Zero 2, ni le Pi 3, bien plus rapides */
static int is_pi2(const char *path)
{
    unsigned char m[64] = { 0 };
    return read_small(path, m, sizeof m - 1) > 0 && !strncmp((const char *)m, "Raspberry Pi 2 ", 15);
}

int main(int argc, char **argv)
{
    const char *dev = "hw:CARD=I2SADC,DEV=0", *bus_path = BUS_PATH;
    const char *eq_live = RUN_DIR "/eq", *eq_saved = "/etc/default/audiopitx-eq", *lvl = "/dev/shm/audiopitx-level";
    const char *bands_flag = BANDS_FLAG, *sir_path = RUN_DIR "/siren", *chp_path = RUN_DIR "/chip";
    sirwatch_t sirw = { 0 }, chpw = { 0 };
    syn_t syn;
    tb3_t tb3;
    tr8_t tr8;
    static smp_t smp;                                /* 30 Ko : hors de la pile */
    static smp_reader_t smr;                         /* sampler : son fil de lecture, seul à ouvrir ses fichiers de sons */
    double *ins[INS_N];                              /* instruments : leur période */
    int ins_on[INS_N];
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
    stats_t stats = { 0, 0, "default", 0, 0, 0, 0, BUS_PATH, 0, 0, 0, NULL, NULL, NULL };
    lrfix_t lrz;
    eqwatch_t watch;
    bus_t bus;
    eq_t eq;
    long since_eq = 0, since_bands = 0, level_every, eq_every, bands_every;

    setvbuf(stderr, NULL, _IOLBF, 0);
    fp_flush_denormals();
    /* i, p, s, n, f, M, G, V, l, b : options de l'ancien émetteur (VBAN), acceptées et sans effet */
    while ((c = getopt(argc, argv, "d:r:x:P:B:e:E:L:F:k:i:p:s:n:f:M:G:V:l:b:h")) != -1) {
        switch (c) {
        case 'd': dev = optarg; break;
        case 'r': rate = (unsigned)atoi(optarg); break;
        case 'x': bufsize = (unsigned)atoi(optarg); break;
        case 'P': persize = (unsigned)atoi(optarg); break;   /* vide ou 0 : automatique */
        case 'B': bus_path = optarg; break;
        case 'e': eq_live = optarg; break;
        case 'E': eq_saved = optarg; break;
        case 'L': lvl = optarg; break;
        case 'F': bands_flag = optarg; break;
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

    lim_simple = is_pi2("/proc/device-tree/model");
    memset(&sa, 0, sizeof sa);
    sa.sa_handler = on_signal;                       /* sans SA_RESTART : interrompt l'attente ALSA */
    sigaction(SIGTERM, &sa, NULL);
    sigaction(SIGINT, &sa, NULL);
    signal(SIGPIPE, SIG_IGN);
    wd_init();

    /* Mémoire verrouillée : un gros fichier écrit sur la carte SD (enregistrement, décodage) chasse du cache le code
     * du moteur, qui attend ensuite la carte SD occupée plus longtemps que le tampon de capture (débordement vu sur
     * un Pi 2). MCL_ONFAULT : chaque page n'est verrouillée qu'une fois touchée, les lignes de délai et d'écho
     * restent sans place tant qu'elles ne servent pas. Seulement pour root (le service) : ailleurs, la limite de
     * mémoire verrouillée (8 Mo) ferait échouer les allocations suivantes. */
    if (geteuid() == 0 && mlockall(MCL_CURRENT | MCL_FUTURE | MCL_ONFAULT) < 0)
        logmsg("Mémoire du moteur non verrouillée (%s) : une écriture lourde sur la carte SD peut faire déborder la capture",
               strerror(errno));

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
        } else if (mclk_reclaim()) {
            logmsg("Horloge SCKI laissée en marche par un arrêt brutal du moteur : arrêtée avant la détection");
            usleep(50000);                           /* la carte cesse d'envoyer avant que la capture démarre */
        }
        if (mclk == 1) {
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
    if (!dsp.fx.ok)
        logmsg("Mémoire insuffisante : écho et réverbération indisponibles");
    memset(&meters, 0, sizeof meters);
    level_every = rate / 20;                         /* niveaux : 20 fois par seconde */
    eq_every = rate / 200;                           /* réglages : regardés toutes les 5 ms (un stat() sur tmpfs),
                                                      * relus seulement quand le fichier change */
    bands_every = rate / 2;                          /* indicateurs de bandes demandés ? toutes les 0,5 s */

    lr_init(&lrz, rate);
    lrz.sim = getenv("AUDIOPITX_TEST_SLIP") && !strcmp(getenv("AUDIOPITX_TEST_SLIP"), "1");
    if (lrz.sim)
        logmsg("Essai : trame I2S décalée simulée (AUDIOPITX_TEST_SLIP=1)");
    raw = malloc(period * 2 * 4);
    cap = malloc(period * 2 * sizeof(int32_t));
    ins[0] = malloc(period * INS_N * sizeof(double));
    for (c = 1; c < INS_N; c++)
        ins[c] = ins[0] ? ins[0] + c * period : NULL;
    syn_init(&syn, rate);
    tb3_init(&tb3, rate);
    stats.tb3 = &tb3;
    tr8_init(&tr8, rate);
    stats.tr8 = &tr8;
    smp_init(&smp, rate);
    stats.smp = &smp;
    if (!raw || !cap || !ins[0]) {
        snd_pcm_close(pcm);
        mclk_off();
        bus_close(&bus);
        return 1;
    }
    if ((c = smp_start(&smr, &smp, SMP_DIR)) != 0)   /* sans priorité temps réel ; en échec : sampler muet, le moteur continue */
        logmsg("Sampler indisponible : son fil de lecture n'a pas pu être créé (%s)", strerror(c));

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
            wd_ping(bus_now_ns(CLOCK_MONOTONIC));    /* pas de carte : relancer le moteur n'y changerait rien */
            memset(&meters, 0, sizeof meters);
            write_levels(lvl, &meters, &dsp, &stats, rate, period, buffer, fmt);
            if (eq_poll(&watch, eq_live, eq_saved, rate, &eq, &stats.eq_src))
                dsp.tgt = eq;
            dsp.bands_on = bands_wanted(bands_flag);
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
        if (stats.stall) {                           /* horloge revenue sans réouverture de la capture (carte déjà
                                                      * connue, -k 0, -k 1) : alignement à revoir, trou dans le temps */
            lr_reset(&lrz);
            bus_discontinuity(&bus);
        }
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

        /* instruments (plugins) : note relue à chaque période, son ajouté à la voie de la sirène */
        syn_poll(&syn, SYN_FILE, t_cap);
        tb3_poll(&tb3, TB3_FILE, t_cap);
        tr8_poll(&tr8, TR8_FILE, t_cap);
        smp_follow(&smr, t_cap);
        stats.synth = ins_on[INS_SYNTH] = syn_render(&syn, ins[INS_SYNTH], (int)got);
        ins_on[INS_BASS33] = tb3_render(&tb3, ins[INS_BASS33], (int)got);
        ins_on[INS_BEAT88] = tr8_render(&tr8, ins[INS_BEAT88], (int)got);
        ins_on[INS_SAMPLER] = smp_render(&smp, ins[INS_SAMPLER], (int)got);
        dsp.sir.ext = ins_sum(ins, ins_on, (int)got);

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
        wd_ping(t_cap);                              /* seulement si le son avance : capture qui tourne à vide = figée */
        stats.frames = bus.h->wpos;
        if (dsp.blown) {                             /* état d'un filtre ou d'un effet devenu non fini : sans remise
                                                      * à zéro, le son resterait cassé jusqu'au redémarrage du moteur */
            eq_t t = dsp.tgt;
            int bo = dsp.bands_on, gate = dsp.sir.gate, held = dsp.sir.chp.act && dsp.sir.chp.loop;
            stats.blown++;
            if (stats.blown <= 3 || !(stats.blown & (stats.blown - 1)))   /* journal mesuré si cela se répète */
                logmsg("Calcul instable (valeur non finie en sortie, %lu fois) : traitements remis à zéro", stats.blown);
            dsp_free(&dsp);
            dsp_init(&dsp, rate, &t);
            dsp.bands_on = bo;
            dsp.sir.gate = gate;
            if (held) {                              /* son 8 bits maintenu : reprend, comme la sirène */
                chp_start(&dsp.sir, &dsp.tgt, rate);
                dsp.sir.chp.loop = 1;
            }
        }
        if (dsp.tgt.sir_on || dsp.sir.gate)          /* sirène : déclenchement relu à chaque période */
            dsp.sir.gate = dsp.tgt.sir_on && sir_poll(&sirw, sir_path);
        if (meters.frames >= level_every)
            write_levels(lvl, &meters, &dsp, &stats, rate, period, buffer, fmt);
        since_eq += got;
        if (since_eq >= eq_every) {
            since_eq = 0;
            if (eq_poll(&watch, eq_live, eq_saved, rate, &eq, &stats.eq_src))
                dsp.tgt = eq;
        }
        if (dsp.tgt.sir_on) {
            const int ask = chp_poll(&chpw, chp_path);
            if (ask == CHP_STOP)
                chp_stop(&dsp.sir.chp);
            else if (ask) {                          /* son 8 bits : ses réglages viennent d'être écrits, juste avant */
                if (eq_poll(&watch, eq_live, eq_saved, rate, &eq, &stats.eq_src))
                    dsp.tgt = eq;
                chp_start(&dsp.sir, &dsp.tgt, rate);
                dsp.sir.chp.loop = ask == CHP_HELD;
            }
        }
        since_bands += got;
        if (since_bands >= bands_every) {
            int on = bands_wanted(bands_flag);
            since_bands = 0;
            if (on && !dsp.bands_on)
                memset(dsp.ms, 0, sizeof dsp.ms);
            dsp.bands_on = on;
        }
    }

    logmsg("Arrêt du moteur audio (%lu trames dans le flux commun)", (unsigned long)bus.h->wpos);
    if (pcm)
        snd_pcm_close(pcm);
    smp_end(&smr);
    mclk_off();                                      /* GPIO4 libéré */
    bus_close(&bus);
    unlink(lvl);
    dsp_free(&dsp);
    return 0;
}
