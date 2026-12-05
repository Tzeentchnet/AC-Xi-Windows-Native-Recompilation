# ACXi port tools, 2026-12-05. SPDX-License-Identifier: MPL-2.0
"""Differential test of the AOT translator against a reference ARM emulator.

Every distinct instruction encoding the CFG finds in the given images is
translated with the real Emitter, compiled with the generated header and the
vendored SoftFloat, and run from randomised register, flag, FPSCR and memory
states. The same encoding is executed in Unicorn (QEMU, Cortex-A8 model), and
registers, NZCVQ/GE/T, FPSCR, D0-D31, memory writes and exit kinds are
compared.

Without --image, the corpus is the guest dylibs shipped in runtime/, so this
runs without the game. Pass --image with the extracted Mach-O
(local/game/ACE-Xi.app/ACE-Xi) or the IPA to include the game itself.

Requires: unicorn (2.1.x), capstone (pinned), and a MinGW-w64 C compiler
(LLVM-MinGW or GCC) that produces DLLs for this 64-bit Python.
"""
from pathlib import Path
import argparse, collections, concurrent.futures, ctypes, hashlib, json, os, random, re, shutil, struct, subprocess, sys, types

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from macho_aot import Image, cs, arm  # noqa: E402
import generate_aot  # noqa: E402
from generate_aot import Emitter, Unsupported  # noqa: E402

from unicorn import Uc, UcError, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_INTR, UC_HOOK_MEM_WRITE  # noqa: E402
from unicorn import unicorn_const as ucc  # noqa: E402
from unicorn import arm_const as ua  # noqa: E402

ROOT = HERE.parents[1]
WIN_LO, WIN_HI = 0x100000, 0x140000   # mapped guest window; below WIN_LO acts as the null region
CODE = 0x120000                       # test instruction address, mid-window so PC-relative loads land in it
SKIP = {'ldrex', 'strex'}             # stateful monitor; the harness stubs it out
CHUNK = 1500                          # test functions per generated C file

UC_R = [ua.UC_ARM_REG_R0 + i for i in range(13)] + [ua.UC_ARM_REG_SP, ua.UC_ARM_REG_LR, ua.UC_ARM_REG_PC]
UC_D = [ua.UC_ARM_REG_D0 + i for i in range(32)]
CPSR_MASK = 0xf80f0020                # NZCVQ, GE, T: everything the translator may touch
REG_NAMES = [f'r{i}' for i in range(13)] + ['sp', 'lr', 'pc']

F32_SPECIAL = [0x00000000, 0x80000000, 0x3f800000, 0xbfc00000, 0x7f800000, 0xff800000, 0x7fc00000,
               0x7f800001, 0xffbfffff, 0x00000001, 0x807fffff, 0x00800000, 0x7f7fffff, 0x4b000000,
               0x4f000000, 0xcf000000, 0x4f800000, 0x3effffff, 0x3f000000, 0x3fc00000]
F64_SPECIAL = [0x0, 0x8000000000000000, 0x3ff0000000000000, 0xbff8000000000000, 0x7ff0000000000000,
               0xfff0000000000000, 0x7ff8000000000000, 0x7ff0000000000001, 0xfff7ffffffffffff,
               0x0000000000000001, 0x800fffffffffffff, 0x0010000000000000, 0x7fefffffffffffff,
               0x41e0000000000000, 0xc1e0000000000000, 0x41f0000000000000, 0x3fe0000000000000,
               0x36a0000000000000, 0x47efffffe0000000, 0x3810000000000000]
INT_SPECIAL = [0, 1, 0xffffffff, 0x80000000, 0x7fffffff, 31, 32, 33, 255, 256, 0xffff, 0x8000]


class Context(ctypes.Structure):
    _fields_ = [('regs', ctypes.c_uint32 * 16), ('extregs', ctypes.c_uint32 * 64),
                ('cpsr', ctypes.c_uint32), ('fpscr', ctypes.c_uint32)]


# ---------------------------------------------------------------- corpus

