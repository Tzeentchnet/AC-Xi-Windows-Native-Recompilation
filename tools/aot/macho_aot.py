# ACXi port tools, 2026-10-29. SPDX-License-Identifier: MPL-2.0
"""Mach-O ARM code inventory for the ACXi ahead-of-time compiler."""
import sys, struct, zipfile, plistlib, collections, json, re
from pathlib import Path
import capstone as cs
from capstone import arm_const as arm

# Functions that never return, by the C or C++ standard, the C++ ABI or the
# runtime contract. An unconditional call to one ends the path: the bytes after
# it are usually a literal pool, not code.
NORETURN={'_abort','_exit','__exit','___assert_rtn','___stack_chk_fail','_longjmp','__longjmp','_siglongjmp','_pthread_exit',
          '___cxa_throw','___cxa_rethrow','___cxa_bad_cast','___cxa_bad_typeid','___cxa_pure_virtual','___cxa_call_unexpected',
          '__Unwind_Resume','__Unwind_SjLj_Resume','_objc_exception_throw','_objc_exception_rethrow',
          '__ZSt9terminatev','__ZSt10unexpectedv','__ZN10__cxxabiv111__terminateEPFvvE','__ZN10__cxxabiv112__unexpectedEPFvvE'}
NORETURN_RE=re.compile(r'__ZSt\d+__throw_[A-Za-z_]+(PKc|v|i)$')   # std::__throw_* helpers

def noreturn(name):return name in NORETURN or bool(NORETURN_RE.match(name))

