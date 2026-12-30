# blood-s1ap

An experimental S1AP (3GPP TS 36.413) decoder and encoder in [Blood](https://github.com/anomalyco/blood), using aligned PER (ITU-T X.691).

## Layout

- `gen/gen.py` turns the S1AP ASN.1 bundled with [pycrate](https://github.com/pycrate-org/pycrate) into tables (`s1ap/schema.blood`).
- `s1ap/codec.blood` walks those tables: `s1ap.decode` builds a tree of nodes and `s1ap.encode` writes it back.
- `gen/typed.py` generates `s1ap/typed.blood`, a Blood struct or enum for every S1AP type with its own decoder, encoder and text dump: `s1ap.decode_message` and `s1ap.encode_message`. `s1ap/runtime.blood` is its hand-written part.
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

## Benchmark

Nanoseconds per call on an Apple M2, one thread, median of 7 rounds, against [oxirush-s1ap](https://github.com/linouxis9/oxirush-s1ap) at `78ed684`. Both decode every IE. The PDUs are oxirush-s1ap's own benchmark set.

| PDU | octets | decode tree | decode typed | decode oxirush | encode tree | encode typed | encode oxirush |
|---|---|---|---|---|---|---|---|
| DownlinkNASTransport | 73 | 148 | 167 | 49 | 193 | 77 | 81 |
| InitialContextSetupRequest | 197 | 417 | 444 | 146 | 554 | 214 | 146 |
| S1SetupResponse | 45 | 196 | 203 | 171 | 256 | 96 | 94 |
| HandoverRequest | 146 | 481 | 529 | 161 | 633 | 244 | 165 |
| UEContextReleaseCommand | 21 | 135 | 108 | 51 | 181 | 73 | 77 |
| InitialUEMessage | 48 | 236 | 199 | 69 | 314 | 116 | 101 |

Typed encoding is close to oxirush-s1ap. Typed decoding is not: it copies the input and allocates its lists, where oxirush-s1ap borrows from the input.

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
