# Security policy

blood-s1ap is experimental software for the pre-alpha Blood language, meant for lab use. It parses bytes
that may come from an untrusted network. A crash, a stall or runaway memory use on crafted input, or
input that decodes to the wrong value, is worth reporting.

## Reporting a problem

Please report it privately through GitHub: open the repository's **Security** tab and choose **Report a
vulnerability** (<https://github.com/hyavari/blood-s1ap/security/advisories/new>). Include the bytes of
a message that triggers it if you can. Please do not open a public issue for a problem that could crash
or stall a program that uses the library.

I will answer within a few days.

## Scope

- In scope: `s1ap/` and the generators in `gen/`.
- Already known, listed under Limits in the README: the decoders accept non-zero padding, integers and
  lengths written with more octets than needed, and characters outside a string's alphabet.
- Out of scope: the programs in `s1ap-tool/`, `s1ap-bench/`, `bench/` and `tests/`, and problems in Blood,
  pycrate or the other projects this one is compared with.

## Supported versions

Only the default branch. Blood has no backward compatibility before 1.0.