def default_images():
    dylibs = ROOT / 'runtime' / 'touchHLE_dylibs'
    return [(dylibs / 'libgcc_s.1.dylib', 0x30000000), (dylibs / 'libstdc++.6.0.9.dylib', 0x3748a000)]


def a32_unpredictable(word):
    """Name the ARMv7 UNPREDICTABLE class of an A32 encoding, or None.

    Only classes that real compilers never emit are listed. They appear when
    the CFG walks into data, and the reference emulator's choice for them is
    as arbitrary as the translator's.
    """
    if word >> 28 == 15:
        return None
    rn, rt, rm = (word >> 16) & 15, (word >> 12) & 15, word & 15
    p, w = (word >> 24) & 1, (word >> 21) & 1
    wback = not p or w
    if (word >> 25) & 7 == 0 and (word >> 4) & 9 == 1 and (word >> 23) & 3 != 2:
        if 15 in (rn, rt, (word >> 8) & 15, rm):   # data processing, register-shifted register
            return 'register shift with pc'
    if (word >> 25) & 7 == 0 and (word >> 4) & 9 == 9 and (word >> 5) & 3:   # extra load/store
        load = (word >> 20) & 1
        double = not load and (word >> 5) & 2
        targets = (rt, rt + 1) if double else (rt,)
        if wback and (rn == 15 or rn in targets):
            return 'writeback base is a transfer register'
        if not (word >> 22) & 1 and (rm == 15 or (double and (word >> 5) & 3 == 2 and rm in targets)):
            return 'register offset is pc or a loaded register'
    media = (word >> 25) & 1 and (word >> 4) & 1
    if (word >> 26) & 3 == 1 and not media and wback and (rn == 15 or rn == rt):   # LDR/STR (immediate and register)
        return 'writeback base is the transfer register'
    return None


def build_corpus(images, mnemonic_filter):
    """Distinct (encoding, Thumb) pairs, re-decoded at CODE and translated."""
    seen = {}
    for path, slide in images:
        image = Image(path, slide)
        for (pc, thumb), ins in sorted(image.discover().items()):
            seen.setdefault((bytes(ins.bytes), thumb), (image.name, pc + slide))
    decoders = {}
    for thumb in (False, True):
        d = cs.Cs(cs.CS_ARCH_ARM, (cs.CS_MODE_THUMB if thumb else cs.CS_MODE_ARM) | cs.CS_MODE_LITTLE_ENDIAN)
        d.detail = True
        decoders[thumb] = d
    emitter = Emitter(types.SimpleNamespace(slide=0))
    tests, skipped, unpredictable = [], collections.Counter(), {}
    for (raw, thumb), origin in seen.items():
        ins = next(decoders[thumb].disasm(raw, CODE, count=1), None)
        base = ins.mnemonic.split('.')[0] if ins else None
        if ins is None or ins.size != len(raw):
            skipped['redecode'] += 1
            continue
        if base in SKIP or (mnemonic_filter and not re.search(mnemonic_filter, ins.mnemonic)):
            skipped[base if base in SKIP else 'filtered'] += 1
            continue
        reason = None if thumb else a32_unpredictable(int.from_bytes(raw, 'little'))
        if reason:
            skipped['unpredictable'] += 1
            unpredictable[raw.hex()] = f'{ins.mnemonic} {ins.op_str} ({origin[0]}@{origin[1]:#x}): {reason}'
            continue
        try:
            body = emitter.translate(ins, thumb)
        except (Unsupported, IndexError, ValueError):
            skipped['unsupported'] += 1
            continue
        tests.append({'raw': raw, 'thumb': thumb, 'text': f'{ins.mnemonic} {ins.op_str}'.strip(),
                      'mnemonic': ins.mnemonic, 'origin': origin,
                      'memory': any(o.type == arm.ARM_OP_MEM for o in ins.operands) or base in (
                          'push', 'pop', 'vpush', 'vpop') or base.startswith(('ldm', 'stm', 'vldm', 'vstm', 'fldm', 'fstm')),
                      'body': [f'c->regs[15]=0x{CODE + ins.size:x}u;'] + body})
    return tests, skipped, unpredictable


