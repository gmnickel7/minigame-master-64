# Builds the original MIPS code that the builder inserts into the output ROM.
# Nothing here is derived from either game.
#
#   make                 build build/switcher.bin (+ .sym)
#   make engine NAME=s1_guest BASE=0x80300000 SYMS=../tables/s1_v10_symbols.ld
#                        build an engine-side payload from src/$(NAME)/*.c|S
#                        (OVERLAY_BASE=... for its *_ovl.c code, see ld/engine.ld)
#   make clean
#
# Needs a big-endian MIPS GCC.  Debian/Ubuntu: apt install gcc-mips-linux-gnu

CROSS   ?= mips-linux-gnu-
CC      := $(CROSS)gcc
LD      := $(CROSS)ld
OBJCOPY := $(CROSS)objcopy
NM      := $(CROSS)nm

BUILD   := build

CFLAGS  := -EB -march=vr4300 -mtune=vr4300 -mabi=32 -mfp32 -mno-abicalls -fno-pic \
           -G0 -mno-shared -mno-gpopt -ffreestanding -fno-builtin -nostdinc \
           -fno-stack-protector -fno-asynchronous-unwind-tables -fno-common \
           -ffunction-sections -fdata-sections -mno-check-zero-division \
           -Os -Wall -Wextra -Werror -Iinclude
# Loops must stay loops: there is no memcpy/memset to call.
CFLAGS  += -fno-tree-loop-distribute-patterns
# EXTRA_CFLAGS: optional -D flags from the command line (test builds).
CFLAGS  += $(EXTRA_CFLAGS)
ASFLAGS := $(CFLAGS) -D_ASM
LDFLAGS := -EB -m elf32btsmip --gc-sections --no-warn-rwx-segments --build-id=none

# Make the output independent of where and when it is built.
export SOURCE_DATE_EPOCH := 0
CFLAGS += -ffile-prefix-map=$(CURDIR)=.

SWITCHER_OBJS := $(BUILD)/switcher_entry.o $(BUILD)/switcher.o $(BUILD)/switcher_debug.o

.PHONY: all clean engine
all: $(BUILD)/switcher.bin $(BUILD)/switcher.sym

$(BUILD):
	mkdir -p $@

$(BUILD)/%.o: src/%.c $(wildcard include/*.h) | $(BUILD)
	$(CC) $(CFLAGS) -c $< -o $@

$(BUILD)/%.o: src/%.S $(wildcard include/*.h) | $(BUILD)
	$(CC) $(ASFLAGS) -c $< -o $@

$(BUILD)/switcher.elf: $(SWITCHER_OBJS) ld/switcher.ld
	$(LD) $(LDFLAGS) -T ld/switcher.ld -Map $(BUILD)/switcher.map -o $@ $(SWITCHER_OBJS)

%.bin: %.elf
	$(OBJCOPY) -O binary -j .text $< $@

# Symbol file in the same "name = 0x...;" form the builder and ld both read.
%.sym: %.elf
	$(NM) -n $< | awk '$$2 ~ /^[TDBRA]$$/ { printf "%s = 0x%s;\n", $$3, toupper($$1) }' > $@

# Generic engine-side payload.
ifneq ($(NAME),)
ENGINE_SRCS := $(wildcard src/$(NAME)/*.c) $(wildcard src/$(NAME)/*.S)
ENGINE_OBJS := $(patsubst src/%,$(BUILD)/%.o,$(basename $(ENGINE_SRCS)))

$(BUILD)/$(NAME)/%.o: src/$(NAME)/%.c | $(BUILD)
	mkdir -p $(dir $@)
	$(CC) $(CFLAGS) -c $< -o $@

$(BUILD)/$(NAME)/%.o: src/$(NAME)/%.S | $(BUILD)
	mkdir -p $(dir $@)
	$(CC) $(ASFLAGS) -c $< -o $@

# OVERLAY_BASE: where the code of src/$(NAME)/*_ovl.c runs (ld/engine.ld).
OVERLAY_BASE ?= 0x80000000

$(BUILD)/$(NAME).elf: $(ENGINE_OBJS) ld/engine.ld $(SYMS)
	$(LD) $(filter-out --gc-sections,$(LDFLAGS)) --defsym PAYLOAD_BASE=$(BASE) \
	    --defsym OVERLAY_BASE=$(OVERLAY_BASE) -T ld/engine.ld \
	    -Map $(BUILD)/$(NAME).map -o $@ $(ENGINE_OBJS) $(SYMS)

%.ovl: %.elf
	$(OBJCOPY) -O binary -j .overlay $< $@

engine: $(BUILD)/$(NAME).bin $(BUILD)/$(NAME).sym $(BUILD)/$(NAME).ovl
endif

clean:
	rm -rf $(BUILD)
