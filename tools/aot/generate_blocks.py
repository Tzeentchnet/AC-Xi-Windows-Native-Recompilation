# ACXi port tools, 2026-10-29. SPDX-License-Identifier: MPL-2.0
"""Generate within-page static native control flow from AOT C.

This transformation preserves each semantic case verbatim. It replaces global
per-instruction dispatch with native labels, direct sequential gotos, and one
page-local dispatch at control-flow transfers. Immediate branches to labels
in the same page jump directly, behind a PC check.

The instruction budget is charged once per straight-line block, at the label
where the block is entered: the number of instructions from there to the end
of the block. Inside a block, instructions fall through to an unchecked label.
A block ends at a control-flow instruction or at one that can return early (an
SVC or a trap). When fewer ticks remain than the block needs, the whole block
still runs and the budget drops to 0, so the caller sees it as used up and
never spins. One consequence is that a single step (budget 1) runs to the end
of the block. --exact-step charges every instruction instead and makes
stepping exact, at the cost of a check on each one.
The input directory is read only and must differ from the output directory.
"""
from pathlib import Path
import argparse,re,sys,shutil,json,os

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('source',type=Path)
parser.add_argument('target',type=Path)
parser.add_argument('--exact-step',action='store_true',help='charge the budget per instruction, so single steps are exact')
args=parser.parse_args()
source=args.source.resolve()
target=args.target.resolve()
if source==target:raise ValueError('Input and output must differ')
target.mkdir(exist_ok=True)
def relative(path,start):
    try:return os.path.relpath(path,start)
    except ValueError:return str(Path(path).resolve())  # different drives
header=(source/'acxi_aot.h').read_text()
exithelper='\nstatic inline int32_t aot_page_exit(uint64_t*budget,uint64_t remaining,int32_t result){*budget=remaining;return result;}\n'
exithelper+=f'#define ACXI_AOT_EXACT_STEP {int(args.exact_step)}\n'
guard_end=header.rfind('#endif')
if guard_end<0:raise ValueError('Expected guarded generated header')
(target/'acxi_aot.h').write_text(header[:guard_end]+exithelper+header[guard_end:])
sources=(source/'sources.txt').read_text().splitlines()
for file in source.iterdir():
    if file.is_file() and file.name!='acxi_aot.h' and (file.suffix=='.h' or file.name in ('defines.txt','platform.h')):
        shutil.copyfile(file,target/file.name)
if (source/'include_dirs.txt').exists():
    dirs=[]
    for entry in (source/'include_dirs.txt').read_text().splitlines():
        if not entry.strip():continue
        dirs.append('.' if entry.strip()=='.' else relative((source/entry).resolve(),target))
    (target/'include_dirs.txt').write_text('\n'.join(dirs)+'\n')