# ---------------------------------------------------------------- native build

def find_compiler(explicit):
    if explicit:
        return explicit
    for name in ('x86_64-w64-mingw32-clang', 'x86_64-w64-mingw32-gcc', 'gcc'):
        found = shutil.which(name)
        if found:
            return found
    raise SystemExit('No MinGW-w64 C compiler found; pass --cc')


def test_header():
    """The generated header, instrumented only at the memory boundary.

    The upper bound of a guest access becomes the test window's end, and each
    store is logged so memory effects can be compared without scanning.
    """
    header = generate_aot.HEADER
    bound = '(uint64_t)a+n>0x100000000ull'
    store = 'if(acxi_aot_exclusive_valid)aot_exclusive_invalidate(a,n);memcpy(m+(uint64_t)a,&v,n);'
    if header.count(bound) != 2 or header.count(store) != 1:
        raise SystemExit('Generated header changed; review the difftest instrumentation')
    header = header.replace(bound, '(uint64_t)a+n>ACXI_TEST_MEM_END')
    header = header.replace(store, 'acxi_test_log_store(a,n);' + store)
    marker = 'static inline uint64_t aot_load('
    return header.replace(marker, 'void acxi_test_log_store(uint32_t,unsigned);\n' + marker, 1)


SUPPORT_C = r'''#include "acxi_aot.h"
_Thread_local bool acxi_aot_exclusive_valid;
void acxi_aot_clear_exclusive(void){acxi_aot_exclusive_valid=false;}
void aot_exclusive_invalidate(uint32_t a,unsigned n){(void)a;(void)n;}
uint32_t aot_ldrex(AcxiContext*c,uint8_t*m,uint32_t a,uint32_t null_size,int*err){(void)c;(void)m;(void)a;(void)null_size;*err=1;return 0;}
uint32_t aot_strex(AcxiContext*c,uint8_t*m,uint32_t a,uint32_t v,uint32_t null_size,int*err){(void)c;(void)m;(void)a;(void)v;(void)null_size;*err=1;return 1;}
__declspec(dllexport) uint32_t acxi_test_stores[256][2];
__declspec(dllexport) uint32_t acxi_test_store_count;
void acxi_test_log_store(uint32_t a,unsigned n){if(acxi_test_store_count<256){acxi_test_stores[acxi_test_store_count][0]=a;acxi_test_stores[acxi_test_store_count][1]=n;}++acxi_test_store_count;}
typedef int32_t(*AcxiTest)(AcxiContext*,uint8_t*,uint32_t);
extern const AcxiTest acxi_tests[];
__declspec(dllexport) int32_t acxi_test_run(uint32_t i,AcxiContext*c,uint8_t*m,uint32_t null_size){acxi_test_store_count=0;return acxi_tests[i](c,m,null_size);}
'''


def write_if_changed(path, text):
    if not path.exists() or path.read_text() != text:
        path.write_text(text)


