/* Engine-side payloads: code that runs inside one game's address space and
 * calls that game's functions.
 *
 * PAYLOAD_BASE is passed with --defsym.  Engine function and variable
 * addresses come from a symbol file in tables/ (lines "name = 0x80001234;"),
 * named on the link command line as an implicit linker script.
 */
OUTPUT_ARCH(mips)
SECTIONS
{
    . = PAYLOAD_BASE;
    payload_start = .;
    .text : {
        KEEP(*(.text.entry))
        *(.text .text.*)
        *(.rodata .rodata.*)
        *(.data .data.*)
        . = ALIGN(16);
    }
    payload_load_end = .;
    .bss (NOLOAD) : {
        *(.bss .bss.* .sbss .sbss.* COMMON .scommon)
        . = ALIGN(16);
    }
    payload_end = .;
    /DISCARD/ : { *(.reginfo) *(.MIPS.abiflags) *(.pdr) *(.comment) *(.gnu.attributes) *(.note*) *(.eh_frame) *(.mdebug*) *(.rel.dyn) }
}
