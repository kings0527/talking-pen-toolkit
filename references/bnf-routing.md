# BNF Routing

## Contents

1. Separation from common DAB
2. Observed registration fields
3. Tool workflow
4. Validation boundary

## 1. Separation from common DAB

BNF is a separate container and firmware route. It does not contain the common `deb` header, textual DAB GUID block, DAB token region, or `EOID` tail. Copying fields by offset between BNF and DAB is invalid.

## 2. Observed registration fields

For the supported legacy layout, `bnf_tool.py` inspects:

- version `u16 @ 0x00`;
- 8-byte identifier at `0x02`;
- legacy book code in the final `u16` of that identifier;
- flags at `0x0A`;
- magic at `0x0C`;
- UTF-16 `SS_Book_Code` metadata near `0xB0`;
- range count near `0xD4`.

A package with unassigned sentinel fields may still be intended for an “open reading” firmware branch. Treat a header patch as an experiment with a preserved original.

## 3. Tool workflow

```bash
python3 scripts/bnf_tool.py inspect SOURCE.bnf
python3 scripts/bnf_tool.py patch-old SOURCE.bnf OUTPUT.bnf --code 0xFC3A
python3 scripts/bnf_tool.py checkbin check.bin
```

Use `checkbin` to compare index records before and after a cold boot. Let firmware rebuild its own control index; direct edits to `check.bin` are not the primary route.

## 4. Validation boundary

Registration proves that firmware scanned and indexed the file. It does not prove:

- the physical cover OID selects that record;
- the content OID generation is supported;
- the package index or audio cipher matches firmware;
- an external OID-to-resource mapping exists.

Require a physical cover and content test after registration.