def build_dll(tests, work, compiler, jobs):
    src = work / 'src'
    obj = work / 'obj'
    src.mkdir(parents=True, exist_ok=True)
    obj.mkdir(parents=True, exist_ok=True)
    runtime = ROOT / 'runtime'
    from prepare_softfloat import prepare
    extra_sources = prepare(src, runtime)  # copies acxi_softfloat.* and writes include/define lists
    write_if_changed(src / 'acxi_aot.h', test_header())
    write_if_changed(src / 'support.c', SUPPORT_C)
    sources = [src / 'support.c'] + [(src / s).resolve() for s in extra_sources]
    prologue = 'uint32_t a,b,v,shc,addr,base;uint64_t wide;AotShift sh;int err=0;'
    for start in range(0, len(tests), CHUNK):
        lines = ['#include "acxi_aot.h"']
        for i in range(start, min(start + CHUNK, len(tests))):
            t = tests[i]
            lines.append(f'/* {t["text"]} */')
            lines.append(f'int32_t acxi_t{i}(AcxiContext*restrict c,uint8_t*restrict m,uint32_t null_size){{{prologue}')
            lines += t['body']
            lines.append('return err?-2:AOT_CONTINUE;}')
        path = src / f'tests_{start // CHUNK:03d}.c'
        write_if_changed(path, '\n'.join(lines) + '\n')
        sources.append(path)
    table = ['#include "acxi_aot.h"', 'typedef int32_t(*AcxiTest)(AcxiContext*,uint8_t*,uint32_t);']
    table += [f'int32_t acxi_t{i}(AcxiContext*,uint8_t*,uint32_t);' for i in range(len(tests))]
    table.append('const AcxiTest acxi_tests[]={' + ','.join(f'acxi_t{i}' for i in range(len(tests))) + '};')
    write_if_changed(src / 'table.c', '\n'.join(table) + '\n')
    sources.append(src / 'table.c')

    includes = []
    for entry in (src / 'include_dirs.txt').read_text().split():
        includes += ['-I', str((src / entry).resolve())]
    defines = ['-D' + d for d in (src / 'defines.txt').read_text().split()]
    flags = ['-std=c11', '-O2', '-fno-strict-aliasing', '-ffp-contract=off', '-w',
             f'-DACXI_TEST_MEM_END=0x{WIN_HI:x}ull'] + defines + includes
    flag_key = hashlib.sha256('\0'.join([compiler] + flags).encode()).hexdigest()[:16]

    def compile_one(source):
        digest = hashlib.sha256(source.read_bytes() + (src / 'acxi_aot.h').read_bytes() + flag_key.encode()).hexdigest()[:24]
        out = obj / f'{source.stem}-{digest}.o'
        if not out.exists():
            tmp = out.with_suffix('.tmp')
            subprocess.run([compiler, *flags, '-c', str(source), '-o', str(tmp)], check=True)
            tmp.replace(out)
        return out

    with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
        objects = list(pool.map(compile_one, sources))
    dll = work / f'difftest-{hashlib.sha256("".join(o.name for o in objects).encode()).hexdigest()[:12]}.dll'
    if not dll.exists():
        subprocess.run([compiler, '-shared', '-o', str(dll), *map(str, objects)], check=True)
    return dll


# ---------------------------------------------------------------- states

class StateGen:
    def __init__(self, rng):
        self.rng = rng

    def int_reg(self, memory):
        r = self.rng.random()
        if r < (0.55 if memory else 0.2):
            return (self.rng.randrange(WIN_LO + 0x4000, WIN_HI - 0x4000) & ~3) | (self.rng.random() < 0.1)
        if r < (0.75 if memory else 0.45):
            return self.rng.randrange(0, 64) * (4 if memory else 1)
        if r < 0.85:
            return self.rng.choice(INT_SPECIAL)
        return self.rng.getrandbits(32)

    def ext_regs(self):
        words = []
        for _ in range(32):
            r = self.rng.random()
            if r < 0.3:
                d = self.rng.choice(F64_SPECIAL) ^ (self.rng.getrandbits(1) << 63)
                words += [d & 0xffffffff, d >> 32]
            elif r < 0.5:
                d = struct.unpack('<Q', struct.pack('<d', self.rng.uniform(-1e6, 1e6)))[0]
                words += [d & 0xffffffff, d >> 32]
            else:
                for _ in range(2):
                    s = self.rng.random()
                    if s < 0.45:
                        words.append(self.rng.choice(F32_SPECIAL) ^ (self.rng.getrandbits(1) << 31))
                    elif s < 0.8:
                        words.append(struct.unpack('<I', struct.pack('<f', self.rng.uniform(-1e4, 1e4)))[0])
                    else:
                        words.append(self.rng.getrandbits(32))
        return words

    def make(self, test, base_cpsr):
        regs = [self.int_reg(test['memory']) for _ in range(13)]
        regs.append((self.rng.randrange(WIN_LO + 0x8000, WIN_HI - 0x8000) & ~7))   # sp
        regs.append(self.int_reg(False))                                         # lr
        cpsr = (base_cpsr & 0x0000ffdf) | (self.rng.getrandbits(5) << 27)        # random NZCVQ, GE clear
        fpscr = (self.rng.getrandbits(4) << 28) | (self.rng.getrandbits(1) << 25) | \
                (self.rng.getrandbits(1) << 24) | (self.rng.getrandbits(2) << 22)
        return regs, cpsr, fpscr, self.ext_regs()


