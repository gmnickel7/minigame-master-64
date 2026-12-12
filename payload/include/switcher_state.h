/*
 * Private state of the switcher, at SWITCHER_STATE_ADDR in Expansion Pak
 * memory, and the builder-filled configuration inside the switcher blob.
 * Engine payloads must not depend on this file; the control block is the
 * public interface.  (The debug trigger fields are the one exception: the
 * emulator tests poke them.)  Original code for this project.
 *
 * Offsets are spelled out because assembly uses them too; keep
 * builder/control_block.py in step.
 */
#ifndef SWITCHER_STATE_H
#define SWITCHER_STATE_H

#include "control_block.h"

/* ---- SwitcherState (0x807FE100) ---- */
#define ST_INSTALLED    0x000   /* ST_INSTALLED_MAGIC once switcher_init ran  */
#define ST_DEBUG_CMD    0x004   /* debug trigger, see DEBUG_CMD_*; 0 = none   */
#define ST_DEBUG_PORTS  0x008   /* debug trigger: four CB_PORT_* bytes        */
#define ST_DEBUG_DIFF   0x00C   /* debug trigger: CB_DIFF_*                   */
#define ST_PARKED       0x010   /* ENGINE_* that is parked, 0 = none          */
#define ST_PARK_BYTES   0x014   /* size of the parked image                   */
#define ST_QUIET_FLAGS  0x018   /* how the last park found its quiet point    */
#define ST_QUIET_LOOPS  0x01C
#define ST_DEBUG_RESULT 0x020   /* debug trigger: what switcher_guest_call returned */
#define ST_CALLS        0x024   /* completed guest calls                      */
#define ST_COUNT_CALL   0x028   /* CPU Count when the last guest call began   */
#define ST_COUNT_BOOT   0x02C   /* CPU Count when the guest was started       */
#define ST_SR           0x030   /* host Status at the call                    */
#define ST_GPR          0x034   /* s0-s7, gp, sp, fp, ra                      */
#define ST_FCSR         0x064
#define ST_CP0          0x068   /* 16 words, see ST_CP0_* */
#define ST_VI           0x0A8   /* 14 words                                   */
#define ST_MI_MASK      0x0E0
#define ST_SP_STATUS    0x0E4
#define ST_SP_PC        0x0E8
#define ST_DPC_STATUS   0x0EC
#define ST_PI_DOM       0x0F0   /* 8 words                                    */
#define ST_PIF          0x110   /* 64 bytes                                   */
#define ST_FPR          0x150   /* 32 doublewords                             */
#define ST_TLB          0x250   /* 32 x {PageMask, EntryHi, EntryLo0, EntryLo1} */
#define ST_BOOT_PARAMS  0x450   /* 8 words: 0x80000300.. as the console set them */
#define ST_COUNT_RETURN 0x470   /* CPU Count when the guest returned          */
#define ST_COUNT_RESUME 0x474   /* CPU Count just before the host resumed     */
#define ST_HASH_PARK    0x478   /* debug builds: sum of the parked image      */
#define ST_HASH_RESUME  0x47C   /* debug builds: sum after it was copied back */
#define ST_SIZE         0x480

/* Order of the saved CP0 registers in ST_CP0. */
#define ST_CP0_INDEX    0
#define ST_CP0_ENTRYLO0 1
#define ST_CP0_ENTRYLO1 2
#define ST_CP0_CONTEXT  3
#define ST_CP0_PAGEMASK 4
#define ST_CP0_WIRED    5
#define ST_CP0_COUNT    6
#define ST_CP0_ENTRYHI  7
#define ST_CP0_COMPARE  8
#define ST_CP0_CAUSE    9
#define ST_CP0_EPC      10
#define ST_CP0_WATCHLO  11
#define ST_CP0_WATCHHI  12
#define ST_CP0_ERROREPC 13
#define ST_CP0_LLADDR   14  /* unused: LLAddr is not saved or restored (Project64 3.0.1 has no MTC0 LLAddr) */
#define ST_CP0_CONFIG   15

#define ST_INSTALLED_MAGIC 0x53574B21   /* "SWK!" */

#define QUIET_DP_IGNORED  0x1   /* RDP busy bits never cleared; ignored them   */
#define QUIET_FORCED      0x2   /* never found a quiet point; parked anyway    */
#define QUIET_AI_TIMEOUT  0x4   /* audio DAC still busy after the wait         */

/* Debug trigger commands (ST_DEBUG_CMD), honoured only by debug builds. */
#define DEBUG_CMD_CASE_MASK   0x0FF /* 1..16: run this Stadium 1 launcher case
                                       (Stadium 2 host), or Stadium 2 game
                                       id + 1 (Stadium 1 host), as a guest    */
#define DEBUG_CMD_COLD_BOOT   0x100 /* | ENGINE_*: cold-boot that engine with
                                       role CB_ROLE_HOST_BOOT                 */
#define DEBUG_CMD_MODE_ENTRY  0x200 /* | ENGINE_*: cold-boot that engine with
                                       role CB_ROLE_MODE_ENTRY                */
