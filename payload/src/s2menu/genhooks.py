"""Generator for tables/s2_menu_hooks.json (the committed table is the artifact the builder uses).

The replacement instructions below are original code, assembled with mips-linux-gnu-as at
their absolute address. The words they replace are read from the user's Stadium 2 ROM and
recorded as the `expect` list of each hook, so the builder refuses any other ROM.

    python3 payload/src/s2menu/genhooks.py /path/to/stadium2.z64 [out.json]

Design and evidence: docs/findings/ui.md.
"""
import json, os, re, struct, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_OUT = os.path.normpath(os.path.join(HERE, "..", "..", "..", "tables", "s2_menu_hooks.json"))


def asm(src, vaddr):
    """Assemble `src` at absolute address `vaddr`, return its instruction words."""
    with tempfile.TemporaryDirectory() as d:
        s=os.path.join(d,'a.s'); o=os.path.join(d,'a.o'); e=os.path.join(d,'a.elf'); b=os.path.join(d,'a.bin')
        pad=(vaddr&0xF)//4; base=vaddr&~0xF      # the linker aligns .text to 16 bytes
        open(s,'w').write('.set noreorder\n.set noat\n.text\n.globl _start\n_start:\n'+' nop\n'*pad+src+'\n')
        subprocess.check_call(['mips-linux-gnu-as','-EB','-march=vr4300','-mabi=32','-o',o,s])
        subprocess.check_call(['mips-linux-gnu-ld','-EB','-Ttext','0x%X'%base,'-e','_start','-o',e,o],stderr=subprocess.DEVNULL)
        subprocess.check_call(['mips-linux-gnu-objcopy','-O','binary','-j','.text',e,b])
        data=open(b,'rb').read()
    n=len([l for l in src.split('\n') if l.strip() and not l.strip().endswith(':')])
    return list(struct.unpack('>%dI'%(len(data)//4),data))[pad:pad+n]


if len(sys.argv) < 2:
    sys.exit(__doc__)
rom=open(sys.argv[1],'rb').read()
FV=0x87E00000; FR=0x303970
def words(v,n): return list(struct.unpack_from('>%dI'%n,rom,v-FV+FR))
hooks=[]
def hook(name,vaddr,src_or_words,what,confirmed,n=None,expect=None):
    if isinstance(src_or_words,str): new=asm(src_or_words,vaddr)
    else: new=list(src_or_words)
    old=words(vaddr,len(new))
    if expect is not None: assert old==expect,(name,[hex(x) for x in old])
    rep=['keep' if a==b else ('nop' if b==0 else '0x%08X'%b) for a,b in zip(old,new)]
    hooks.append(dict(name=name,what=what,confirmed=confirmed,vaddr='0x%08X'%vaddr,segment='menu',
                      expect=['0x%08X'%w for w in old],replace=rep))
E='emulator: two-button pages shown and navigated on a patched scratch ROM (docs/findings/ui.md)'
hook('menu_show_first_index',0x87E01BD0,'lb $s4,644($s8)',
     'top menu: start the button loop at the page number (widget+644: 0 top page, 1 Minigame Master page) instead of 0',E,expect=[0x0000A025])
hook('menu_show_set_index',0x87E01C9C,'sw $s4,4($s7)\n andi $t3,$s4,1\n nop\n nop\n nop',
     'top menu: give the button object the loop index as its id (the three words after it were dead code for non-negative indices)',E)
hook('menu_show_step_a',0x87E01D3C,'addiu $s4,$s4,2','top menu: button loop steps by two (buttons 0,2 or 1,3)',E,expect=[0x26940001])
hook('menu_show_step_b',0x87E01D60,'addiu $s4,$s4,2\n slti $at,$s4,4\n bnezl $at,.-0x190',
     'top menu: button loop steps by two and ends at index >= 4',E,expect=[0x26940001,0x24010004,0x5681FF9B])
hook('menu_input_no_row',0x87E02268,'andi $t1,$v1,0','top menu: the page number (widget+644) no longer changes with D-pad down',E,expect=[0x30690400])
hook('menu_input_no_row2',0x87E02274,'andi $t4,$v1,0','top menu: the page number no longer changes with D-pad up',E,expect=[0x306C0800])
hook('menu_input_next',0x87E0228C,'andi $t8,$v1,0x500','top menu: D-pad right or down moves to the other button',E,expect=[0x30780100])
hook('menu_input_prev',0x87E02298,'andi $t0,$v1,0xa00','top menu: D-pad left or up moves to the other button',E,expect=[0x30680200])
hook('menu_input_back',0x87E02358,'lb $t2,644($s0)\n jal 0x87e13688\n li $t1,4\n beqz $v0,.+0xa4\n srlv $t1,$t1,$t2',
     'top menu: B returns code 4 (leave) on the top page and 2 (change page) on the Minigame Master page: 4 >> page',E)
hook('menu_exit_code',0x87E00330,'addiu $t6,$t6,-1',
     'menu exit helper takes its return code from the caller (t6 - 1) instead of the constant 255; its only caller is the patched dispatch below',
     'static: single jal to 0x87E00320 in the fragment; '+E,expect=[0x240E00FF])
hook('menu_dispatch',0x87E00D0C,'''
 nop
 lb $t6,644($a0)
 li $t7,3
 lw $t8,640($a0)
 subu $t7,$t7,$t6
 nop
 jal 0x87e00148
 sb $t7,8576($t8)
 nop
 b .+0x18
 lw $ra,20($sp)
 sll $t6,$v1,6
''','top menu choices 2 and 3 (were the quiz modes): 2 = change page (mode byte = 3 - page, redraw the top menu); 3 and 4 share one exit that returns choice*64-1 (191 = WHO\'S THE BEST? hand-off, 255 = leave)',E)
hook('menu_dispatch_table',0x87E1B4C0,[0x87E00D10,0x87E00D38,0x87E00D38],
     'jump table entries for choices 2, 3 and 4 point at the rewritten handlers',E,expect=[0x87E00D0C,0x87E00D24,0x87E00D3C])
f=lambda x: struct.unpack('>I',struct.pack('>f',x))[0]
start=[(-284,171,0),(284,-171,0),(284,-171,0),(-284,171,0)]
final=[(-0.5,68,-50),(-0.5,12,-50),(-0.5,12,-50),(-0.5,68,-50)]
hook('menu_button_start_positions',0x87E1973C,[f(v) for p in start for v in p],
     'fly-in start positions of buttons 0..3: upper buttons (0 and 3) from the top left, lower buttons (1 and 2) from the bottom right',E)
hook('menu_button_positions',0x87E1976C,[f(v) for p in final for v in p],
     'resting positions of buttons 0..3: one centred column, buttons 0 and 3 above, 1 and 2 below',E)
hook('menu_help_table',0x87E197B4,[0,2,0,0,3,0],
     'help box for buttons 2 and 3: speaker 0 (the same as the mini-game buttons) with messages 2 and 3, expression 0; was speaker 1 (quiz host), expression 3',E,expect=[1,2,3,1,3,3])

# ---- Select screen, second page (Stadium 1 games).  Code blob: payload/src/s2menu/*.c|S, linked at
# SEL_BASE and copied there from ROM by the loader below every time the select screen is set up.
SEL_BASE=0x807FF000; SEL_SIZE=0x1000          # Expansion Pak RAM 0x807FF000..0x80800000 (unclaimed)
SEL_ROM=0x3FEE000                               # Stadium 2 trailing padding, before the switcher span
SEL_INIT, SEL_ICON, SEL_INPUT, SEL_COMMIT, SEL_RESET, SEL_PLATE = (SEL_BASE+o for o in (0,8,0x10,0x18,0x20,0x28))
SEL_NB=SEL_BASE+0x40; SEL_PV=SEL_BASE+0x70
def hi(a): return ((a+0x8000)>>16)&0xFFFF
def lo(a): return a-(hi(a)<<16)
S='select page: '
P='emulator: patched scratch ROM, real presses: L/R page flip, Stadium 1 icons and names, indicator, D-pad movement, A commits ids 12..20 (seen at 0x800729B0), re-entry on page 2; page 1 matches the unmodified menu (docs/findings/ui.md)'
PS='static: hook table relocation check and call graph (docs/findings/ui.md); not exercised in the emulator runs'
hook('quiz_entry_off',0x87E00100,'b .+0x48\n nop',
     S+'the quiz start (only reachable from the removed quiz buttons and the quiz flow states 5/6) now shows the top menu instead; this makes every quiz-only function dead (one of them holds the loader below)',PS,
     expect=[0x3C0387E2,0x2463BA20])
SEL_LOADER=0x87E18CD8   # dead quiz code (see ui.md), 60 words without relocation entries
hook('sel_loader',SEL_LOADER,f"""
 addiu $sp,$sp,-24
 sw $ra,20($sp)
 sw $a0,24($sp)
 lui $a0,0x{SEL_BASE>>16:x}
 ori $a0,$a0,0x{SEL_BASE&0xFFFF:x}
 lui $a1,0x{SEL_ROM>>16:x}
 ori $a1,$a1,0x{SEL_ROM&0xFFFF:x}
 lui $a2,0x{(SEL_ROM+SEL_SIZE)>>16:x}
 ori $a2,$a2,0x{(SEL_ROM+SEL_SIZE)&0xFFFF:x}
 jal 0x80003f74
 move $a3,$zero
 lui $a0,0x{SEL_BASE>>16:x}
 ori $a0,$a0,0x{SEL_BASE&0xFFFF:x}
 jal 0x8007c1e0
 li $a1,0x{SEL_SIZE:x}
 jal 0x{SEL_INIT:x}
 lw $a0,24($sp)
 lw $ra,20($sp)
 jr $ra
 addiu $sp,$sp,24
""",S+'loader in dead quiz code: read the select-page blob (ROM 0x%X, 0x%X bytes) to 0x%08X with the engine ROM reader 0x80003F74, invalidate the I-cache, call sel_init(widget)'%(SEL_ROM,SEL_SIZE,SEL_BASE),P)
hook('sel_init_call',0x87E06DDC,'jal 0x%x'%SEL_LOADER,
     S+'select widget set-up calls the loader where it called an empty function (0x87E06D84), a0 = widget',P,expect=[0x0DF81B61])
hook('sel_icon_index',0x87E068A4,f'jal 0x{SEL_ICON:x}',
     S+'icon loop asks sel_icon(slot) for the bank 370 sprite instead of the slot table accessor 0x87E067F0',P,expect=[0x0DF819FC])
hook('sel_nb_com',0x87E074E8,f'lui $t7,0x{hi(SEL_NB):x}\n addiu $t7,$t7,{lo(SEL_NB)}',
     S+'computer pick reads the neighbour table from the blob (page dependent)',PS)
hook('sel_nb_hand',0x87E076F0,f'lui $t8,0x{hi(SEL_NB):x}\n addiu $t8,$t8,{lo(SEL_NB)}',
     S+'hand pick reads the neighbour table from the blob (page dependent)',P)
hook('sel_input',0x87E0774C,f'jal 0x{SEL_INPUT:x}\n move $a0,$v1',
     S+'hand pick: buttons go through sel_input (L, R or Z flips the page); the stub sets v1 = a1 = buttons, t6 = widget+396 as the two replaced words did',P,
     expect=[0x8E0E018C,0x00602825])
hook('sel_commit_a',0x87E079AC,f'jal 0x{SEL_COMMIT:x}\n move $a0,$s0\n b .+0x28\n nop',
     S+'choice made (state 2): sel_commit stores the game id (12..20 on the second page) to ctx+0x2183',P,
     expect=[0x8E180170,0x8E0F0008,0x10000009,0xA30F2183])
hook('sel_commit_b',0x87E079D0,f'jal 0x{SEL_COMMIT:x}\n move $a0,$s0\n nop',
     S+'choice made (state 3): same as sel_commit_a',P,expect=[0x8E090170,0x8E080008,0xA1282183])
hook('sel_reset_start',0x87E07AD8,f'jal 0x{SEL_RESET:x}',
     S+'select reset takes the starting slot from sel_reset (maps a context game id 12..20 to its slot on the second page and never lets an id >= 12 index the 12-slot tables)',P,
     expect=[0x81CF2183])
hook('sel_plate_draw',0x87E06794,f'jal 0x{SEL_PLATE:x}',
     S+'name plate loop: each plate is drawn through sel_plate_stub (same sprite draw 0x8004D19C, then after the last plate the page indicator: bank 30 R or L button icon in the plate margin, only while a page flip is possible)',P,
     expect=[0x0C013467])
hook('sel_preview_a',0x87E05DD8,f'lui $s1,0x{hi(SEL_PV):x}',S+'preview records come from the blob (first of two lookups, HI16)',P,expect=[0x3C1187E2])
hook('sel_preview_a_lo',0x87E05DF4,f'lw $s1,{lo(SEL_PV)}($s1)',S+'preview records come from the blob (first lookup, LO16)',P,expect=[0x8E319F64])
hook('sel_preview_b',0x87E05F84,f'lui $s1,0x{hi(SEL_PV):x}',S+'preview records come from the blob (second lookup, HI16)',P,expect=[0x3C1187E2])
hook('sel_preview_b_lo',0x87E05F98,f'lw $s1,{lo(SEL_PV)}($s1)',S+'preview records come from the blob (second lookup, LO16)',P,expect=[0x8E319F64])
doc=dict(rom='s2',
  comment='Stadium 2 mini-game menu fragment (module 0x87E, ROM 0x303970). Two-button top menu and Minigame Master page; select screen second page with the Stadium 1 games (code blob payload/src/s2menu, ROM 0x%X, RAM 0x%08X).'%(SEL_ROM,SEL_BASE)+' See docs/findings/ui.md. Words that sit on a relocation entry are either an in-fragment jal or have bits 25..22 clear, which the loader leaves alone.',
  handoff={'whos_the_best_next':191,'what':"WHO'S THE BEST? makes the menu fragment return 191 (0xBF) as the launcher's `next`, with ctx+0x2180 (mode byte) = 3. The launcher dispatch reaches 0x800729B0 with t7 = 191 and s3 = &next. The host stub there must act on it (start Stadium 1 as host) or store -1 to *s3 to show the menu again; the unpatched launcher loops forever on any unknown `next`."},
  select_page=dict(code_rom='0x%X'%SEL_ROM,code_size='0x%X'%SEL_SIZE,code_ram='0x%08X'%SEL_BASE,
    what='The select-page code blob (payload/src/s2menu, make engine NAME=s2menu BASE=0x807FF000) padded with zeros to code_size must be stored at code_rom; the hook sel_loader copies it to code_ram. builder.art_assets.select_page_code() builds the padded blob; the builder stores it at code_rom.'),
  segments={'menu':{'vaddr':'0x87E00000','rom':'0x303970','size':'0x1F300'}},hooks=hooks)
out=sys.argv[2] if len(sys.argv)>2 else DEFAULT_OUT
s=json.dumps(doc,indent=2)
# compact the word lists
s=re.sub(r'\[\s+((?:"[^"]*",?\s*)+)\]',lambda m:'['+' '.join(m.group(1).split())+']',s)
open(out,'w').write(s+'\n'); print(len(hooks),'hooks')
