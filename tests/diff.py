#!/usr/bin/env python3
"""Differential test: random S1AP PDUs encoded by pycrate, decoded and re-encoded by Blood.

Usage: diff.py TOOL [count] [seed]

TOOL is a command line: "s1ap-tool" for the tree codec, "s1ap-tool typed" for the typed one.
"""
import random
import shlex
import subprocess
import sys

from pycrate_asn1dir import S1AP

TOP = S1AP.S1AP_PDU_Descriptions.S1AP_PDU


class Skip(Exception):
    pass


def span(rng, constraint, cap):
    """A value allowed by the root of a constraint, favouring the edges."""
    if constraint is None:
        return rng.choice([0, 1, 5, 127, 128, rng.randrange(cap)]), None
    item = rng.choice(constraint.root)
    if isinstance(item, int):
        return item, item
    lo, hi = item.lb, item.ub
    if hi is None:
        hi = lo + cap
    return rng.choice([lo, hi, rng.randint(lo, hi), rng.randint(lo, min(hi, lo + cap))]), hi


def rows(obj):
    table = obj._const_tab
    value = table._val if table is not None else None
    return [] if value is None else list(value.root) + list(value.ext or [])


def size(rng, obj, depth):
    constraint = getattr(obj, '_const_sz', None)
    n, _ = span(rng, constraint, 4)
    lo = 0 if constraint is None else min(i if isinstance(i, int) else i.lb for i in constraint.root)
    if n > 8 and (depth > 3 or rng.random() < 0.95):
        n = lo + rng.randrange(3)
        hi = None if constraint is None else constraint.root[0]
        if hi is not None and not isinstance(hi, int) and hi.ub is not None:
            n = min(n, hi.ub)
    return n


def make(rng, obj, depth=0, key=None):
    """A random pycrate value for the type `obj`."""
    kind = obj.TYPE
    if kind == 'INTEGER':
        return span(rng, getattr(obj, '_const_val', None), 1 << 16)[0]
    if kind == 'ENUMERATED':
        return rng.choice(list(obj._root) + list(obj._ext or []))
    if kind == 'NULL':
        return 0
    if kind == 'BIT STRING':
        n = size(rng, obj, depth)
        return (rng.getrandbits(n) if n else 0, n)
    if kind == 'OCTET STRING':
        n = size(rng, obj, depth)
        if rng.random() < 0.02 and getattr(obj, '_const_sz', None) is None:
            n = rng.choice([127, 128, 200, 16383, 16384, 20000, 70000])
        return rng.randbytes(n)
    if kind in ('PrintableString', 'VisibleString'):
        return ''.join(rng.choice('abcXYZ 019') for _ in range(size(rng, obj, depth)))
    if kind == 'SEQUENCE':
        out = {}
        optional = set(getattr(obj, '_root_opt', []) or [])
        for name in obj._root:
            child = obj._cont[name]
            if name in optional and (depth > 6 or rng.random() < 0.6):
                continue
            if child.TYPE == 'OPEN_TYPE':
                column = child._const_tab_id
                choices = [r for r in rows(child) if r.get(column) is not None]
                if not choices:
                    raise Skip
                row = rng.choice(choices)
                number = row.get('id', row.get('procedureCode'))
                out[obj._root[obj._root.index(child._const_tab_at[-1])]] = number
                target = row[column]
                out[name] = (target._tr._name if target._tr is not None else target.TYPE, make(rng, target, depth + 1))
            else:
                try:
                    out[name] = make(rng, child, depth + 1)
                except Skip:
                    if name not in optional:
                        raise
        return out
    if kind == 'CHOICE':
        name = rng.choice(list(obj._root) + list(obj._ext or []))
        return (name, make(rng, obj._cont[name], depth + 1))
    if kind == 'SEQUENCE OF':
        n = size(rng, obj, depth)
        if depth > 8:
            n = min(n, 1)
        return [make(rng, obj._cont, depth + 1) for _ in range(n)]
    raise Skip


def canon(obj, value):
    """The text form that s1ap-tool prints."""
    kind = obj.TYPE
    if kind == 'BIT STRING':
        v, n = value
        return ((v << (-n % 8)).to_bytes((n + 7) // 8, 'big').hex()) + '/%d' % n
    if kind == 'OCTET STRING':
        return value.hex()
    if kind in ('PrintableString', 'VisibleString'):
        return value.encode().hex()
    if kind == 'SEQUENCE':
        parts = []
        for name in obj._root:
            if name not in value:
                continue
            child = obj._cont[name]
            if child.TYPE == 'OPEN_TYPE':
                number = value[child._const_tab_at[-1]]
                column = child._const_tab_id
                row = next(r for r in rows(child) if r.get('id', r.get('procedureCode')) == number and r.get(column) is not None)
                parts.append('%s={%s}' % (name, canon(row[column], value[name][1])))
            else:
                parts.append('%s=%s' % (name, canon(child, value[name])))
        return '{%s}' % ','.join(parts)
    if kind == 'CHOICE':
        return '{%s=%s}' % (value[0], canon(obj._cont[value[0]], value[1]))
    if kind == 'SEQUENCE OF':
        return '{%s}' % ','.join(canon(obj._cont, v) for v in value)
    return str(value)


def main():
    tool, count = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 2000
    seed = int(sys.argv[3]) if len(sys.argv) > 3 else 1
    rng = random.Random(seed)
    cases, refused = [], 0
    while len(cases) < count:
        try:
            value = make(rng, TOP)
            TOP.set_val(value)
            wire = TOP.to_aper()
            TOP.from_aper(wire)
            cases.append((wire.hex(), canon(TOP, TOP.get_val())))
        except Skip:
            continue
        except Exception as error:  # pycrate rejected the random value
            refused += 1
            if refused > count * 4:
                raise SystemExit('pycrate refuses too much: %r' % error)
    out = subprocess.run(shlex.split(tool), input=''.join(c[0] + '\n' for c in cases), capture_output=True, text=True)
    lines = out.stdout.splitlines()
    failures = []
    for (wire, value), line in zip(cases, lines):
        got = line.split(' ', 2)
        if got != ['ok', wire, value]:
            what = line if got[0] != 'ok' else ('bytes' if got[1] != wire else 'value')
            failures.append((what, wire, value, line))
    print('cases %d, pycrate refused %d, answered %d, failures %d, exit %d'
          % (len(cases), refused, len(lines), len(failures), out.returncode))
    print(out.stderr[-600:])
    failures.sort(key=lambda f: len(f[1]))
    for what, wire, value, line in failures[:4]:
        print('---', what[:40], '\n wire', wire[:300], '\n want', value[:600], '\n got ', line[:900])
    sys.exit(1 if failures or len(lines) != len(cases) else 0)


if __name__ == '__main__':
    main()