output_sources=[]
stats={'exact_step':args.exact_step,'pages':0,'blocks':0,'block_charged_labels':0,'instruction_labels':0,'direct_sequential_edges':0,'direct_branch_edges':0,'control_flow_cases':0}
STATIC_BRANCH=re.compile(r'\bv=0x([0-9a-f]+)u;\n(?:c->regs\[14\]=0x[0-9a-f]+u;\n)?aot_branch\(c,v,([01])\);')
for name in sources:
    parts=Path(name).parts
    external=Path(name).is_absolute() or bool(parts and parts[0]=='..')
    output_sources.append(relative((source/name).resolve(),target) if external else name)
    if not name.startswith('page_'):
        if name!='runtime.c' and not external:
            (target/name).parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(source/name,target/name)
        continue
    original=(source/name).read_text()
    page=int(name.split('_')[1].split('.')[0],16)
    namefn=name[:-2]
    starts=list(re.finditer(r'^case 0x([0-9a-f]+)u: /\* (.*?) \*/\n',original,re.M))
    cases={}
    for j,start in enumerate(starts):
        end=starts[j+1].start() if j+1<len(starts) else original.index('\ndefault:return -5;',start.end())
        body=original[start.end():end]
        assert body.rstrip().endswith('return err?-2:AOT_CONTINUE;')
        body=body[:body.rfind('return err?-2:AOT_CONTINUE;')].rstrip()
        key=int(start[1],16)
        nxt=int(re.search(r'c->regs\[15\]=0x([0-9a-f]+)u;',body)[1],16)|(key&1)
        cases[key]=(start[2],body,nxt)
    lines=['#include "acxi_aot.h"',f'int32_t {namefn}(AcxiContext*restrict c,uint8_t*restrict m,uint32_t null_size,uint64_t*budget){{',
           'uint32_t a,b,v,shc,addr,base;uint64_t wide;AotShift sh;int err=0;uint64_t remaining=*budget;',
           'dispatch:',f'if(!remaining)return aot_page_exit(budget,remaining,-1);',
           f'if((c->regs[15]>>12)!=0x{page:x}u)return aot_page_exit(budget,remaining,AOT_CONTINUE);',
           'switch(c->regs[15]|((c->cpsr>>5)&1u)){']
    for key in cases:lines.append(f'case 0x{key:x}u:goto L_{key:x};')
    lines+=['default:return aot_page_exit(budget,remaining,-5);','}']
    # A block continues into the next instruction unless this one transfers
    # control or can return early. Fall-through successors always lie at a
    # higher address, so lengths are computed from the end of the page.
    chain={}
    for key,(mnemonic,body,nxt) in cases.items():
        control='aot_branch(' in body or body.count('c->regs[15]')>1
        chain[key]=nxt if nxt in cases and not control and 'return ' not in body and not args.exact_step else None
    length={}
    for key in sorted(cases,reverse=True):
        length[key]=1+(length[chain[key]] if chain[key] is not None else 0)
    entered={nxt for nxt in chain.values() if nxt is not None}
    stats['blocks']+=sum(1 for key in cases if key not in entered)
    for key,(mnemonic,body,nxt) in cases.items():
        # Every early exit saves the remaining budget. An exit inside a block
        # (a memory error) has the rest of the block already charged.
        body=re.sub(r'\breturn ([^;]+);',r'return aot_page_exit(budget,remaining,\1);',body)
        n=length[key]
        stats['block_charged_labels']+=int(n>1)
        exhausted='return aot_page_exit(budget,remaining,-1);'
        # A short budget runs the whole block and ends at 0. This form
        # compiles smaller than a saturating subtraction.
        charge=[f'if(!remaining){exhausted}','--remaining;'] if n==1 else \
               [f'if(remaining<{n}u){{if(!remaining){exhausted}remaining={n}u;}}',f'remaining-={n}u;']
        # Port hooks go after the I_ label, so they run however the
        # instruction is reached.
        lines += [f'L_{key:x}: /* {mnemonic} */',*charge,f'I_{key:x}:',body,
                  'if(err)return aot_page_exit(budget,remaining,-2);']
        control='aot_branch(' in body or body.count('c->regs[15]')>1
        # Immediate branch targets in this page get a direct, guarded edge. The
        # guard compares the actual PC and Thumb state, so a wrong prediction
        # only falls back to dispatch; it can never pick the wrong label.
        static=[]
        for addr,exchange in STATIC_BRANCH.findall(body):
            addr=int(addr,16);thumb=(addr&1) if exchange=="1" else (key&1)
            dest=(addr&(~1 if thumb else ~3))|thumb
            if dest in cases and dest!=nxt and dest not in static:static.append(dest)
        if chain[key] is not None:
            lines.append(f'goto I_{nxt:x};')
            stats['direct_sequential_edges']+=1
        elif nxt in cases and not control:
            lines.append(f'goto L_{nxt:x};')
            stats['direct_sequential_edges']+=1
        else:
            edges=[dest for dest in [nxt] if dest in cases]
            stats['direct_sequential_edges']+=len(edges)
            stats['direct_branch_edges']+=len(static)
            # An unconditional branch never falls through: test its target first.
            edges=static+edges if 'aot_cond(' not in body else edges+static
            for dest in edges:
                lines.append(f'if((c->regs[15]|((c->cpsr>>5)&1u))==0x{dest:x}u)goto L_{dest:x};')
            lines.append('goto dispatch;')
        stats['control_flow_cases']+=int(control)
    lines.append('}')
    (target/name).write_text('\n'.join(lines)+'\n')
    stats['pages']+=1;stats['instruction_labels']+=len(cases)

runtime=(source/'runtime.c').read_text()
runtime=re.sub(r'(int32_t page_[0-9a-f]+\(AcxiContext\*,uint8_t\*,uint32_t)\);',r'\1,uint64_t*);',runtime)
runtime=re.sub(r'(result=page_[0-9a-f]+\(c,m,null_size)\)',r'\1,&remaining)',runtime)
old_dispatch='if(result==-5)result=acxi_aot_trampoline(c,m,null_size);\n        --remaining;'
if runtime.count(old_dispatch)!=1:raise ValueError('Baseline dispatch changed; review budget transformation before generating')
runtime=runtime.replace(old_dispatch,
                        'if(result==-5){result=acxi_aot_trampoline(c,m,null_size);--remaining;}')
runtime+=f'bool acxi_aot_exact_step(void){{return {"true" if args.exact_step else "false"};}}\n'
(target/'runtime.c').write_text(runtime)
(target/'sources.txt').write_text('\n'.join(output_sources)+'\n')
(target/'optimization.json').write_text(json.dumps(stats,indent=2)+'\n')
print(json.dumps(stats,indent=2))
