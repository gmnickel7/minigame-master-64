/* Hardware register addresses (KSEG1) and bits used by the switcher.
 * Written from the public N64 hardware documentation; no SDK headers. */
#ifndef N64HW_H
#define N64HW_H

#ifndef _ASM
#define IO_READ(addr)        (*(volatile unsigned int *)(addr))
#define IO_WRITE(addr, v)    (*(volatile unsigned int *)(addr) = (v))
#endif

#define KSEG0 0x80000000
#define KSEG1 0xA0000000

/* RSP */
#define SP_STATUS      0xA4040010
#define SP_DMA_FULL    0xA4040014
#define SP_DMA_BUSY    0xA4040018
#define SP_STATUS_HALT 0x0001
/* write: set halt, clear broke/intr/sstep/intr-on-break and all signals */
#define SP_RESET_VALUE 0x00AAAAAE

/* RDP */
#define DPC_STATUS       0xA410000C
#define DPC_BUSY_MASK    0x00000170  /* TMEM busy | pipe busy | command busy | DMA busy */
#define DPC_CLR_XBUS     0x0001
#define DPC_CLR_FREEZE   0x0004
#define DPC_CLR_FLUSH    0x0010

/* MIPS interface */
#define MI_MODE        0xA4300000
#define MI_INTR        0xA4300008
#define MI_INTR_MASK   0xA430000C
#define MI_CLR_DP_INTR 0x0800
#define MI_MASK_CLR_ALL 0x0555       /* clear SP, SI, AI, VI, PI, DP masks */

/* Video */
#define VI_STATUS      0xA4400000
#define VI_ORIGIN      0xA4400004
#define VI_V_INTR      0xA440000C
#define VI_CURRENT     0xA4400010
#define VI_H_VIDEO     0xA4400024

/* Audio */
#define AI_DRAM_ADDR   0xA4500000
#define AI_LEN         0xA4500004
#define AI_CONTROL     0xA4500008
#define AI_STATUS      0xA450000C

/* Cartridge */
#define PI_DRAM_ADDR   0xA4600000
#define PI_CART_ADDR   0xA4600004
#define PI_RD_LEN      0xA4600008
#define PI_WR_LEN      0xA460000C
#define PI_STATUS      0xA4600010
#define PI_STATUS_BUSY 0x0003        /* DMA busy | IO busy */
#define PI_CLR_INTR    0x0002
#define PI_RESET       0x0001
#define CART_BASE      0x10000000

/* Serial */
#define SI_STATUS      0xA4800018
#define SI_STATUS_BUSY 0x0003

/* Boot parameters that IPL3 leaves in low memory for libultra. */
#define OS_TV_TYPE     0x80000300
#define OS_ROM_TYPE    0x80000304
#define OS_ROM_BASE    0x80000308
#define OS_RESET_TYPE  0x8000030C
#define OS_CIC_ID      0x80000310
#define OS_VERSION     0x80000314
#define OS_MEM_SIZE    0x80000318

#define ENGINE_ENTRY        0x80000400
#define ENGINE_BOOT_SIZE    0x00100000
#define ENGINE_BOOT_ROM     0x00001000

#define ICACHE_SIZE   0x4000
#define ICACHE_LINE   0x20
#define DCACHE_SIZE   0x2000
#define DCACHE_LINE   0x10

#endif
