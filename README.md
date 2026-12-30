# blood-s1ap

An experimental S1AP (3GPP TS 36.413) decoder and encoder in [Blood](https://github.com/anomalyco/blood), using aligned PER (ITU-T X.691).

## Layout

- `gen/gen.py` turns the S1AP ASN.1 bundled with [pycrate](https://github.com/pycrate-org/pycrate) into tables (`s1ap/schema.blood`).
- `s1ap/codec.blood` walks those tables: `s1ap.decode` builds a tree of nodes and `s1ap.encode` writes it back.
- `gen/typed.py` generates `s1ap/typed.blood`, a Blood struct or enum for every S1AP type with its own decoder, encoder and text dump: `s1ap.decode_message`, `s1ap.decode_into` and `s1ap.encode_message`. `s1ap/runtime.blood` is its hand-written part.
- `s1ap-tool` reads hex PDUs on stdin and prints the re-encoded bytes and the decoded value.
- `s1ap/codec_tests.blood` has the unit tests (`blood test s1ap`).

## Test

`s1ap/typed.blood` is generated and not in git, so run `gen/typed.py` before building.

```sh
python3 -m venv .venv && .venv/bin/pip install pycrate
.venv/bin/python gen/gen.py s1ap/schema.blood
.venv/bin/python gen/typed.py s1ap/typed.blood
blood build s1ap-tool -o /tmp/s1ap-tool
.venv/bin/python tests/diff.py /tmp/s1ap-tool 2000 1   # against pycrate
.venv/bin/python tests/fuzz.py /tmp/s1ap-tool 1 300    # damaged input
```

Give the scripts `"/tmp/s1ap-tool typed"` as the tool to test the typed codec. The tests are slow because pycrate builds the random messages.

## Wireshark comparison

```sh
.venv/bin/python tests/wireshark.py /tmp/s1ap-tool capture.pcapng random:2000:7
```

It compares procedure codes, IE ids, UE ids and NAS PDUs, and checks that Blood re-encodes the same bytes. Against TShark 4.6.0, 285 distinct PDUs from Open5GS lab captures (the `srsenb`, `testattach` and `volte` files in Open5GS `docs/assets/pcapng`, and `tests/fixtures/captured.tsv` of oxirush-s1ap) agreed on all 2,106 values. On random PDUs the only differences were in messages Wireshark marked as malformed.

## Reusing a message

Strings in a decoded message point into the input, so keep the input while you use the message and pass it to `encode_message`:

```blood
let message = s1ap.Message.new()
for input in inputs {
    s1ap.decode_into(input, mut message)?
    s1ap.encode_message(message, input, mut out)?
}
```

`encode_message` and `dump_message` only check the input's length, so passing a different input of the same length gives wrong bytes without an error.

`decode_into` reuses the previous message's lists where the new one has the same shape. After a failed decode, `encode_message` and `dump_message` refuse the message.

## Benchmark

Nanoseconds per call on an Apple M2, one thread, median of 7 rounds, against [oxirush-s1ap](https://github.com/linouxis9/oxirush-s1ap) at `78ed684`. Both decode every IE. The PDUs are oxirush-s1ap's own benchmark set. "reuse" is `decode_into` with the same message decoded again and again, which is its best case.

| PDU | octets | decode tree | decode typed | decode reuse | decode oxirush | encode tree | encode typed | encode oxirush |
|---|---|---|---|---|---|---|---|---|
| DownlinkNASTransport | 73 | 152 | 162 | 64 | 49 | 199 | 81 | 82 |
| InitialContextSetupRequest | 197 | 421 | 416 | 187 | 150 | 565 | 225 | 147 |
| S1SetupResponse | 45 | 196 | 190 | 76 | 175 | 258 | 118 | 95 |
| HandoverRequest | 146 | 483 | 522 | 218 | 164 | 644 | 255 | 165 |
| UEContextReleaseCommand | 21 | 135 | 94 | 58 | 50 | 184 | 77 | 77 |
| InitialUEMessage | 48 | 234 | 219 | 97 | 68 | 320 | 124 | 101 |

With the six PDUs taking turns in one message, decoding took 267 ns per message against 283 with a fresh one each time: the shape changes every time, so there is little to reuse.

The oxirush-s1ap column is a fresh decode that borrows from the input.

What moved the numbers, measured one change at a time: not allocating (reusing a message) helped most, not copying the input helped a few percent and made encoding slower, and turning off overflow checks gained 2 to 7%, so they stay on.

```sh
blood build s1ap-bench --release -o /tmp/s1ap-bench
.venv/bin/python bench/run.py /tmp/s1ap-bench /path/to/oxirush-s1ap/benches/target/release/compare
```

## Limits

- The schema comes from pycrate's copy of the ASN.1. The Wireshark comparison covers only the values listed above.
- There is no helper API for building a message or for finding an IE by id.
- The tree decoder stops at 1,048,576 nodes. The typed decoder counts only list entries, so it accepts some very large messages the tree decoder refuses.
- Extension additions unknown to the schema are skipped and not written back.
- Negative integers are not supported.
- Damaged input is only checked for crashes, not for whether it should have been rejected.
- Both decoders are lenient in three ways: a length or integer written with more octets than needed (up to 8 for an integer outside its root), non-zero padding bits, and characters outside the PrintableString or VisibleString alphabet. Such input is accepted, and re-encoding it can give different bytes.

## Licence and credits

MIT, see `LICENSE`.

- The PDUs in `bench/pdus.tsv` come from [oxirush-s1ap](https://github.com/linouxis9/oxirush-s1ap) by Valentin D'Emmanuele, under Apache-2.0 (`bench/LICENSE-oxirush-s1ap`).
- `s1ap/schema.blood` is generated from the 3GPP TS 36.413 ASN.1 as compiled into [pycrate](https://github.com/pycrate-org/pycrate).
