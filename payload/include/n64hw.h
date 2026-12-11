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
#define SP_SEMAPHORE   0xA404001C
#define SP_PC          0xA4080000
#define SP_STATUS_HALT 0x0001
#define SP_STATUS_INTR_BREAK 0x0040
#define SP_STATUS_SIG_SHIFT  7          /* signals 0..7 are status bits 7..14 */
/* write bits */
#define SP_SET_HALT       0x00000002
#define SP_CLR_BROKE      0x00000004
#define SP_CLR_INTR       0x00000008
#define SP_CLR_SSTEP      0x00000020
#define SP_CLR_INTR_BREAK 0x00000080
#define SP_SET_INTR_BREAK 0x00000100
#define SP_CLR_SIG0       0x00000200   /* signal n: clear = this << 2n, set = that << 1 */
/* set halt, clear broke/intr/sstep/intr-on-break and all signals */
#define SP_RESET_VALUE 0x00AAAAAE

/* RDP */
#define DPC_STATUS       0xA410000C
#define DPC_STATUS_XBUS  0x0001
#define DPC_BUSY_MASK    0x00000170  /* TMEM busy | pipe busy | command busy | DMA busy */
#define DPC_CLR_XBUS     0x0001
#define DPC_SET_XBUS     0x0002
#define DPC_CLR_FREEZE   0x0004
#define DPC_CLR_FLUSH    0x0010

/* MIPS interface */
#define MI_MODE        0xA4300000
#define MI_INTR        0xA4300008
#define MI_INTR_MASK   0xA430000C
#define MI_CLR_DP_INTR 0x0800
#define MI_MASK_CLR_ALL 0x0555       /* clear SP, SI, AI, VI, PI, DP masks */
#define MI_INTR_SP     0x01
#define MI_INTR_SI     0x02
#define MI_INTR_AI     0x04
#define MI_INTR_VI     0x08
#define MI_INTR_PI     0x10
#define MI_INTR_DP     0x20

/* Video: 14 registers */
#define VI_BASE        0xA4400000
#define VI_STATUS      0xA4400000
#define VI_ORIGIN      0xA4400004
#define VI_WIDTH       0xA4400008
#define VI_V_INTR      0xA440000C
#define VI_CURRENT     0xA4400010
#define VI_BURST       0xA4400014
#define VI_V_SYNC      0xA4400018
#define VI_H_SYNC      0xA440001C
#define VI_LEAP        0xA4400020
#define VI_H_VIDEO     0xA4400024
#define VI_V_VIDEO     0xA4400028
#define VI_V_BURST     0xA440002C
#define VI_X_SCALE     0xA4400030
#define VI_Y_SCALE     0xA4400034
#define VI_REG_COUNT   14

/* Audio */
#define AI_DRAM_ADDR   0xA4500000
#define AI_LEN         0xA4500004
#define AI_CONTROL     0xA4500008
#define AI_STATUS      0xA450000C
#define AI_DACRATE     0xA4500010
#define AI_BITRATE     0xA4500014
#define AI_STATUS_BUSY 0x40000000

/* Cartridge */
#define PI_DRAM_ADDR   0xA4600000
#define PI_CART_ADDR   0xA4600004
#define PI_RD_LEN      0xA4600008
#define PI_WR_LEN      0xA460000C
#define PI_STATUS      0xA4600010
#define PI_DOM1_LAT    0xA4600014   /* eight domain timing registers follow */
#define PI_DOM_COUNT   8
#define PI_STATUS_BUSY 0x0003        /* DMA busy | IO busy */
#define PI_CLR_INTR    0x0002
#define PI_RESET       0x0001
#define CART_BASE      0x10000000

/* Serial */
#define SI_DRAM_ADDR      0xA4800000
#define SI_PIF_ADDR_RD64B 0xA4800004
#define SI_PIF_ADDR_WR64B 0xA4800010
#define SI_STATUS         0xA4800018
#define SI_STATUS_BUSY    0x0003
#define PIF_RAM           0xBFC007C0
#define PIF_RAM_PHYS      0x1FC007C0

/* Boot parameters that IPL3 leaves in low memory for libultra. */
#define OS_BOOT_PARAMS 0x80000300   /* eight words */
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

/* CPU counter ticks (half the CPU clock) per NTSC video field. */
#define COUNT_PER_FIELD 781250

#endif
