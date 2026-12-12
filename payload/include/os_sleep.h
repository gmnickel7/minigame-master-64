/*
 * Block the calling thread for a while with the running engine's own
 * libultra timer, so that every other thread (the audio threads among them)
 * keeps running.  A busy-wait on the game thread would starve the threads
 * of lower priority: Stadium 1's audio threads run at priority 15 and 17,
 * below its game thread (20), and a music stop requested before a busy-wait
 * is only carried out after it (docs/findings/audio.md).
 *
 * Both engines' libultra (osCreateMesgQueue, osSetTimer, osRecvMesg) are
 * linked from tables/s1_v10_symbols.ld or tables/s2_usa_symbols.ld.
 * Original code for this project.
 */
#ifndef OS_SLEEP_H
#define OS_SLEEP_H

#include "control_block.h"

typedef unsigned long long os_u64;

typedef struct OsSleepQueue {        /* libultra OSMesgQueue */
    void *mtqueue;
    void *fullqueue;
    s32 validCount;
    s32 first;
    s32 msgCount;
    void **msg;
} OsSleepQueue;

typedef struct OsSleepTimer {        /* libultra OSTimer */
    struct OsSleepTimer *next;
    struct OsSleepTimer *prev;
    os_u64 interval;
    os_u64 value;
    OsSleepQueue *mq;
    void *msg;
} __attribute__((aligned(8))) OsSleepTimer;

extern void osCreateMesgQueue(OsSleepQueue *mq, void **msg, s32 count);
extern s32 osSetTimer(OsSleepTimer *t, os_u64 countdown, os_u64 interval, OsSleepQueue *mq, void *msg);
extern s32 osRecvMesg(OsSleepQueue *mq, void **msg, s32 flag);

#define OS_COUNT_PER_FIELD 781250u   /* CPU counter (46.875 MHz) per NTSC field */

/* Sleep about `fields` video fields (1/60 s each). */
static inline void os_sleep_fields(u32 fields) {
    OsSleepQueue mq;
    OsSleepTimer timer;
    void *slot[1];
    void *got;

    osCreateMesgQueue(&mq, slot, 1);
    osSetTimer(&timer, (os_u64)fields * OS_COUNT_PER_FIELD, 0, &mq, 0);
    osRecvMesg(&mq, &got, 1);            /* OS_MESG_BLOCK */
}

#endif
