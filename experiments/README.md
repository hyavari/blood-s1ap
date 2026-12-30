# Decode experiments

Typed decoder, nanoseconds per message on an Apple M2, against the commit 5d1e4ad. Each was measured on its own and none is applied.

## 1. Do not copy the input (`e1-no-copy.patch`)

| Message | before | after |
|---|---|---|
| DownlinkNASTransport | 167 | 158 |
| InitialContextSetupRequest | 450 | 414 |
| S1SetupResponse | 206 | 185 |
| HandoverRequest | 552 | 536 |
| UEContextReleaseCommand | 112 | 94 |
| InitialUEMessage | 200 | 197 |

Worth 2 to 16%. The patch is not ready to merge: `encode_message` and `dump_message` take the input again and join the two buffers, which makes encoding slower.

## 2. Reuse the IE list and string buffer (`e2-reuse.patch`)

The same hand-written decode path, run with fresh and with reused storage.

| Message | fresh | reused |
|---|---|---|
| DownlinkNASTransport | 157 | 111 |
| InitialUEMessage | 170 | 146 |

Worth 15 to 29% on these two. Both have one flat list. Messages with nested lists were not tried. Run with `s1ap-bench decode 300000 HEX downlink` (or `initial`).

## 3. No overflow checks while decoding (`e3-wrap.py`)

| Message | before | after |
|---|---|---|
| DownlinkNASTransport | 170 | 166 |
| InitialContextSetupRequest | 451 | 424 |
| S1SetupResponse | 204 | 194 |
| HandoverRequest | 529 | 498 |
| UEContextReleaseCommand | 109 | 105 |
| InitialUEMessage | 199 | 186 |

Worth 2 to 7%. Keep the checks: the input is untrusted. Bounds checks were on in both.
