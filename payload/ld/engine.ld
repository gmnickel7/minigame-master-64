/* Engine-side payloads: code that runs inside one game's address space and
 * calls that game's functions.
 *
 * PAYLOAD_BASE is passed with --defsym.  Engine function and variable
 * addresses come from a symbol file in tables/ (lines "name = 0x80001234;"),
 * named on the link command line as an implicit linker script.
 *
 * Code in files named *_ovl.c goes to a separate section, .overlay, linked at
 * OVERLAY_BASE (--defsym) and written to NAME.ovl: code that the payload
 * loads itself when it needs it (the Stadium 1 payload's select-screen code
 * comes with its art blob).  Payloads without such files have no .overlay.
 */
OUTPUT_ARCH(mips)
SECTIONS
{
    .overlay OVERLAY_BASE : {
        overlay_start = .;
        KEEP(*_ovl.o(.text.overlay_head))
        *_ovl.o(.text .text.* .rodata .rodata.* .data .data.*)
        . = ALIGN(16);
        overlay_end = .;
    }
    . = PAYLOAD_BASE;
    payload_start = .;
    .text PAYLOAD_BASE : {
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
