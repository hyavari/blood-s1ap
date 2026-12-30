#!/usr/bin/env python3
"""Turn pycrate's compiled S1AP ASN.1 into the schema tables of s1ap/schema.blood.

Usage: gen.py OUTPUT.blood   (needs: pip install pycrate)
"""
import sys

from pycrate_asn1dir import S1AP

KINDS = ['NULL', 'INTEGER', 'ENUMERATED', 'BIT STRING', 'OCTET STRING', 'PrintableString',
         'VisibleString', 'OBJECT IDENTIFIER', 'SEQUENCE', 'CHOICE', 'SEQUENCE OF', 'OPEN_TYPE']
KIND = {name: i for i, name in enumerate(KINDS)}
EXT, HAS_UB = 1, 2
NONE = 0xFFFFFFFF


def bounds(constraint):
    """(lower, upper or None, extensible) of a value or size constraint."""
    if constraint is None:
        return 0, None, False
    lows, highs = [], []
    for item in constraint.root:
        if isinstance(item, int):
            lows.append(item)
            highs.append(item)
        else:
            lows.append(item.lb)
            highs.append(item.ub)
    upper = None if any(h is None for h in highs) else max(highs)
    return min(lows), upper, constraint.ext is not None


def asn_name(obj):
    if obj._tr is not None:
        return obj._tr._name
    ref = obj._typeref
    if ref is not None and isinstance(getattr(ref, 'called', None), tuple):
        return ref.called[-1]
    return {'_item_': 'Item'}.get(obj._name, obj._name)


def table_rows(obj):
    table = obj._const_tab
    if table is None:
        return []
    value = table._val
    return list(value.root) + list(value.ext or [])


class Schema:
    def __init__(self):
        self.types = []    # [kind, flags, lb, ub, first, root, total, optional]
        self.members = []  # (name, type, optional)
        self.rows = []     # an open type's types, indexed by procedure code or IE id
        self.names = {}
        self.hints = {}    # type index -> its ASN.1 name, for typed.py
        self.memo = {}

    def name(self, text):
        return self.names.setdefault(text, len(self.names))

    def add(self, obj):
        """Index of the type `obj`, shared between structurally equal types."""
        kind = obj.TYPE
        lb, ub, ext, flags = 0, None, False, 0
        members, rows, root, element = [], [], 0, None
        if kind == 'INTEGER':
            lb, ub, ext = bounds(getattr(obj, '_const_val', None))
            assert lb >= 0, (obj._name, lb)
        elif kind in ('BIT STRING', 'OCTET STRING', 'PrintableString', 'VisibleString'):
            lb, ub, ext = bounds(getattr(obj, '_const_sz', None))
        elif kind == 'ENUMERATED':
            extension = list(obj._ext or [])
            members = [(self.name(n), 0, 0) for n in list(obj._root) + extension]
            root, ext = len(obj._root), obj._ext is not None
        elif kind in ('SEQUENCE', 'CHOICE'):
            extension = list(obj._ext or [])
            assert kind == 'CHOICE' or not extension, ('extension additions', obj._name)
            names = list(obj._root) + extension
            optional = set(getattr(obj, '_root_opt', []) or [])
            for field in names:
                child = obj._cont[field]
                if child.TYPE == 'OPEN_TYPE':
                    index = self.add_open(child)
                else:
                    index = self.add(child)
                members.append((self.name(field), index, int(field in optional)))
            root, ext = len(obj._root), obj._ext is not None
        elif kind == 'SEQUENCE OF':
            lb, ub, ext = bounds(getattr(obj, '_const_sz', None))
            element = self.add(obj._cont)
        else:
            assert kind in ('NULL', 'OBJECT IDENTIFIER'), (obj._name, kind)
        if kind == 'SEQUENCE':
            # lb holds the position of the field that selects the open type fields.
            keys = {names.index(obj._cont[n]._const_tab_at[-1]) for n in names if obj._cont[n].TYPE == 'OPEN_TYPE'}
            assert len(keys) <= 1, (obj._name, keys)
            lb = keys.pop() if keys else 0
        flags = (EXT if ext else 0) | (HAS_UB if ub is not None else 0)
        key = (kind, flags, lb, ub or 0, tuple(members), root, element)
        index = self.intern(key, members, rows)
        self.hints.setdefault(index, asn_name(obj))
        return index

    def add_open(self, obj):
        column = obj._const_tab_id
        rows = []
        for row in table_rows(obj):
            target = row.get(column)
            if target is None:
                continue
            number = row.get('id', row.get('procedureCode'))
            rows.append((number, self.add(target)))
        rows.sort()
        key = ('OPEN_TYPE', 0, 0, 0, tuple(rows), 0, None)
        index = self.intern(key, [], rows)
        self.hints.setdefault(index, asn_name(obj))
        return index

    def intern(self, key, members, rows):
        if key in self.memo:
            return self.memo[key]
        kind, flags, lb, ub, _, root, element = key
        if kind == 'SEQUENCE OF':
            first, total = element, 0
        elif kind == 'OPEN_TYPE':
            by_key = {}
            for number, index in rows:
                by_key.setdefault(number, index)
            first, total = len(self.rows), max(by_key, default=-1) + 1
            self.rows.extend(by_key.get(number, NONE) for number in range(total))
        else:
            first, total = len(self.members), len(members)
            self.members.extend(members)
        self.types.append([KIND[kind], flags, lb, ub, first, root, total, sum(m[2] for m in members)])
        self.memo[key] = len(self.types) - 1
        return self.memo[key]


def array(out, name, typ, values):
    out.append(f'pub const {name}: [{typ}; {len(values)}] = [')
    for i in range(0, len(values), 16):
        out.append('    ' + ', '.join(str(v) for v in values[i:i + 16]) + ',')
    out.append(']')


def main():
    schema = Schema()
    top = schema.add(S1AP.S1AP_PDU_Descriptions.S1AP_PDU)
    out = ['namespace s1ap', '',
           '// Generated by gen/gen.py from the S1AP ASN.1 compiled into pycrate. Do not edit.', '',
           f'pub const TOP: u32 = {top}']
    for i, kind in enumerate(KINDS):
        out.append(f'pub const K_{kind.upper().replace(" ", "_")}: u8 = {i}')
    columns = list(zip(*schema.types))
    for name, typ, column in zip(['T_KIND', 'T_FLAGS', 'T_LB', 'T_UB', 'T_FIRST', 'T_ROOT', 'T_TOTAL', 'T_OPT'],
                                 ['u8', 'u8', 'u64', 'u64', 'u32', 'u32', 'u32', 'u32'], columns):
        array(out, name, typ, column)
    for name, typ, column in zip(['M_NAME', 'M_TYPE', 'M_OPT'], ['u32', 'u32', 'u8'], zip(*schema.members)):
        array(out, name, typ, column)
    array(out, 'R_TYPE', 'u32', schema.rows)
    array(out, 'NAMES', 'str', ['"%s"' % n for n in schema.names])
    with open(sys.argv[1], 'w') as f:
        f.write('\n'.join(out) + '\n')
    print(f'types {len(schema.types)} members {len(schema.members)} rows {len(schema.rows)} names {len(schema.names)}')


if __name__ == '__main__':
    main()
