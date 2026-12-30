#!/usr/bin/env python3
"""Coverage of the random corpus, then damaged input: the tool must answer every line without crashing.

Usage: fuzz.py TOOL [seeds] [per-seed]
"""
import collections
import random
import shlex
import subprocess
import sys

from diff import TOP, Skip, make


def corpus(seed, count):
    rng = random.Random(seed)
    out, names, refused = [], collections.Counter(), 0
    while len(out) < count:
        try:
            value = make(rng, TOP)
            TOP.set_val(value)
            out.append(TOP.to_aper())
            names[value[1]['value'][0]] += 1
        except Skip:
            continue
        except Exception:
            refused += 1
            assert refused < count * 4
    return out, names


def damage(rng, wire):
    b = bytearray(wire)
    how = rng.randrange(5)
    if how == 0:
        return bytes(b[:rng.randrange(len(b))])
    if how == 1:
        for _ in range(rng.randrange(1, 9)):
            b[rng.randrange(len(b))] ^= 1 << rng.randrange(8)
    elif how == 2:
        at = rng.randrange(len(b))
        b[at:at + 1] = bytes([rng.choice([0, 0x7F, 0x80, 0xBF, 0xC1, 0xC4, 0xFF])])
    elif how == 3:
        at = rng.randrange(len(b))
        b[at:at] = rng.randbytes(rng.randrange(1, 6))
    else:
        return rng.randbytes(rng.randrange(1, 64))
    return bytes(b)


def main():
    tool = sys.argv[1]
    seeds = int(sys.argv[2]) if len(sys.argv) > 2 else 3
    count = int(sys.argv[3]) if len(sys.argv) > 3 else 1000
    names, total, answers = collections.Counter(), 0, collections.Counter()
    for seed in range(100, 100 + seeds):
        wires, seen = corpus(seed, count)
        names += seen
        rng = random.Random(seed)
        bad = [damage(rng, w) for w in wires for _ in range(20)]
        bad = [b for b in bad if b]
        out = subprocess.run(shlex.split(tool), input=''.join(b.hex() + '\n' for b in bad), capture_output=True, text=True, timeout=600)
        lines = out.stdout.splitlines()
        if out.returncode or len(lines) != len(bad):
            print('CRASH seed', seed, out.returncode, out.stderr[-800:])
            sys.exit(1)
        total += len(bad)
        answers.update(' '.join(l.split(' ')[:2]) if l.startswith('err') else 'ok' for l in lines)
    print('message types covered:', len(names))
    print('damaged inputs:', total, dict(answers))


if __name__ == '__main__':
    main()
