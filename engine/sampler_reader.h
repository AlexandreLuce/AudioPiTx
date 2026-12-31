/*
 * sampler_reader.h : le fil de lecture du plugin « Sampler » dans le moteur audio. Le même fichier dans AudioPiTx et AudioPiRx.
 *
 * Le sampler (plugins/sampler/sampler.h) joue des sons trop longs à lire et à vérifier dans la boucle audio : smp_load le fait dans ce
 * second fil, sans priorité temps réel, qui dort tant que la boucle ne le réveille pas. Il est créé une fois, avant la boucle ; elle ne
 * l'attend jamais. S'il ne peut pas être créé, le sampler reste muet et le moteur ne change en rien.
 *
 *     smp_init(&s, fs);  smp_start(&r, &s, SMP_DIR);         avant la boucle
 *     smp_follow(&r, now);  smp_render(&s, tampon, n);       à chaque période
 *     smp_end(&r);                                           après la boucle
 *
 * Compiler avec -pthread. Essai : engine/test_sampler_reader.c.
 */
#ifndef SAMPLER_READER_H
#define SAMPLER_READER_H

#include <errno.h>
#include <limits.h>
#include <pthread.h>
#include <sched.h>
#include <semaphore.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/resource.h>

#include "../plugins/sampler/sampler.h"

typedef struct {
    smp_t      *s;
    const char *dir;
    char        voice[256];
    sem_t       sem;
    pthread_t   th;
    int         on, end;            /* le fil existe ; il doit finir */
} smp_reader_t;

static inline void *smp_run(void *p)
{
    smp_reader_t *const r = (smp_reader_t *)p;
    setpriority(PRIO_PROCESS, 0, 10);                /* ce fil seulement (Linux) : après les autres programmes */
    while (!__atomic_load_n(&r->end, __ATOMIC_ACQUIRE))
        if (sem_wait(&r->sem) == 0 && !__atomic_load_n(&r->end, __ATOMIC_ACQUIRE))
            smp_load(r->s, r->dir);
    return NULL;
}

/* Une fois, avant la boucle audio. dir : SMP_DIR ; il doit rester valable. Le fil n'hérite pas de la priorité temps réel du moteur, et
 * ne reçoit aucun signal : ils restent à la boucle. 0, ou l'erreur : le sampler reste alors muet, et rien d'autre ne change. */
static inline int smp_start(smp_reader_t *r, smp_t *s, const char *dir)
{
    const struct sched_param sp = { .sched_priority = 0 };
    const size_t min = (size_t)PTHREAD_STACK_MIN, stack = min > 131072 ? min : 131072;
    pthread_attr_t a;
    sigset_t all, old;
    int e;
    memset(r, 0, sizeof *r);
    r->s = s;
    r->dir = dir;
    if (snprintf(r->voice, sizeof r->voice, "%svoice", dir) >= (int)sizeof r->voice)
        return ENAMETOOLONG;
    if (sem_init(&r->sem, 0, 0) != 0)
        return errno;
    if ((e = pthread_attr_init(&a)) == 0) {
        if ((e = pthread_attr_setstacksize(&a, stack)) == 0 && (e = pthread_attr_setinheritsched(&a, PTHREAD_EXPLICIT_SCHED)) == 0
            && (e = pthread_attr_setschedpolicy(&a, SCHED_OTHER)) == 0 && (e = pthread_attr_setschedparam(&a, &sp)) == 0) {
            sigfillset(&all);
            pthread_sigmask(SIG_SETMASK, &all, &old);
            e = pthread_create(&r->th, &a, smp_run, r);
            pthread_sigmask(SIG_SETMASK, &old, NULL);
        }
        pthread_attr_destroy(&a);
    }
    if (e)
        sem_destroy(&r->sem);
    r->on = !e;
    return e;
}

/* À chaque période, avant smp_render ; now : CLOCK_MONOTONIC en ns. Réveiller le fil n'attend jamais. */
static inline void smp_follow(smp_reader_t *r, int64_t now)
{
    if (!r->on)
        return;
    smp_poll(r->s, r->voice, now);
    if (smp_asked(r->s))
        sem_post(&r->sem);
}

/* Après la boucle audio : le fil finit sa lecture, puis tout est rendu. */
static inline void smp_end(smp_reader_t *r)
{
    int i;
    if (!r->on)
        return;
    __atomic_store_n(&r->end, 1, __ATOMIC_RELEASE);
    sem_post(&r->sem);
    pthread_join(r->th, NULL);
    sem_destroy(&r->sem);
    r->on = 0;
    smp_close(r->s);
    for (i = 0; i < 3; i++)
        smp_drop(&r->s->bank[i]);
}

#endif
