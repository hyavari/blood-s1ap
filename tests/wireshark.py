#!/usr/bin/env python3
"""Compare s1ap-tool with Wireshark, on captured or random PDUs.

Usage: wireshark.py TOOL SOURCE...   where SOURCE is a .pcapng/.pcap capture, a .tsv whose
second-to-last or any column holds a hex PDU, or random:COUNT:SEED (needs pycrate).

For each PDU it checks that Blood re-encodes the captured bytes, and that Blood and
tshark agree on the procedure codes, the IE ids in order, the UE ids and the NAS PDUs.
Set TSHARK and TEXT2PCAP if they are not on PATH.
"""
import os
import random
import shlex
import shutil
import subprocess
import sys
import tempfile
from xml.etree import ElementTree

APP = '/Applications/Wireshark.app/Contents/MacOS/'
TSHARK = os.environ.get('TSHARK') or shutil.which('tshark') or APP + 'tshark'
TEXT2PCAP = os.environ.get('TEXT2PCAP') or shutil.which('text2pcap') or APP + 'text2pcap'


def run(args, **kw):
    return subprocess.run(args, capture_output=True, text=True, check=True, **kw).stdout


def from_capture(path):
    """Every S1AP PDU of a capture, as hex."""
    import json

    def pairs(items):  # tshark repeats keys when one packet holds several PDUs
        out = {}
        for key, value in items:
            if key == 's1ap_raw':
                out.setdefault(key, []).append(value)
            else:
                out[key if key not in out else '%s#%d' % (key, len(out))] = value
        return out

    found = []

    def walk(node):
        if isinstance(node, dict):
            for key, value in node.items():
                if key == 's1ap_raw':
                    found.extend(v[0] if isinstance(v[0], str) else v[0][0] for v in value)
                else:
                    walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(json.loads(run([TSHARK, '-r', path, '-Y', 's1ap', '-T', 'jsonraw']), object_pairs_hook=pairs))
    return found


def from_tsv(path):
    out = []
    for line in open(path):
        if line.startswith('#'):
            continue
        hexes = [c for c in line.strip().split('\t')
                 if len(c) >= 8 and len(c) % 2 == 0 and all(x in '0123456789abcdef' for x in c)]
        if hexes:
            out.append(max(hexes, key=len))
    return out


def from_random(count, seed):
    from diff import TOP, Skip, make
    rng, out = random.Random(seed), []
    while len(out) < count:
        try:
            TOP.set_val(make(rng, TOP))
            wire = TOP.to_aper()
        except (Skip, Exception):
            continue
        if len(wire) < 60000:  # one SCTP packet
            out.append(wire.hex())
    return out


def parse(text):
    """The canonical text of s1ap-tool as nested lists of (name, value)."""
    pos = 0

    def value():
        nonlocal pos
        if text[pos] != '{':
            start = pos
            while pos < len(text) and text[pos] not in ',}':
                pos += 1
            return text[start:pos]
        pos += 1
        items = []
        while text[pos] != '}':
            start = pos
            while text[pos] not in '=,{}':
                pos += 1
            if text[pos] == '=':
                name = text[start:pos]
                pos += 1
            else:
                name, pos = None, start
            items.append((name, value()))
            if text[pos] == ',':
                pos += 1
        pos += 1
        return items

    return value()


# Wireshark uses one field name for a type wherever it appears.
FIELDS = ['s1ap.procedureCode', 's1ap.id', 's1ap.MME_UE_S1AP_ID', 's1ap.ENB_UE_S1AP_ID',
          's1ap.NAS_PDU', 's1ap.nAS_PDU']