# ---------------------------------------------------------------- runner

class Runner:
    def __init__(self, dll_path, seed):
        self.dll = ctypes.CDLL(str(dll_path))
        self.run_native = self.dll.acxi_test_run
        self.run_native.restype = ctypes.c_int32
        self.run_native.argtypes = [ctypes.c_uint32, ctypes.POINTER(Context), ctypes.c_void_p, ctypes.c_uint32]
        self.store_count = ctypes.c_uint32.in_dll(self.dll, 'acxi_test_store_count')
        self.stores = ((ctypes.c_uint32 * 2) * 256).in_dll(self.dll, 'acxi_test_stores')
        rng = random.Random(seed ^ 0x5eed)
        self.baseline = bytes(rng.getrandbits(8) for _ in range(WIN_HI - WIN_LO))
        self.native_mem = ctypes.create_string_buffer(self.baseline, WIN_HI - WIN_LO)
        self.native_base = ctypes.addressof(self.native_mem) - WIN_LO   # guest address 0
        self.uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        self.uc.ctl_set_cpu_model(ua.UC_CPU_ARM_CORTEX_A8)
        self.uc.mem_map(WIN_LO, WIN_HI - WIN_LO)
        self.uc.mem_write(WIN_LO, self.baseline)
        self.uc.reg_write(ua.UC_ARM_REG_C1_C0_2, self.uc.reg_read(ua.UC_ARM_REG_C1_C0_2) | 0xf00000)
        self.uc.reg_write(ua.UC_ARM_REG_FPEXC, 0x40000000)
        self.base_cpsr = self.uc.reg_read(ua.UC_ARM_REG_CPSR)
        # Writing CPSR does not reliably leave QEMU's Thumb state, so every run
        # starts from this saved A32 context.
        self.clean = self.uc.context_save()
        self.interrupts = []
        self.uc_writes = []
        self.uc.hook_add(UC_HOOK_INTR, self._on_interrupt)
        self.uc.hook_add(UC_HOOK_MEM_WRITE, self._on_write)

    def _on_interrupt(self, uc, intno, _):
        self.interrupts.append(intno)
        uc.emu_stop()

    def _on_write(self, uc, access, address, size, value, _):
        self.uc_writes.append((address, size))

    def place(self, raw):
        self.current = raw
        self.uc.mem_write(CODE, raw)
        self.uc.ctl_remove_cache(CODE, CODE + 4)   # Unicorn caches translated blocks by address
        ctypes.memmove(self.native_base + CODE, raw, len(raw))

    def restore(self, ranges):
        for a, n in ranges:
            lo, hi = max(a, WIN_LO), min(a + n, WIN_HI)
            if lo < hi:
                chunk = self.baseline[lo - WIN_LO:hi - WIN_LO]
                self.uc.mem_write(lo, chunk)
                ctypes.memmove(self.native_base + lo, chunk, hi - lo)
                if lo < CODE + 4 and CODE < hi:   # a store hit the instruction itself
                    self.place(self.current)

    def run(self, index, test, state):
        regs, cpsr, fpscr, ext = state
        thumb = test['thumb']
        ctx = Context()
        for i, v in enumerate(regs):
            ctx.regs[i] = v
        ctx.regs[15] = CODE
        for i, v in enumerate(ext):
            ctx.extregs[i] = v
        ctx.cpsr = cpsr | (thumb << 5)
        ctx.fpscr = fpscr
        native_result = self.run_native(index, ctypes.byref(ctx), self.native_base, WIN_LO)
        native_stores = [tuple(self.stores[i]) for i in range(min(self.store_count.value, 256))]

        uc = self.uc
        uc.context_restore(self.clean)
        uc.reg_write_batch(list(zip(UC_R[:15], regs)) + [(ua.UC_ARM_REG_CPSR, cpsr), (ua.UC_ARM_REG_FPSCR, fpscr)] +
                           [(UC_D[i], ext[2 * i] | (ext[2 * i + 1] << 32)) for i in range(32)])
        self.interrupts.clear()
        self.uc_writes.clear()
        uc_error = None
        try:
            uc.emu_start(CODE | thumb, 0, count=1)
        except UcError as e:
            uc_error = e.errno
        out_regs = uc.reg_read_batch(UC_R)
        out_cpsr = uc.reg_read(ua.UC_ARM_REG_CPSR)
        out_fpscr = uc.reg_read(ua.UC_ARM_REG_FPSCR)
        out_d = uc.reg_read_batch(UC_D)

        # Classify both exits.
        if uc_error in (ucc.UC_ERR_READ_UNMAPPED, ucc.UC_ERR_WRITE_UNMAPPED, ucc.UC_ERR_READ_UNALIGNED, ucc.UC_ERR_WRITE_UNALIGNED):
            ref = 'memory-fault'
        elif uc_error in (None, ucc.UC_ERR_FETCH_UNMAPPED):   # a branch out of the window still completed
            ref = 'ok' if not self.interrupts else {2: 'svc', 7: 'bkpt'}.get(self.interrupts[0], f'interrupt-{self.interrupts[0]}')
        elif uc_error == ucc.UC_ERR_INSN_INVALID:
            ref = 'reference-undefined'   # e.g. UNPREDICTABLE should-be-zero bits; reported, not failed
        else:
            ref = f'unicorn-error-{uc_error}'
        native = {-2: 'memory-fault', -4: 'bkpt'}.get(native_result, 'ok' if native_result == -100 else 'svc' if native_result >= 0 else f'result-{native_result}')
        diffs = []
        if ref == 'reference-undefined':
            pass
        elif native != ref:
            diffs.append(('exit', native, ref))
        elif ref in ('ok', 'svc', 'bkpt'):
            if not (out_cpsr & 0x20) and not (ctx.cpsr & 0x20) and (ctx.regs[15] ^ out_regs[15]) & ~3 == 0:
                out_regs = list(out_regs)
                out_regs[15] = ctx.regs[15]   # A32 BXWritePC/ALUWritePC with bits[1:0]=10 is UNPREDICTABLE
            for i in range(16):
                if ctx.regs[i] != out_regs[i]:
                    diffs.append((REG_NAMES[i], ctx.regs[i], out_regs[i]))
            if (ctx.cpsr ^ out_cpsr) & CPSR_MASK:
                diffs.append(('cpsr', ctx.cpsr & CPSR_MASK, out_cpsr & CPSR_MASK))
            if ctx.fpscr != out_fpscr:
                diffs.append(('fpscr', ctx.fpscr, out_fpscr))
            for i in range(32):
                mine = ctx.extregs[2 * i] | (ctx.extregs[2 * i + 1] << 32)
                if mine != out_d[i]:
                    diffs.append((f'd{i}', mine, out_d[i]))
            for a, n in sorted(set(native_stores) | set(self.uc_writes)):
                lo, hi = max(a, WIN_LO), min(a + n, WIN_HI)
                if lo < hi:
                    mine = ctypes.string_at(self.native_base + lo, hi - lo)
                    theirs = bytes(uc.mem_read(lo, hi - lo))
                    if mine != theirs:
                        diffs.append((f'mem[{lo:#x}]', mine.hex(), theirs.hex()))
            if self.store_count.value > 256:
                diffs.append(('store-log', 'overflow', ''))
        self.restore(native_stores + self.uc_writes)
        return ref, diffs


