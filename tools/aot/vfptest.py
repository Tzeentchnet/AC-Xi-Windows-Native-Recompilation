# ACXi port tools, 2026-12-05. SPDX-License-Identifier: MPL-2.0
"""Check the VFP host fast path against the pure SoftFloat wrapper.

Builds vfptest.c with the runtime's acxi_softfloat.c twice: as shipped, and
with ACXI_VFP_NO_FAST and ref_-prefixed entry points. Then compares results
and FPSCR on random and edge-case operands in every RMode/FZ/DN combination.
Needs only a MinGW-w64 C compiler (LLVM-MinGW or GCC), not the game.
"""
from pathlib import Path
import argparse, os, shutil, subprocess, sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from prepare_softfloat import prepare  # noqa: E402

ROOT = HERE.parents[1]


def find_compiler(explicit):
    if explicit:
        return explicit
    for name in ('x86_64-w64-mingw32-clang', 'x86_64-w64-mingw32-gcc', 'gcc'):
        found = shutil.which(name)
        if found:
            return found
    raise SystemExit('No MinGW-w64 C compiler found; pass --cc')


ENTRY = ['acxi_vfp32', 'acxi_vfp64', 'acxi_vfp_compare', 'acxi_vfp_to_int', 'acxi_int_to_vfp', 'acxi_vfp_convert']


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--cc', help='MinGW-w64 C compiler (default: first found on PATH).')
    parser.add_argument('--work', type=Path, default=ROOT / 'local' / 'vfptest')
    parser.add_argument('--cases', type=int, default=2000000, help='random cases per entry point')
    parser.add_argument('--seed', type=int, default=1)
    parser.add_argument('--exhaustive', action='store_true', help='also sweep every f32 through the unary paths')
    args = parser.parse_args()
    cc = find_compiler(args.cc)
    src = args.work / 'src'
    src.mkdir(parents=True, exist_ok=True)
    sources = [(src / s).resolve() for s in prepare(src, ROOT / 'runtime')]
    wrapper, softfloat = sources[0], sources[1:]
    includes = []
    for entry in (src / 'include_dirs.txt').read_text().split():
        includes += ['-I', str((src / entry).resolve())]
    flags = ['-std=c11', '-O2', '-fno-strict-aliasing', '-ffp-contract=off', '-w'] + \
            ['-D' + d for d in (src / 'defines.txt').read_text().split()] + includes
    obj = args.work / 'obj'
    obj.mkdir(exist_ok=True)

    def compile_one(source, out, extra=()):
        subprocess.run([cc, *flags, *extra, '-c', str(source), '-o', str(out)], check=True)
        return out

    objects = [compile_one(wrapper, obj / 'fast.o'),
               compile_one(wrapper, obj / 'ref.o', ['-DACXI_VFP_NO_FAST'] + [f'-D{e}=ref_{e[5:]}' for e in ENTRY]),
               compile_one(HERE / 'vfptest.c', obj / 'vfptest.o')]
    for s in softfloat:
        out = obj / (s.stem + '.o')
        if not out.exists():
            compile_one(s, out)
        objects.append(out)
    exe = args.work / 'vfptest.exe'
    subprocess.run([cc, '-o', str(exe), *map(str, objects)], check=True)
    env = None
    if args.exhaustive:
        env = dict(os.environ, ACXI_VFPTEST_EXHAUSTIVE='1')
    return subprocess.run([str(exe), str(args.cases), str(args.seed)], env=env).returncode


if __name__ == '__main__':
    sys.exit(main())