class Image:
    def __init__(self, path, slide=0):
        self.path=Path(path); self.slide=slide; self.name=self.path.stem
        raw=self.path.read_bytes()
        if self.path.suffix.lower()=='.ipa':
            with zipfile.ZipFile(self.path) as z:
                pn=next(n for n in z.namelist() if n.startswith('Payload/') and n.count('/')==2 and n.endswith('.app/Info.plist'))
                pl=plistlib.loads(z.read(pn)); raw=z.read(pn.rsplit('/',1)[0]+'/'+pl['CFBundleExecutable'])
        if raw[:4]==b'\xca\xfe\xba\xbe':
            n=struct.unpack_from('>I',raw,4)[0]
            arches=[struct.unpack_from('>5I',raw,8+i*20) for i in range(n)]
            a=next((a for a in arches if a[0]==12 and a[1]==6),next(a for a in arches if a[0]==12))
            raw=raw[a[2]:a[2]+a[3]]
        if raw[:4]!=b'\xce\xfa\xed\xfe':raise ValueError('Expected 32-bit little-endian Mach-O')
        self.data=raw; self.sections=[]; self.segments=[]; self.symbols=[]; self.entry=None
        off=28; sym=None; dysym=None
        for i in range(struct.unpack_from('<I',raw,16)[0]):
            cmd,size=struct.unpack_from('<II',raw,off)
            if cmd==1:
                sg=struct.unpack_from('<II16s8I',raw,off)
                self.segments.append({'name':sg[2].split(b'\0')[0].decode(),'addr':sg[3],'size':sg[4],'offset':sg[5],'file_size':sg[6]})
                for j in range(sg[-2]):
                    s=struct.unpack_from('<16s16s9I',raw,off+56+j*68)
                    self.sections.append({'name':s[0].split(b'\0')[0].decode(),'segment':s[1].split(b'\0')[0].decode(),'addr':s[2],'size':s[3],'offset':s[4],'flags':s[8],'reserved1':s[9],'reserved2':s[10]})
            elif cmd==2:sym=struct.unpack_from('<4I',raw,off+8)
            elif cmd==11:dysym=struct.unpack_from('<2I',raw,off+56)   # indirectsymoff, nindirectsyms
            elif cmd==5:self.entry=struct.unpack_from('<I',raw,off+76)[0]
            off+=size
        names=[]
        if sym:
            so,n,st,ss=sym
            for i in range(n):
                idx,t,se,d,a=struct.unpack_from('<IBBHI',raw,so+i*12)
                names.append(raw[st+idx:st+ss].split(b'\0')[0].decode('utf8','replace') if idx<ss else '')
                if t&0xe0 or idx>=ss:continue
                self.symbols.append((names[-1],t,se,d,a))
        # Import stubs (S_SYMBOL_STUBS): reserved1 is the first indirect symbol, reserved2 the stub size.
        self.stub_names={}
        if dysym:
            io,ni=dysym
            for s in self.sections:
                if s['flags']&0xff!=8 or not s['reserved2']:continue
                for k in range(s['size']//s['reserved2']):
                    if s['reserved1']+k>=ni:break
                    i=struct.unpack_from('<I',raw,io+4*(s['reserved1']+k))[0]
                    if i<len(names):self.stub_names[s['addr']+k*s['reserved2']]=names[i]
        self.code=[s for s in self.sections if s['flags']&0x80000000 and 'stub' not in s['name']]
        self.stub_sections=[s for s in self.sections if 'stub' in s['name']]
        self.text_symbols={}
        for name,t,se,d,a in self.symbols:
            if t&14==14 and se and self.sections[se-1] in self.code:
                self.text_symbols[a&~1]=(name,bool(d&8 or a&1))

    def locate(self, addr):
        for s in self.code:
            if s['addr']<=addr<s['addr']+s['size']:return s
    def read(self,addr,size):
        for s in self.sections:
            if s['offset'] and s['addr']<=addr and addr+size<=s['addr']+s['size']:
                o=s['offset']+addr-s['addr'];return self.data[o:o+size]
        return b''

    def discover(self):
        dis={False:cs.Cs(cs.CS_ARCH_ARM,cs.CS_MODE_ARM|cs.CS_MODE_LITTLE_ENDIAN),True:cs.Cs(cs.CS_ARCH_ARM,cs.CS_MODE_THUMB|cs.CS_MODE_LITTLE_ENDIAN)}
        for d in dis.values():d.detail=True
        seeds=[(a,t) for a,(_,t) in self.text_symbols.items()]
        if self.entry is not None:seeds.append((self.entry&~1,bool(self.entry&1)))
        # Constructors and Objective-C methods normally have symbols in this
        # build. Data pointers add conservative seeds for stripped guest libs.
        for sec in self.sections:
            if sec['name'] in ('__mod_init_func',):
                raw=self.data[sec['offset']:sec['offset']+sec['size']]
                for i in range(0,len(raw)-3,4):
                    a=struct.unpack_from('<I',raw,i)[0]
                    if self.locate(a&~1):seeds.append((a&~1,bool(a&1)))
        todo=list(seeds); found={};bad=[];self.noreturn_calls=collections.Counter();self.jump_tables=0;self.pic_labels=0
        while todo:
            pc,thumb=todo.pop()
            while (pc,thumb) not in found and self.locate(pc):
                raw=self.read(pc,4)
                ins=next(dis[thumb].disasm(raw,pc,count=1),None)
                if ins is None:bad.append((hex(pc),thumb,raw.hex()));break
                found[(pc,thumb)]=ins
                nxt=pc+ins.size; cond=ins.cc not in (arm.ARM_CC_AL,arm.ARM_CC_INVALID)
                m=ins.mnemonic.split('.')[0]
                if ins.group(cs.CS_GRP_CALL):
                    if ins.operands and ins.operands[0].type==arm.ARM_OP_IMM:
                        t=ins.operands[0].imm; tm=(not thumb) if m.startswith('blx') else thumb
                        if self.locate(t&~1):todo.append((t&~1,tm))
                        callee=self.stub_names.get(t&~1) or self.text_symbols.get(t&~1,('',))[0]
                        if not cond and noreturn(callee):self.noreturn_calls[callee]+=1;break
                elif ins.group(cs.CS_GRP_JUMP):
                    if ins.operands and ins.operands[0].type==arm.ARM_OP_IMM:
                        t=ins.operands[0].imm
                        if self.locate(t&~1):todo.append((t&~1,thumb))
                    if not cond:break
                else:
                    try:writes=ins.regs_access()[1]
                    except cs.CsError:writes=[]
                    if arm.ARM_REG_PC in writes:
                        cases=None if thumb else self.jump_table(ins,found.get((pc-4,False)))
                        if cases is not None:todo+=cases;self.jump_tables+=1
                        if not cond:break
                    if m in ('udf','bkpt'):break
                    if not thumb and m=='add':
                        label=self.pic_label(ins,found)
                        if label is not None:todo.append(label);self.pic_labels+=1
                pc=nxt
        self.instructions=found;self.bad=bad
        return found

    def pic_label(self,ins,found):
        """Code address formed by the A32 PIC idiom `ldr rX,[pc,#d]` ... `add rY,pc,rX`, or None.

        SjLj exception handling registers its landing-pad dispatch this way, so
        it is reached only through the unwinder. Only addresses inside a code
        section are returned; PIC data accesses point elsewhere.
        """
        o=ins.operands
        if ins.cc!=arm.ARM_CC_AL or ins.update_flags or len(o)!=3 or not all(x.type==arm.ARM_OP_REG for x in o) \
                or o[1].reg!=arm.ARM_REG_PC or o[2].shift.type or o[2].reg==arm.ARM_REG_PC:return None
        reg=o[2].reg
        for back in range(1,5):
            prev=found.get((ins.address-4*back,False))
            if prev is None:return None
            p=prev.operands
            if prev.mnemonic=='ldr' and len(p)==2 and p[0].type==arm.ARM_OP_REG and p[0].reg==reg and p[1].type==arm.ARM_OP_MEM \
                    and p[1].mem.base==arm.ARM_REG_PC and not p[1].mem.index and not prev.writeback:
                literal=self.read(prev.address+8+p[1].mem.disp,4)
                if len(literal)!=4:return None
                target=(ins.address+8+struct.unpack('<I',literal)[0])&0xffffffff
                return (target&~1,bool(target&1)) if self.locate(target&~1) else None
            try:writes=prev.regs_access()[1]
            except cs.CsError:return None
            if reg in writes or arm.ARM_REG_PC in writes or prev.group(cs.CS_GRP_JUMP) or prev.group(cs.CS_GRP_CALL):return None
        return None

    def jump_table(self,ins,prev):
        """Case targets of a GCC A32 switch table, or None.

        Recognises `cmp rN,#k` directly followed by `addls|addlo pc,pc,rN,lsl #2`
        (a table of branch instructions at PC+8) or `ldrls|ldrlo pc,[pc,rN,lsl #2]`
        (a table of code addresses at PC+8). The cmp bounds the table exactly.
        """
        if ins.size!=4 or not prev or prev.mnemonic!='cmp' or ins.cc not in (arm.ARM_CC_LS,arm.ARM_CC_LO):return None
        p=prev.operands
        if len(p)!=2 or p[0].type!=arm.ARM_OP_REG or p[1].type!=arm.ARM_OP_IMM or p[0].shift.type:return None
        index,count=p[0].reg,p[1].imm+(ins.cc==arm.ARM_CC_LS)
        if not 0<count<=1024:return None
        o=ins.operands;base=ins.address+8;m=ins.mnemonic[:3]
        if m=='add' and len(o)==3 and o[0].type==o[1].type==o[2].type==arm.ARM_OP_REG and o[0].reg==o[1].reg==arm.ARM_REG_PC \
                and o[2].reg==index and o[2].shift.type==arm.ARM_SFT_LSL and o[2].shift.value==2 and not ins.update_flags:
            return [(base+4*k,False) for k in range(count)]
        if m=='ldr' and ins.mnemonic in ('ldrls','ldrlo') and len(o)==2 and o[0].type==arm.ARM_OP_REG and o[0].reg==arm.ARM_REG_PC and o[1].type==arm.ARM_OP_MEM \
                and o[1].mem.base==arm.ARM_REG_PC and o[1].mem.index==index and not o[1].subtracted and o[1].shift.type==arm.ARM_SFT_LSL and o[1].shift.value==2 and not ins.writeback:
            words=self.read(base,4*count)
            if len(words)!=4*count:return None
            targets=struct.unpack(f'<{count}I',words)
            if not all(self.locate(t&~1) for t in targets):return None
            return [(t&~1,bool(t&1)) for t in targets]
        return None

    def report(self):
        if not hasattr(self,'instructions'):self.discover()
        hist=collections.Counter(i.mnemonic for i in self.instructions.values())
        allbytes=sum(s['size'] for s in self.code)
        covered=set()
        for (pc,t),i in self.instructions.items():covered.update(range(pc,pc+i.size))
        return {'path':str(self.path),'slide':hex(self.slide),'symbol_seeds':len(self.text_symbols),'instruction_count':len(self.instructions),'code_bytes':allbytes,'reachable_bytes':len(covered),'reachable_fraction':len(covered)/allbytes,'arm_instructions':sum(not t for a,t in self.instructions),'thumb_instructions':sum(t for a,t in self.instructions),'decode_failures':self.bad[:20],'jump_tables':self.jump_tables,'pic_labels':self.pic_labels,'noreturn_calls':sum(self.noreturn_calls.values()),'mnemonics':dict(hist.most_common())}

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('ipa',type=Path)
    parser.add_argument('--runtime',type=Path,default=Path(__file__).resolve().parents[2]/'runtime')
    args=parser.parse_args()
    ipa=Image(args.ipa)
    runtime=args.runtime/'touchHLE_dylibs'
    imgs=[ipa,Image(runtime/'libgcc_s.1.dylib',0x30000000),Image(runtime/'libstdc++.6.0.9.dylib',0x3748a000)]
    out=[]
    for image in imgs:
        r=image.report();out.append(r);print(json.dumps(r,indent=2),flush=True)