#define DEBUG_CMD_FAKE_RETURN 0x400 /* Stadium 2 running as a guest without
                                       its payload: report "port 1 won" and
                                       return to the parked host              */
#define DEBUG_CMD_FORCE_PICK  0x800 /* | combined game id + 1 (0..11 Stadium 2
                                       game id, 12..20 Stadium 1 select slot
                                       0..8): Stadium 1's Who's the best? lands
                                       its next roulette or COM pick on it (a
                                       human picker still picks by hand); the
                                       payload clears the command when used */

/* ---- SwitcherConfig (SWITCHER_CONFIG, inside the blob) ---- */
#define CFG_ENGINE_SIZE   0x20
#define CFG_BOOT_ROM      0x00  /* output-ROM offset of the 1 MB boot image    */
#define CFG_ENTRY         0x04  /* address the switcher jumps to               */
#define CFG_TEXT_START    0x08  /* first address of read-only code             */
#define CFG_TEXT_END      0x0C  /* end of read-only code; [start,end) is not
                                   parked, it is reloaded from ROM on resume  */
#define CFG_MEM_TOP       0x10  /* end of the engine's RAM (0x80400000)        */
#define CFG_AI_DACRATE    0x14  /* value the engine keeps in AI_DACRATE        */
#define CFG_AI_BITRATE    0x18  /* value the engine keeps in AI_BITRATE        */
#define CFG_CONT_LASTCMD  0x1C  /* address of libultra's __osContLastCmd, or 0 */

#ifndef _ASM

typedef struct SwitcherState {
    /* 0x000 */ u32 installed;
    /* 0x004 */ u32 debug_cmd;
    /* 0x008 */ u8  debug_ports[4];
    /* 0x00C */ u32 debug_diff;
    /* 0x010 */ u32 parked;
    /* 0x014 */ u32 park_bytes;
    /* 0x018 */ u32 quiet_flags;
    /* 0x01C */ u32 quiet_loops;
    /* 0x020 */ s32 debug_result;
    /* 0x024 */ u32 calls;
    /* 0x028 */ u32 count_call;
    /* 0x02C */ u32 count_boot;
    /* 0x030 */ u32 sr;
    /* 0x034 */ u32 gpr[12];
    /* 0x064 */ u32 fcsr;
    /* 0x068 */ u32 cp0[16];
    /* 0x0A8 */ u32 vi[14];
    /* 0x0E0 */ u32 mi_mask;
    /* 0x0E4 */ u32 sp_status;
    /* 0x0E8 */ u32 sp_pc;
    /* 0x0EC */ u32 dpc_status;
    /* 0x0F0 */ u32 pi_dom[8];
    /* 0x110 */ u8  pif[64];
    /* 0x150 */ u32 fpr[32][2];
    /* 0x250 */ u32 tlb[32][4];
    /* 0x450 */ u32 boot_params[8];
    /* 0x470 */ u32 count_return;
    /* 0x474 */ u32 count_resume;
    /* 0x478 */ u32 hash_park;
    /* 0x47C */ u32 hash_resume;
} SwitcherState;

typedef struct EngineConfig {
    /* 0x00 */ u32 boot_rom;
    /* 0x04 */ u32 entry;
    /* 0x08 */ u32 text_start;
    /* 0x0C */ u32 text_end;
    /* 0x10 */ u32 mem_top;
    /* 0x14 */ u32 ai_dacrate;
    /* 0x18 */ u32 ai_bitrate;
    /* 0x1C */ u32 cont_lastcmd;
} EngineConfig;

#define gSwitcherState ((volatile SwitcherState *)SWITCHER_STATE_ADDR)

#define ST_CHECK(field, off) \
    _Static_assert(__builtin_offsetof(SwitcherState, field) == (off), "state layout")
ST_CHECK(debug_cmd, ST_DEBUG_CMD);
ST_CHECK(parked, ST_PARKED);
ST_CHECK(debug_result, ST_DEBUG_RESULT);
ST_CHECK(calls, ST_CALLS);
ST_CHECK(sr, ST_SR);
ST_CHECK(gpr, ST_GPR);
ST_CHECK(fcsr, ST_FCSR);
ST_CHECK(cp0, ST_CP0);
ST_CHECK(vi, ST_VI);
ST_CHECK(mi_mask, ST_MI_MASK);
ST_CHECK(pi_dom, ST_PI_DOM);
ST_CHECK(pif, ST_PIF);
ST_CHECK(fpr, ST_FPR);
ST_CHECK(tlb, ST_TLB);
ST_CHECK(boot_params, ST_BOOT_PARAMS);
ST_CHECK(hash_resume, ST_HASH_RESUME);
_Static_assert(sizeof(SwitcherState) == ST_SIZE, "state layout");
_Static_assert(sizeof(EngineConfig) == CFG_ENGINE_SIZE, "config layout");
_Static_assert(sizeof(ControlBlock) == 0x80, "control block layout");

#endif /* !_ASM */
#endif
