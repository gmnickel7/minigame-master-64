/* Switcher: fixed address in Expansion Pak memory. */
OUTPUT_ARCH(mips)
ENTRY(switcher_table)
SECTIONS
{
    . = 0x807F0000;
    .text : {
        KEEP(*(.text.entry))
        *(.text .text.*)
        *(.rodata .rodata.*)
        *(.data .data.*)
        . = ALIGN(16);
    }
    switcher_load_end = .;
    .bss (NOLOAD) : {
        *(.bss .bss.* .sbss .sbss.* COMMON .scommon)
        . = ALIGN(16);
    }
    switcher_end = .;
    ASSERT(switcher_end <= 0x807FC000, "switcher grew into its stack")
    /DISCARD/ : { *(.reginfo) *(.MIPS.abiflags) *(.pdr) *(.comment) *(.gnu.attributes) *(.note*) *(.eh_frame) *(.mdebug*) *(.rel.dyn) }
}
