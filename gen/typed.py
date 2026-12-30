#!/usr/bin/env python3
"""Generate s1ap/typed.blood: a Blood type, decoder, encoder and text dump for every
S1AP type, from the same tables as schema.blood.

Usage: typed.py OUTPUT.blood   (needs: pip install pycrate)
"""
import re
import sys

from gen import EXT, HAS_UB, KINDS, Schema, S1AP

# Words and type names that generated identifiers must not take.
KEYWORDS = set('''as assert break catch const continue defer else enum ensures fail fails false fn for
from if impl in let linear loop match move mut namespace needs priv provide pub requires return self
static struct test trait true try type unsafe use view where while'''.split())
TAKEN = {'Error', 'Node', 'Pdu', 'Reader', 'Writer', 'Length', 'Str', 'Ctx', 'Type', 'Member', 'Vec', 'Option',
         'Result', 'Map', 'Set', 'Box', 'Eq', 'Ord', 'Show', 'Hash', 'Copy', 'Clone', 'Drop', 'Discard', 'Unknown', 'Message'}


def ident(text):
    out = re.sub(r'\W', '_', text).strip('_') or 'x'
    if out[0].isdigit():
        out = 'x' + out
    return out + '_' if out in KEYWORDS else out


def cap(text):
    out = ident(text)
    return out[0].upper() + out[1:]


# The public functions.
TOP = '''
/// A decoded S1AP-PDU. Its strings point into the input it was decoded from, or
/// into `extra`, so keep the input for as long as you use the message. A message
/// built by hand keeps every string in `extra` and has an empty input.
pub struct Message {
    pdu: @PDU
    extra: Vec<u8>
    /// The length of the input, or NOT_DECODED after a failed `decode_into`.
    input: u64
}

const NOT_DECODED: u64 = 18446744073709551615

/// An empty message for `decode_into` to fill.
pub fn Message.new() -> Message {
    Message { pdu: .Unknown { index: 0, raw: Str { off: 0, len: 0, n: 0 } }, extra: Vec.new(), input: NOT_DECODED }
}

/// Decode one S1AP-PDU, which must fill `buf`.
pub fn decode_message(buf: [u8]) -> Message fails { Error } {
    if buf.len() > 16777216 {
        fail .TooBig
    }
    let c = Ctx { data: Vec.new(), base: 0, input: buf.len(), budget: MAX_NODES }
    let r = Reader { pos: 0, end: buf.len() * 8 }
    let pdu = dec_@TOP(buf, mut r, mut c)?
    if r.end - r.pos >= 8 {
        fail .BadLength
    }
    let Ctx { data, .. } = move c
    Message { pdu, extra: data, input: buf.len() }
}

/// Like `decode_message`, reusing the lists and buffer of `m`. Storage is reused
/// where the new message has the same shape as the old one. After a failure `m`
/// holds part of a message: `encode_message` refuses it until a decode succeeds.
pub fn decode_into(buf: [u8], mut m: Message) fails { Error } {
    m.input = NOT_DECODED
    if buf.len() > 16777216 {
        fail .TooBig
    }
    let data = std.mem.replace(mut m.extra, Vec.new())
    data.clear()
    let c = Ctx { data, base: 0, input: buf.len(), budget: MAX_NODES }
    let r = Reader { pos: 0, end: buf.len() * 8 }
    let result = try into_@TOP(buf, mut r, mut c, mut m.pdu)
    let Ctx { data, .. } = move c
    m.extra = data
    result?
    if r.end - r.pos >= 8 {
        fail .BadLength
    }
    m.input = buf.len()
}

/// Encode `m` appended to `out`. `input` is what `m` was decoded from, or empty
/// for a message built by hand. Only its length is checked.
/// Extension additions skipped by the decoder are not written back.
pub fn encode_message(m: Message, input: [u8], mut out: std.bytes.Bytes) fails { Error } {
    if input.len() != m.input {
        fail .BadValue
    }
    let w = Writer { out: Vec.with_capacity(input.len() + m.extra.len() + 16), used: 0 }
    enc_@TOP(m.pdu, input, m.extra, mut w)?
    out.push_bytes(w.out.view_of())
}

/// The text form that s1ap-tool prints.
pub fn dump_message(m: Message, input: [u8], mut out: std.bytes.Bytes) fails { Error } {
    if input.len() != m.input {
        fail .BadValue
    }
    dump_@TOP(m.pdu, input, m.extra, mut out)?
}'''


