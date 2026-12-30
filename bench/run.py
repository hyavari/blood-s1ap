#!/usr/bin/env python3
"""Time Blood and oxirush-s1ap on the PDUs of bench/pdus.tsv.

Usage: run.py BLOOD_BENCH OXIRUSH_COMPARE [rounds]

OXIRUSH_COMPARE is `cargo build --release --bin compare` in oxirush-s1ap/benches
(it needs oxirush-aper checked out beside oxirush-s1ap). The PDUs are oxirush-s1ap's
own benchmark set (Apache-2.0). Both decode every IE; times are medians of the rounds.
"""
import json
import os
import statistics
import subprocess
import sys

blood, oxirush = sys.argv[1], sys.argv[2]
rounds = int(sys.argv[3]) if len(sys.argv) > 3 else 5


def out(args):
    return subprocess.run(args, capture_output=True, text=True, check=True).stdout


pdus = [line.split('\t') for line in open(os.path.join(os.path.dirname(__file__), 'pdus.tsv'))
        if line.strip() and not line.startswith('#')]
print('%-28s %6s  %-42s %-34s' % ('PDU', 'octets', 'decode ns: tree / typed / reuse / oxirush', 'encode ns: tree / typed / oxirush'))
for name, wire in pdus:
    wire = wire.strip().lower()
    times = {}
    iterations = 100000
    for _ in range(rounds):
        for op in ('decode', 'encode'):
            times.setdefault(('tree', op), []).append(int(out([blood, op, str(iterations), wire])))
            times.setdefault(('typed', op), []).append(int(out([blood, op + '-typed', str(iterations), wire])))
            if op == 'decode':
                times.setdefault(('reuse', op), []).append(int(out([blood, 'stream-reuse', str(iterations), wire])))
            result = json.loads(out([oxirush, 'ours', op, str(iterations), wire]))
            times.setdefault(('oxi', op), []).append(result['ns'])
    m = {k: statistics.median(v) for k, v in times.items()}
    assert all(v > 0 for v in m.values()), (name, m)
    row = '%-28s %6d ' % (name, len(wire) // 2)
    for op in ('decode', 'encode'):
        tree, typed, oxi = (m[k, op] for k in ('tree', 'typed', 'oxi'))
        if op == 'decode':
            reuse = m['reuse', op]
            row += ' %5.0f / %5.0f / %5.0f / %-4.0f (reuse %4.1fx)  ' % (tree, typed, reuse, oxi, reuse / oxi)
        else:
            row += ' %5.0f / %5.0f / %-4.0f (typed %4.1fx)  ' % (tree, typed, oxi, typed / oxi)
    print(row, flush=True)

# The six PDUs taking turns, so that reuse sees a different shape every time.
wires = [wire.strip().lower() for _, wire in pdus]
stream = {mode: [] for mode in ('stream-fresh', 'stream-reuse')}
for _ in range(rounds):
    for mode in stream:
        stream[mode].append(int(out([blood, mode, '600000'] + wires)))
print('mixed stream, decode ns per message: fresh %.0f, reuse %.0f'
      % tuple(statistics.median(v) for v in stream.values()))
