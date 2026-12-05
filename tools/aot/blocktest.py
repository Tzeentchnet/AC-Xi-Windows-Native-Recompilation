# ACXi port tools, 2026-12-05. SPDX-License-Identifier: MPL-2.0
"""Check generate_blocks.py's per-block budget charging against per-instruction charging.

Each page of a translation (generate_aot.py output) goes through
generate_blocks.py twice: with --exact-step (a budget check on every
instruction) and without (one charge per basic block). Both are compiled into
one test program per page, which starts at every label from random register,
flag, FPSCR and memory states (blocktest.c). It checks that:

- full runs end with the same registers, flags, memory, result and remaining
  ticks (ticks are not compared after a memory error, which stops inside a
  block that is already charged);
- a single step (budget 1) in the block build matches the exact build run for
  that block's length.

Without arguments, the public-only translation (local/generated-public-base)
is used, so this runs without the game. Pass the game's translation
(local/generated-base) to check it as well. Needs a MinGW-w64 C compiler.
"""
from pathlib import Path
import argparse, concurrent.futures, hashlib, os, re, shutil, subprocess, sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
EXCLUSIVE = re.compile(r'^(?:static _Thread_local uint32_t exclusive_address|_Thread_local bool acxi_aot_exclusive_valid|'
                       r'void aot_exclusive_invalidate|uint32_t aot_ldrex|uint32_t aot_strex)\b.*$', re.M)


def generate(base, work, exact):
    target = work / ('exact' if exact else 'block')
    if target.exists():
        shutil.rmtree(target)
    args = [sys.executable, str(HERE / 'generate_blocks.py'), str(base), str(target)] + (['--exact-step'] if exact else [])
    subprocess.run(args, check=True, stdout=subprocess.DEVNULL)
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('base', type=Path, nargs='?', default=ROOT / 'local/generated-public-base',
                        help='generate_aot.py output (default: local/generated-public-base)')
    parser.add_argument('--work', type=Path, default=ROOT / 'local/blocktest')
    parser.add_argument('--cc', default=os.environ.get('CC') or 'x86_64-w64-mingw32-clang')
    parser.add_argument('--jobs', type=int, default=os.cpu_count() or 4)
    parser.add_argument('--trials', type=int, default=2, help='random states per label (default 2)')
    parser.add_argument('--seed', type=lambda s: int(s, 0), default=1)
    parser.add_argument('--pages', nargs='*', help='only these pages, e.g. page_00010')
    args = parser.parse_args()
    base = args.base.resolve()
    work = args.work.resolve()
    if work == base or base in work.parents:
        raise ValueError('The work folder must be outside the translation')
    work.mkdir(parents=True, exist_ok=True)
    exact = generate(base, work, True)
    block = generate(base, work, False)

    pages = sorted(p.stem for p in exact.glob('page_*.c'))
    if args.pages:
        pages = [p for p in pages if p in args.pages]
        if len(pages) != len(args.pages):
            raise ValueError('Unknown page in --pages')
    includes = []
    for entry in (exact / 'include_dirs.txt').read_text().split():
        includes += ['-I', str((exact / entry).resolve())]
    defines = ['-D' + d for d in (exact / 'defines.txt').read_text().split()]
    flags = ['-std=c11', '-O1', '-fno-strict-aliasing', '-ffp-contract=off', '-w', '-I', str(exact)] + defines + includes

    # Support code: SoftFloat and the exclusive-monitor helpers from runtime.c.
    support = work / 'support'
    support.mkdir(exist_ok=True)
    runtime = (exact / 'runtime.c').read_text()
    helpers = EXCLUSIVE.findall(runtime)
    if len(helpers) != 5:
        raise ValueError('Exclusive-monitor helpers in runtime.c changed; update blocktest.py')
    (support / 'support.c').write_text('#include "acxi_aot.h"\n' + '\n'.join(helpers) + '\n')
    sources = [support / 'support.c']
    for line in (exact / 'sources.txt').read_text().splitlines():
        if line and not line.startswith('page_') and line not in ('runtime.c', 'trampoline.c'):
            sources.append((exact / line).resolve())

    def compile_to(source, out, extra=()):
        subprocess.run([args.cc, *flags, *extra, '-c', str(source), '-o', str(out)], check=True)
        return out

    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        support_objects = list(pool.map(lambda s: compile_to(s, support / (hashlib.sha256(str(s).encode()).hexdigest()[:12] + '.o')), sources))
        driver = compile_to(HERE / 'blocktest.c', support / 'blocktest.o')

        def test_page(page):
            text = (block / f'{page}.c').read_text()
            labels = [int(k, 16) for k in re.findall(r'^L_([0-9a-f]+): ', text, re.M)]
            lengths = {int(k, 16): int(n) for k, n in re.findall(r'^L_([0-9a-f]+): .*\nif\(remaining<(\d+)u\)', text, re.M)}
            folder = work / 'pages' / page
            folder.mkdir(parents=True, exist_ok=True)
            harness = folder / 'harness.c'
            harness.write_text('\n'.join([
                f'#define {page} page_exact', f'#include "{(exact / page).as_posix()}.c"', f'#undef {page}',
                f'#define {page} page_block', f'#include "{(block / page).as_posix()}.c"', f'#undef {page}',
                'const unsigned acxi_label_count=%d;' % len(labels),
                'const uint32_t acxi_labels[]={%s};' % ','.join(f'0x{k:x}u' for k in labels),
                'const uint32_t acxi_lengths[]={%s};' % ','.join(str(lengths.get(k, 1)) for k in labels), '']))
            obj = compile_to(harness, folder / 'harness.o')
            exe = folder / 'blocktest.exe'
            subprocess.run([args.cc, '-o', str(exe), str(driver), str(obj), *map(str, support_objects)], check=True)
            result = subprocess.run([str(exe), str(args.trials), str(args.seed)], capture_output=True, text=True)
            return page, result.returncode, result.stdout.strip() or result.stderr.strip()

        failed = 0
        for page, code, output in pool.map(test_page, pages):
            if code:
                failed += 1
            print(f'{page}: {output.splitlines()[-1] if output else "no output"}' + ('' if not code else '\n' + output))
    print(f'{len(pages)} pages, {failed} failing')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