def fmt(value):
    return f'{value:#010x}' if isinstance(value, int) and value < (1 << 32) else (f'{value:#018x}' if isinstance(value, int) else str(value))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--image', type=Path, action='append', default=[],
                        help='Mach-O or IPA to add to the corpus (repeatable). Default: the runtime dylibs only.')
    parser.add_argument('--no-dylibs', action='store_true', help='Do not add the runtime dylibs to the corpus.')
    parser.add_argument('--states', type=int, default=8, help='Random states per encoding (default 8).')
    parser.add_argument('--seed', type=int, default=1)
    parser.add_argument('--filter', help='Only mnemonics matching this regular expression.')
    parser.add_argument('--limit', type=int, help='Test at most this many encodings (sampled with --seed).')
    parser.add_argument('--work', type=Path, default=ROOT / 'local' / 'difftest')
    parser.add_argument('--cc', help='MinGW-w64 C compiler (default: first of x86_64-w64-mingw32-clang/-gcc, gcc on PATH).')
    parser.add_argument('--jobs', type=int, default=os.cpu_count() or 4)
    parser.add_argument('--examples', type=int, default=3, help='Examples kept per mismatching mnemonic.')
    parser.add_argument('--report', type=Path, help='Write the JSON report here (default: <work>/report.json).')
    args = parser.parse_args()

    images = [] if args.no_dylibs else default_images()
    images += [(p, 0) for p in args.image]
    if not images:
        raise SystemExit('Empty corpus')
    tests, skipped, unpredictable = build_corpus(images, args.filter)
    if args.limit and len(tests) > args.limit:
        tests = random.Random(args.seed).sample(tests, args.limit)
    print(f'{len(tests)} encodings to test; skipped {dict(skipped)}', flush=True)
    args.work.mkdir(parents=True, exist_ok=True)
    dll = build_dll(tests, args.work, find_compiler(args.cc), args.jobs)
    runner = Runner(dll, args.seed)
    gen = StateGen(random.Random(args.seed))

    exits = collections.Counter()
    failures = collections.defaultdict(list)
    failing_encodings = collections.Counter()
    rejected = {}
    for index, test in enumerate(tests):
        runner.place(test['raw'])
        failed = False
        for _ in range(args.states):
            state = gen.make(test, runner.base_cpsr)
            ref, diffs = runner.run(index, test, state)
            exits[ref] += 1
            if ref == 'reference-undefined':
                rejected.setdefault(test['raw'].hex(), f'{test["text"]} ({test["origin"][0]}@{test["origin"][1]:#x})')
            if diffs:
                failed = True
                key = test['mnemonic']
                if len(failures[key]) < args.examples:
                    regs, cpsr, fpscr, ext = state
                    failures[key].append({
                        'encoding': test['raw'].hex(), 'thumb': test['thumb'], 'instruction': test['text'],
                        'origin': f'{test["origin"][0]}@{test["origin"][1]:#x}',
                        'state': {'regs': [fmt(r) for r in regs], 'cpsr': fmt(cpsr), 'fpscr': fmt(fpscr)},
                        'diffs': [{'field': f, 'translated': fmt(a), 'reference': fmt(b)} for f, a, b in diffs[:8]]})
        if failed:
            failing_encodings[test['mnemonic']] += 1
        if (index + 1) % 2000 == 0:
            print(f'  {index + 1}/{len(tests)} encodings, {sum(failing_encodings.values())} failing', flush=True)

    report = {'encodings': len(tests), 'states_per_encoding': args.states, 'seed': args.seed,
              'skipped': dict(skipped), 'exits': dict(exits),
              'failing_encodings': sum(failing_encodings.values()),
              'failing_by_mnemonic': dict(failing_encodings.most_common()),
              'reference_rejected_encodings': rejected,
              'unpredictable_encodings': unpredictable,
              'examples': failures}
    out = args.report or args.work / 'report.json'
    out.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({k: report[k] for k in ('encodings', 'exits', 'failing_encodings', 'failing_by_mnemonic', 'reference_rejected_encodings')}, indent=2))
    print('Report:', out)
    return 1 if failing_encodings else 0


if __name__ == '__main__':
    sys.exit(main())