def ours(text):
    got = {f: [] for f in FIELDS}
    by_id = {'0': 's1ap.MME_UE_S1AP_ID', '88': 's1ap.MME_UE_S1AP_ID', '158': 's1ap.MME_UE_S1AP_ID',
             '8': 's1ap.ENB_UE_S1AP_ID', '26': 's1ap.NAS_PDU'}

    def leaf(node):
        while isinstance(node, list) and node:
            node = node[0][1]
        return '' if node == [] else node  # an empty string prints as {}

    def walk(node):
        if not isinstance(node, list):
            return
        names = dict(node)
        for name, child in node:
            if name in ('procedureCode', 'id'):
                got['s1ap.' + name].append(child)
            renamed = {'mME-UE-S1AP-ID': 's1ap.MME_UE_S1AP_ID', 'eNB-UE-S1AP-ID': 's1ap.ENB_UE_S1AP_ID',
                       'nAS-PDU': 's1ap.nAS_PDU'}.get(name)
            if renamed:
                got[renamed].append(leaf(child))
            if name in ('value', 'extensionValue') and names.get('id') in by_id:
                got[by_id[names['id']]].append(leaf(child))
            walk(child)

    walk(parse(text))
    return got


def theirs(wires, scratch):
    dump = os.path.join(scratch, 'pdus.txt')
    pcap = os.path.join(scratch, 'pdus.pcap')
    with open(dump, 'w') as f:
        for wire in wires:
            raw = bytes.fromhex(wire)
            for at in range(0, len(raw), 16):
                f.write('%06x %s\n' % (at, ' '.join('%02x' % b for b in raw[at:at + 16])))
    run([TEXT2PCAP, '-q', '-S', '36412,36412,18', dump, pcap])
    xml = run([TSHARK, '-r', pcap, '-T', 'pdml'])
    out = []
    for packet in ElementTree.fromstring(xml).iter('packet'):
        fields = {f: [] for f in FIELDS}
        malformed = False
        for item in packet.iter():
            name = item.get('name')
            if name == 's1ap.ext_id':  # the id of an extension has its own name
                name = 's1ap.id'
            malformed |= name in ('_ws.malformed', 'malformed')
            # Wireshark adds hidden copies of some fields so that filters match them.
            if name in fields and item.get('hide') != 'yes':
                fields[name].append(item.get('show', '').replace(':', ''))
        out.append((fields, malformed))
    return out


def main():
    tool, failed = sys.argv[1], False
    for source in sys.argv[2:]:
        if source.startswith('random:'):
            wires = from_random(*map(int, source.split(':')[1:]))
        elif source.endswith('.tsv'):
            wires = from_tsv(source)
        else:
            wires = from_capture(source)
        total, wires = len(wires), list(dict.fromkeys(wires))
        lines = run(shlex.split(tool), input=''.join(w + '\n' for w in wires)).splitlines()
        with tempfile.TemporaryDirectory() as scratch:
            shark = theirs(wires, scratch)
        errors, bytes_differ, fields_differ, malformed, compared = [], [], [], 0, 0
        flagged = set()  # PDUs that differ and that Wireshark itself marks as malformed
        for wire, line, row in zip(wires, lines, shark):
            malformed += row[1]
            parts = line.split(' ', 2)
            if parts[0] != 'ok':
                errors.append((wire, line))
                continue
            if parts[1] != wire:
                bytes_differ.append((wire, parts[1]))
            mine = ours(parts[2])
            for field, want in row[0].items():
                compared += len(want)
                if mine[field] != want:
                    if row[1]:
                        flagged.add(wire)
                    else:
                        fields_differ.append((wire, field, mine[field], want))
        print('%s: %d PDUs (%d distinct), Blood errors %d, re-encoded differently %d, '
              'Wireshark malformed %d (%d of them differ), values compared %d, other fields that differ %d'
              % (os.path.basename(source), total, len(wires), len(errors), len(bytes_differ),
                 malformed, len(flagged), compared, len(fields_differ)))
        for item in (errors + bytes_differ + fields_differ)[:4]:
            print('   ', ' | '.join(str(x)[:200] for x in item))
        failed |= bool(errors or bytes_differ or fields_differ) or len(shark) != len(wires)
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