def out_count(root, ext):
    """The lines that read the number of entries of a SEQUENCE OF."""
    if ext:
        return ['    let n: u64 = if r.bits(buf, 1)? == 1 { dec_long_count(buf, mut r)? } else { %s }' % root]
    return ['    let n: u64 = ' + root]


class Typed:
    def __init__(self, schema):
        self.s = schema
        self.names = {}
        used = set(TAKEN)
        for i, t in enumerate(schema.types):
            if self.kind(i) in ('SEQUENCE', 'CHOICE', 'OPEN_TYPE'):
                base = cap(schema.hints[i])
                name, n = base, 1
                while name in used:
                    n += 1
                    name = '%s_%d' % (base, n)
                used.add(name)
                self.names[i] = name
        self.words = list(schema.names)

    def kind(self, i):
        return KINDS[self.s.types[i][0]]

    def type_of(self, i):
        kind = self.kind(i)
        if kind in ('INTEGER', 'ENUMERATED'):
            return 'u64'
        if kind == 'NULL':
            return 'u8'
        if kind in ('BIT STRING', 'OCTET STRING', 'PrintableString', 'VisibleString', 'OBJECT IDENTIFIER'):
            return 'Str'
        if kind == 'SEQUENCE OF':
            return 'Vec<%s>' % self.type_of(self.s.types[i][4])
        return self.names[i]

    def members(self, i):
        _, _, _, _, first, _, total, _ = self.s.types[i]
        return [(self.words[n], t, opt) for n, t, opt in self.s.members[first:first + total]]

    def rows(self, i):
        """(key, type) of every known content of an open type."""
        _, _, _, _, first, _, total, _ = self.s.types[i]
        return [(key, self.s.rows[first + key]) for key in range(total) if self.s.rows[first + key] != 0xFFFFFFFF]

    def variant(self, target, key):
        return '%s_%d' % (cap(self.s.hints[target]), key)

    def owns(self, i):
        """Whether a value of type `i` holds a list, directly or inside."""
        if i not in self.owned:
            kind = self.kind(i)
            if kind == 'SEQUENCE OF':
                self.owned[i] = True
            elif kind in ('SEQUENCE', 'CHOICE'):
                self.owned[i] = any(self.owns(t) for _, t, _ in self.members(i))
            elif kind == 'OPEN_TYPE':
                self.owned[i] = any(self.owns(t) for _, t in self.rows(i))
            else:
                self.owned[i] = False
        return self.owned[i]

    def reuse_variant(self, variant, t, pad):
        """Set the enum `v` to `.variant(value of type t)`, reusing the old value."""
        fresh = '.%s(dec_%d(buf, mut r, mut c)?)' % (variant, t)
        if not self.owns(t):
            return [pad + 'v = ' + fresh]
        # `match` cannot change what it looks at: move the value out, and put it back before failing.
        return [pad + line for line in (
            'match move v {', '    .%s(x) => {' % variant, '        let result = try into_%d(buf, mut r, mut c, mut x)' % t,
            '        v = .%s(x)' % variant, '        result?', '    }', '    other => {', '        v = other',
            '        v = ' + fresh, '    }', '}')]

    def into_header(self, i):
        return 'fn into_%d(buf: [u8], mut r: Reader, mut c: Ctx, mut v: %s) fails { Error } {' % (i, self.type_of(i))

    def emit(self, out):
        self.owned = {}
        for i in range(len(self.s.types)):
            kind = self.kind(i)
            getattr(self, {'INTEGER': 'integer', 'ENUMERATED': 'enumerated', 'NULL': 'null', 'SEQUENCE': 'sequence',
                           'CHOICE': 'choice', 'SEQUENCE OF': 'sequence_of', 'OPEN_TYPE': 'open_type'}.get(kind, 'string'))(out, i)

    def header(self, i, buf=True):
        t = self.type_of(i)
        return ('fn dec_%d(buf: [u8], mut r: Reader, mut c: Ctx) -> %s fails { Error } {' % (i, t),
                'fn enc_%d(v: %s, input: [u8], extra: [u8], mut w: Writer) fails { Error } {' % (i, t),
                'fn dump_%d(v: %s, input: [u8], extra: [u8], mut out: std.bytes.Bytes) fails { Error } {' % (i, t))

    def integer(self, out, i):
        _, flags, lb, ub, _, _, _, _ = self.s.types[i]
        dec, enc, dump = self.header(i)
        root = 'r.constrained(buf, %d)?' % (ub - lb)
        if lb:
            root = '%d + %s' % (lb, root)
        check = 'v >= %d && v <= %d' % (lb, ub)
        assert flags & HAS_UB
        if flags & EXT:
            out += [dec, '    if r.bits(buf, 1)? == 1 { dec_ext_int(buf, mut r)? } else { %s }' % root, '}',
                    enc, '    if %s {' % check, '        w.bits(0, 1)',
                    '        w.constrained(v - %d, %d)?' % (lb, ub - lb), '    } else {', '        w.bits(1, 1)',
                    '        enc_ext_int(mut w, v)?', '    }', '}']
        else:
            out += [dec, '    ' + root, '}', enc,
                    '    if v < %d || v > %d {' % (lb, ub) if lb else '    if v > %d {' % ub, '        fail .BadValue', '    }',
                    '    w.constrained(v - %d, %d)?' % (lb, ub - lb), '}']
        out += [dump, '    out.push_u64(v)', '}']

    def enumerated(self, out, i):
        _, flags, _, _, _, root, total, _ = self.s.types[i]
        dec, enc, dump = self.header(i)
        names = [n for n, _, _ in self.members(i)]
        read = 'r.constrained(buf, %d)?' % (root - 1)
        if flags & EXT:
            out += [dec, '    if r.bits(buf, 1)? == 1 { %d + r.small(buf)? } else { %s }' % (root, read), '}',
                    enc, '    if v < %d {' % root, '        w.bits(0, 1)', '        w.constrained(v, %d)?' % (root - 1),
                    '    } else {', '        w.bits(1, 1)', '        w.small(v - %d)?' % root, '    }', '}']
        else:
            out += [dec, '    ' + read, '}', enc, '    w.constrained(v, %d)?' % (root - 1), '}']
        out.append(dump)
        out.append('    match v {')
        out += ['        %d => out.push_str("%s"),' % (n, name) for n, name in enumerate(names)]
        out += ['        _ => out.push_u64(v),', '    }', '}']

    def null(self, out, i):
        dec, enc, dump = self.header(i)
        out += [dec, '    0', '}', enc, '}', dump, '    out.push_str("0")', '}']

    def string(self, out, i):
        kind = self.kind(i)
        _, flags, lb, ub, _, _, _, _ = self.s.types[i]
        dec, enc, dump = self.header(i)
        bits = kind == 'BIT STRING'
        unit = 1 if bits else 8
        ext, bounded = flags & EXT, flags & HAS_UB
        short = bounded and ub < 65536
        fixed = lb == ub
        packed = short and ((kind == 'OCTET STRING' and fixed and ub <= 2) or (bits and fixed and ub <= 16)
                            or (kind not in ('OCTET STRING', 'BIT STRING') and fixed and ub * 8 <= 16))
        out.append(dec)
        if ext:
            out += ['    if r.bits(buf, 1)? == 1 {', '        return dec_long_str(buf, mut r, mut c, %d)?' % unit, '    }']
        if short:
            out.append('    let n: u64 = %s' % (str(lb) if fixed else '%d + r.constrained(buf, %d)?' % (lb, ub - lb)))
            if not packed:
                out.append('    r.align()' if lb > 0 else '    if n > 0 {\n        r.align()\n    }')
            out.append('    take_str(buf, mut r, mut c, n * %d, n)?' % unit)
        else:
            out.append('    dec_long_str(buf, mut r, mut c, %d)?' % unit)
        out.append('}')

        out += [enc, '    let bytes = str_bytes(v, input, extra)?', '    let n: u64 = v.n.to_u64()',
                '    if n > bytes.len() * %d {' % (8 // unit), '        fail .BadValue', '    }']
        low = 'n >= %d' % lb if lb else ''
        high = 'n <= %d' % ub if bounded else ''
        in_root = ' && '.join(x for x in (low, high) if x) or 'true'
        write_long = 'w.unbounded(bytes, 0, n, %d)' % unit
        out.append('    let in_root: bool = %s' % in_root)
        if ext:
            out += ['    w.bits(if in_root { 0 } else { 1 }, 1)']
        elif in_root != 'true':
            out += ['    if !in_root {', '        fail .BadValue', '    }']
        if short:
            if ext:
                out += ['    if !in_root {', '        ' + write_long, '        return', '    }']
            out.append('    w.constrained(n - %d, %d)?' % (lb, ub - lb))
            if not packed:
                out += ['    if n > 0 {', '        w.align()', '    }']
            out.append('    w.put_bits(bytes, 0, n * %d)' % unit)
        else:
            out.append('    ' + write_long)
        out.append('}')
        out += [dump, '    push_hex(mut out, str_bytes(v, input, extra)?)']
        if bits:
            out += ['    out.push_str("/")', '    out.push_u64(v.n.to_u64())']
        out.append('}')

    def sequence(self, out, i):
        _, flags, key_at, _, _, _, _, optional = self.s.types[i]
        name = self.names[i]
        dec, enc, dump = self.header(i)
        fields = self.members(i)
        idents = [ident(f) for f, _, _ in fields]
        assert len(set(idents)) == len(idents), idents
        assert optional <= 64
        opens = [t for _, t, _ in fields if self.kind(t) == 'OPEN_TYPE']
        # A PrivateIE's id is a CHOICE and selects no type, so its open type has no rows.
        integer_key = not opens or self.kind(fields[key_at][1]) == 'INTEGER'
        assert integer_key or not any(self.rows(t) for t in opens)
        out.append('pub struct %s {' % name)
        for f, (_, t, opt) in zip(idents, fields):
            out.append('    %s: %s' % (f, 'Option<%s>' % self.type_of(t) if opt else self.type_of(t)))
        out.append('}')

        out.append(dec)
        if flags & EXT:
            out.append('    let extended = r.bits(buf, 1)? == 1')
        if optional:
            out.append('    let present = r.bits(buf, %d)?' % optional)
        seen = 0
        for n, (f, (_, t, opt)) in enumerate(zip(idents, fields)):
            if self.kind(t) == 'OPEN_TYPE':
                call = 'open_%d(buf, mut r, mut c, %s)?' % (t, 'f%d' % key_at if integer_key else 'NONE.to_u64()')
            else:
                call = 'dec_%d(buf, mut r, mut c)?' % t
            if opt:
                seen += 1
                out += ['    let f%d: Option<%s> = if ((present >> %d) & 1) == 1 {' % (n, self.type_of(t), optional - seen),
                        '        .Some(%s)' % call, '    } else {', '        .None', '    }']
            else:
                out.append('    let f%d = %s' % (n, call))
        if flags & EXT:
            out += ['    if extended {', '        skip_additions(buf, mut r)?', '    }']
        out.append('    %s { %s }' % (name, ', '.join('%s: f%d' % (f, n) for n, f in enumerate(idents))))
        out.append('}')
        if self.owns(i):
            out.append(self.into_header(i))
            if flags & EXT:
                out.append('    let extended = r.bits(buf, 1)? == 1')
            if optional:
                out.append('    let present = r.bits(buf, %d)?' % optional)
            seen = 0
            for f, (_, t, opt) in zip(idents, fields):
                is_open = self.kind(t) == 'OPEN_TYPE'
                key = ('v.' + idents[key_at] if integer_key else 'NONE.to_u64()') if is_open else None
                fresh = 'open_%d(buf, mut r, mut c, %s)?' % (t, key) if is_open else 'dec_%d(buf, mut r, mut c)?' % t
                into = ('open_into_%d(buf, mut r, mut c, %s, mut {})' % (t, key) if is_open
                        else 'into_%d(buf, mut r, mut c, mut {})' % t)
                pad = '    '
                if opt:
                    seen += 1
                    out.append('    if ((present >> %d) & 1) == 1 {' % (optional - seen))
                    pad = '        '
                if not self.owns(t):
                    out.append(pad + 'v.%s = %s' % (f, '.Some(%s)' % fresh if opt else fresh))
                elif opt:
                    out += [pad + line for line in (
                        'match move v.%s {' % f, '    .Some(x) => {', '        let result = try ' + into.format('x'),
                        '        v.%s = .Some(x)' % f, '        result?', '    }', '    .None => {', '        v.%s = .None' % f,
                        '        v.%s = .Some(%s)' % (f, fresh), '    }', '}')]
                else:
                    out.append(pad + into.format('v.' + f) + '?')
                if opt:
                    out += ['    } else {', '        v.%s = .None' % f, '    }']
            if flags & EXT:
                out += ['    if extended {', '        skip_additions(buf, mut r)?', '    }']
            out.append('}')

        out.append(enc)
        if flags & EXT:
            out.append('    w.bits(0, 1)')
        for f, (_, t, opt) in zip(idents, fields):
            if opt:
                out.append('    w.bits(if v.%s.is_some() { 1 } else { 0 }, 1)' % f)
        if opens:
            assert not fields[key_at][2], 'the key field is optional'
        for f, (_, t, opt) in zip(idents, fields):
            if self.kind(t) == 'OPEN_TYPE':
                call = 'seal_%d(%%s, %s, input, extra, mut w)?' % (t, 'v.' + idents[key_at] if integer_key else 'NONE.to_u64()')
            else:
                call = 'enc_%d(%%s, input, extra, mut w)?' % t
            if opt:
                out += ['    match v.%s {' % f, '        .Some(x) => {', '            ' + call % 'x', '        }',
                        '        .None => (),', '    }']
            else:
                out.append('    ' + call % ('v.' + f))
        out.append('}')

        out += [dump, '    out.push_str("{")', '    let first: bool = true']
        for f, (word, t, opt) in zip(idents, fields):
            call = ['comma(mut out, mut first)', 'out.push_str("%s=")' % word, 'dump_%d(%%s, input, extra, mut out)?' % t]
            if opt:
                out += ['    match v.%s {' % f, '        .Some(x) => {'] + ['            ' + (c % 'x' if '%s' in c else c) for c in call] + [
                    '        }', '        .None => (),', '    }']
            else:
                out += ['    ' + (c % ('v.' + f) if '%s' in c else c) for c in call]
        out += ['    out.push_str("}")', '}']

    def choice(self, out, i):
        _, flags, _, _, _, root, total, _ = self.s.types[i]
        name = self.names[i]
        dec, enc, dump = self.header(i)
        alts = self.members(i)
        variants = [cap(f) for f, _, _ in alts]
        assert len(set(variants)) == len(variants) and 'Unknown' not in variants, variants
        ext = flags & EXT
        out.append('pub enum %s {' % name)
        out += ['    %s(%s)' % (v, self.type_of(t)) for v, (_, t, _) in zip(variants, alts)]
        if ext:
            out.append('    Unknown { index: u64, raw: Str }')
        out.append('}')

        out.append(dec)
        if ext:
            out += ['    if r.bits(buf, 1)? == 1 {', '        let index: u64 = %d + r.small(buf)?' % root]
            if total > root:
                for n in range(root, total):
                    out += ['        if index == %d {' % n, '            return .%s(wrapped_%d(buf, mut r, mut c)?)' % (variants[n], alts[n][1]),
                            '        }']
            out += ['        let raw = dec_raw(buf, mut r, mut c)?', '        return .Unknown { index, raw }', '    }']
        if root == 1:
            out.append('    .%s(dec_%d(buf, mut r, mut c)?)' % (variants[0], alts[0][1]))
        else:
            out.append('    let index = r.constrained(buf, %d)?' % (root - 1))
            out.append('    match index {')
            out += ['        %d => .%s(dec_%d(buf, mut r, mut c)?),' % (n, variants[n], alts[n][1]) for n in range(root - 1)]
            out.append('        _ => .%s(dec_%d(buf, mut r, mut c)?),' % (variants[root - 1], alts[root - 1][1]))
            out.append('    }')
        out.append('}')
        if self.owns(i):
            out.append(self.into_header(i))
            if ext:
                out += ['    if r.bits(buf, 1)? == 1 {', '        let index: u64 = %d + r.small(buf)?' % root]
                for n in range(root, total):
                    out += ['        if index == %d {' % n, '            v = .%s(wrapped_%d(buf, mut r, mut c)?)' % (variants[n], alts[n][1]),
                            '            return', '        }']
                out += ['        let raw = dec_raw(buf, mut r, mut c)?', '        v = .Unknown { index, raw }', '        return', '    }']
            if root == 1:
                out += self.reuse_variant(variants[0], alts[0][1], '    ')
            else:
                out.append('    let index = r.constrained(buf, %d)?' % (root - 1))
                out.append('    match index {')
                for n in range(root):
                    out.append('        %s => {' % (n if n < root - 1 else '_'))
                    out += self.reuse_variant(variants[n], alts[n][1], '            ')
                    out.append('        }')
                out.append('    }')
            out.append('}')

        out += [enc, '    match v {']
        for n, (variant, (_, t, _)) in enumerate(zip(variants, alts)):
            out.append('        .%s(x) => {' % variant)
            if n < root:
                if ext:
                    out.append('            w.bits(0, 1)')
                out += ['            w.constrained(%d, %d)?' % (n, root - 1), '            enc_%d(x, input, extra, mut w)?' % t]
            else:
                out += ['            w.bits(1, 1)', '            w.small(%d)?' % (n - root), '            let start = w.begin_open()',
                        '            enc_%d(x, input, extra, mut w)?' % t, '            w.end_open(start)']
            out.append('        }')
        if ext:
            out += ['        .Unknown { index, raw } => {', '            if index < %d {' % total, '                fail .BadValue',
                    '            }', '            w.bits(1, 1)', '            w.small(index - %d)?' % root,
                    '            enc_raw(raw, input, extra, mut w)?', '        }']
        out += ['    }', '}']

        out += [dump, '    match v {']
        for variant, (word, t, _) in zip(variants, alts):
            out += ['        .%s(x) => {' % variant, '            out.push_str("{%s=")' % word,
                    '            dump_%d(x, input, extra, mut out)?' % t, '            out.push_str("}")', '        }']
        if ext:
            out += ['        .Unknown { raw, .. } => dump_raw(raw, input, extra, mut out)?,']
        out += ['    }', '}']

    def sequence_of(self, out, i):
        _, flags, lb, ub, elem, _, _, _ = self.s.types[i]
        dec, enc, dump = self.header(i)
        ext, bounded = flags & EXT, flags & HAS_UB
        short = bounded and ub < 65536
        out.append(dec)
        root = '%d + r.constrained(buf, %d)?' % (lb, ub - lb) if short else 'dec_long_count(buf, mut r)?'
        if ext:
            out.append('    let n: u64 = if r.bits(buf, 1)? == 1 { dec_long_count(buf, mut r)? } else { %s }' % root)
        else:
            out.append('    let n: u64 = ' + root)
        out += ['    c.take(n)?', '    let out: Vec<%s> = Vec.with_capacity(n)' % self.type_of(elem),
                '    for _i in 0..n {', '        out.push(dec_%d(buf, mut r, mut c)?)' % elem, '    }', '    out', '}']
        out += [self.into_header(i)] + out_count(root, ext) + ['    c.take(n)?']
        if self.owns(elem):
            out += ['    if v.len() > n {', '        v.truncate(n)', '    }', '    let have = v.len()', '    v.reserve(n - have)',
                    '    for i in 0..have {', '        into_%d(buf, mut r, mut c, mut v[i])?' % elem, '    }',
                    '    for _i in have..n {']
        else:
            out += ['    v.clear()', '    v.reserve(n)', '    for _i in 0..n {']
        out += ['        v.push(dec_%d(buf, mut r, mut c)?)' % elem, '    }', '}']

        out += [enc, '    let n: u64 = v.len()']
        low = 'n >= %d' % lb if lb else ''
        high = 'n <= %d' % ub if bounded else ''
        in_root = ' && '.join(x for x in (low, high) if x) or 'true'
        out.append('    let in_root: bool = %s' % in_root)
        if ext:
            out.append('    w.bits(if in_root { 0 } else { 1 }, 1)')
        elif in_root != 'true':
            out += ['    if !in_root {', '        fail .BadValue', '    }']
        if short and not ext:
            out.append('    w.constrained(n - %d, %d)?' % (lb, ub - lb))
        elif short:
            out += ['    if in_root {', '        w.constrained(n - %d, %d)?' % (lb, ub - lb), '    } else {', '        enc_count(mut w, n)?', '    }']
        else:
            out.append('    enc_count(mut w, n)?')
        out += ['    for i in 0..n {', '        enc_%d(v[i], input, extra, mut w)?' % elem, '    }', '}']

        out += [dump, '    out.push_str("{")', '    for i in 0..v.len() {', '        if i > 0 {', '            out.push_str(",")', '        }',
                '        dump_%d(v[i], input, extra, mut out)?' % elem, '    }', '    out.push_str("}")', '}']

    def opener(self, out, i, rows, into):
        """open_N reads an open type's length and then its contents; open_into_N does so in place."""
        t = self.names[i]
        if into:
            out.append('fn open_into_%d(buf: [u8], mut r: Reader, mut c: Ctx, key: u64, mut v: %s) fails { Error } {' % (i, t))
        else:
            out.append('fn open_%d(buf: [u8], mut r: Reader, mut c: Ctx, key: u64) -> %s fails { Error } {' % (i, t))
        raw = '.Unknown(dec_raw(buf, mut r, mut c)?)'
        if not rows:
            out += ['    ' + raw, '}']
            return

        def body(source, reader, pad):
            if into:
                return [pad + 'body_into_%d(%s, mut %s, mut c, key, mut v)?' % (i, source, reader)]
            return [pad + 'let value = body_%d(%s, mut %s, mut c, key)?' % (i, source, reader)]

        keys = ' | '.join(str(k) for k, _ in rows)
        out += ['    let known: bool = match key {', '        %s => true,' % keys, '        _ => false,', '    }', '    if !known {']
        out += ['        v = ' + raw, '        return', '    }'] if into else ['        return ' + raw, '    }']
        out += ['    let l = r.length(buf)?', '    if !l.more {', '        if l.n == 0 {', '            fail .BadLength', '        }',
                '        if l.n * 8 > r.end - r.pos {', '            fail .Truncated', '        }',
                '        let start = r.pos', '        let inner = Reader { pos: start, end: start + l.n * 8 }']
        out += body('buf', 'inner', '        ')
        out += ['        check_used(inner, start)?', '        r.pos = start + l.n * 8', '        return' if into else '        return value', '    }',
                '    let joined = join_fragments(buf, mut r, l.n)?', '    let base = c.base', '    c.base = c.input + c.data.len()',
                '    c.data.push_bytes(joined)', '    let inner = Reader { pos: 0, end: joined.len() * 8 }']
        out += body('joined', 'inner', '    ')
        out += ['    check_used(inner, 0)?', '    c.base = base'] + ([] if into else ['    value']) + ['}']

    def open_type(self, out, i):
        name = self.names[i]
        t = name
        rows = self.rows(i)
        out.append('pub enum %s {' % name)
        out += ['    %s(%s)' % (self.variant(target, key), self.type_of(target)) for key, target in rows]
        out.append('    Unknown(Str)')
        out.append('}')

        # The contents, once the length is known.
        out.append('fn body_%d(buf: [u8], mut r: Reader, mut c: Ctx, key: u64) -> %s fails { Error } {' % (i, t))
        out.append('    match key {')
        out += ['        %d => .%s(dec_%d(buf, mut r, mut c)?),' % (key, self.variant(target, key), target) for key, target in rows]
        out += ['        _ => fail .BadValue,', '    }', '}']

        self.opener(out, i, rows, False)
        if self.owns(i):
            out.append('fn body_into_%d(buf: [u8], mut r: Reader, mut c: Ctx, key: u64, mut v: %s) fails { Error } {' % (i, t))
            out.append('    match key {')
            for key, target in rows:
                out.append('        %d => {' % key)
                out += self.reuse_variant(self.variant(target, key), target, '            ')
                out.append('        }')
            out += ['        _ => fail .BadValue,', '    }', '}']
            self.opener(out, i, rows, True)

        # Write the open type, whose variant must be the one `key` selects.
        out.append('fn seal_%d(v: %s, key: u64, input: [u8], extra: [u8], mut w: Writer) fails { Error } {' % (i, t))
        out.append('    match v {')
        for key, target in rows:
            out += ['        .%s(x) => {' % self.variant(target, key), '            if key != %d {' % key, '                fail .BadValue',
                    '            }', '            let start = w.begin_open()', '            enc_%d(x, input, extra, mut w)?' % target,
                    '            w.end_open(start)', '        }']
        out.append('        .Unknown(raw) => {')
        if rows:
            out += ['            match key {', '                %s => fail .BadValue,' % ' | '.join(str(k) for k, _ in rows),
                    '                _ => (),', '            }']
        out += ['            enc_raw(raw, input, extra, mut w)?', '        }', '    }', '}']
        out.append('fn dump_%d(v: %s, input: [u8], extra: [u8], mut out: std.bytes.Bytes) fails { Error } {' % (i, t))
        out.append('    match v {')
        for key, target in rows:
            out += ['        .%s(x) => {' % self.variant(target, key), '            out.push_str("{")',
                    '            dump_%d(x, input, extra, mut out)?' % target, '            out.push_str("}")', '        }']
        out += ['        .Unknown(raw) => dump_raw(raw, input, extra, mut out)?,', '    }', '}']


def main():
    schema = Schema()
    top = schema.add(S1AP.S1AP_PDU_Descriptions.S1AP_PDU)
    typed = Typed(schema)
    name = typed.names[top]
    out = ['namespace s1ap', '',
           '// Generated by gen/typed.py from the S1AP ASN.1 compiled into pycrate. Do not edit.', '']
    typed.emit(out)
    # A CHOICE alternative added by a later release sits in an open type.
    wrapped = sorted({alts[1] for i in range(len(schema.types)) if typed.kind(i) == 'CHOICE'
                      for alts in typed.members(i)[schema.types[i][5]:]})
    for t in wrapped:
        out += ['fn wrapped_%d(buf: [u8], mut r: Reader, mut c: Ctx) -> %s fails { Error } {' % (t, typed.type_of(t)),
                '    let l = r.length(buf)?', '    if l.more {',
                '        let joined = join_fragments(buf, mut r, l.n)?', '        let base = c.base', '        c.base = c.input + c.data.len()',
                '        c.data.push_bytes(joined)', '        let inner = Reader { pos: 0, end: joined.len() * 8 }',
                '        let value = dec_%d(joined, mut inner, mut c)?' % t, '        check_used(inner, 0)?', '        c.base = base',
                '        return value', '    }',
                '    if l.n == 0 {', '        fail .BadLength', '    }', '    if l.n * 8 > r.end - r.pos {', '        fail .Truncated', '    }',
                '    let start = r.pos', '    let inner = Reader { pos: start, end: start + l.n * 8 }',
                '    let value = dec_%d(buf, mut inner, mut c)?' % t, '    check_used(inner, start)?',
                '    r.pos = start + l.n * 8', '    value', '}']
    out += ['fn enc_count(mut w: Writer, n: u64) fails { Error } {', '    if n >= FRAGMENT {', '        fail .Unsupported', '    }',
            '    w.align()', '    if n < 128 {', '        w.bits(n, 8)', '    } else {', '        w.bits(32768 | n, 16)', '    }', '}']
    out += TOP.replace('@PDU', name).replace('@TOP', str(top)).split('\n')
    with open(sys.argv[1], 'w') as f:
        f.write('\n'.join(out) + '\n')
    print('lines %d, structs and enums %d' % (len(out), len(typed.names)))


if __name__ == '__main__':
    main()
