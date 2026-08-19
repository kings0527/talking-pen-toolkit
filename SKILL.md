---
name: talking-pen-toolkit
description: Diagnose, bind, convert, install, and verify Xiaodaren/XDR QPen packages and removable-storage layouts by reproducing the Maiya Android client workflow. Use for DAB, DAS, DAR, or BNF files; PRODUCT.INI and USER/CUSTOM devices; cover/book/content OID routing; device and book tokens; direct, smart, or ordinary installation modes; Xiaodaren share-code downloads; cross-brand sticker checks; missing-file or select-textbook prompts; and read-only route or content-code overlap audits.
---

# Xiaodaren Talking Pen Toolkit

Treat the Xiaodaren/XDR QPen Android 1.2.7 client as the primary implementation reference. Operate on evidence from the mounted device and package, keep the source package immutable, separate optical OID compatibility from logical routing, and validate every device write. Treat other brands as comparison data unless their raw OID and container semantics are independently verified.

## Load the relevant reference

- Read [workflow.md](references/workflow.md) for the end-to-end decision tree and deployment gates.
- Read [dab-routing.md](references/dab-routing.md) for DAB/DAS/DAR offsets, route formulas, binding tokens, and content context.
- Read [bnf-routing.md](references/bnf-routing.md) for BNF inspection and registration limits.
- Read [cross-brand-oid.md](references/cross-brand-oid.md) whenever a sticker or book comes from another ecosystem.
- Read [verified-findings.md](references/verified-findings.md) before changing an algorithm or interpreting an apparent client bug.
- Read [share-code-roadmap.md](references/share-code-roadmap.md) when implementing Xiaodaren share-code resolution or one-command download and install.

## Follow the safe workflow

1. Identify the active mounted volume and package; preserve previously confirmed paths and results.
2. Fingerprint and inspect before writing. Prefer small header reads over full-package scans.
3. Classify the container and route:
   - ordinary/self-made content -> DAR;
   - smart content selected by a book-name code -> DAS;
   - printed-cover selector plus smart content -> direct DAS;
   - BNF -> independent BNF workflow.
4. For a sticker from another ecosystem, obtain its raw value in read-code mode. Treat the printed label as descriptive text, not as an OID.
5. Generate a local candidate first. Verify its binding, immutable payload, size, and tail marker.
6. Run an installation dry run. Back up or retain a rollback copy when replacing a working slot.
7. Install with temporary-file plus atomic rename semantics, then verify from the target volume.
8. Report the exact artifact, SHA-256, mutated ranges, target path, validation result, and rollback path.

## Use the bundled tools

Run commands from this skill directory.

### Inspect a mounted DAB-family target

```bash
python3 scripts/dab_importer.py inspect \
  --target /Volumes/TARGET \
  --source /path/to/book.dab
```

### Generate a bound artifact without touching the device

```bash
python3 scripts/dab_bind.py /path/to/book.dab /tmp/340.das \
  --slot 340 \
  --route direct \
  --cover-code 64570 \
  --product-ini /Volumes/TARGET/SYS/INI/PRODUCT.INI \
  --report /tmp/340-bind.json
```

Use `--route smart` for DAS with an external selector and `--route ordinary --content-number N` for DAR.

### Preview, install, and verify

```bash
python3 scripts/dab_importer.py install /path/to/book.dab \
  --target /Volumes/TARGET \
  --route direct \
  --slot 340 \
  --cover-code 64570 \
  --dry-run

python3 scripts/dab_importer.py install /path/to/book.dab \
  --target /Volumes/TARGET \
  --route direct \
  --slot 340 \
  --cover-code 64570 \
  --force --keep-backup --progress

python3 scripts/dab_importer.py verify /path/to/book.dab \
  --target /Volumes/TARGET \
  --route direct --ext das --slot 340 --cover-code 64570
```

Preview cleanup before applying it:

```bash
python3 scripts/dab_importer.py cleanup --target /Volumes/TARGET
python3 scripts/dab_importer.py cleanup --target /Volumes/TARGET --apply
```

### Check a foreign sticker value

```bash
python3 scripts/oid_code.py expected 5
python3 scripts/oid_code.py classify RAW_OID --visible-label 5
```

A response from the pen proves only that its optical decoder recognized a pattern. Proceed with a numeric binding only when the reported raw OID matches the intended route.

### Prove whether content requires an active-book entry

```bash
python3 scripts/das_route_audit.py \
  --target /Volumes/TARGET \
  --focus 340 \
  --output /tmp/route-audit.json
```

Nonzero occupied-code overlap means a content OID is ambiguous across packages. Keep or duplicate the entry selector instead of presenting a header-only change as automatic book selection.

### Inspect or patch BNF registration metadata

```bash
python3 scripts/bnf_tool.py inspect /path/to/book.bnf
python3 scripts/bnf_tool.py patch-old /path/to/book.bnf /tmp/book-patched.bnf \
  --code 0xFC3A
python3 scripts/bnf_tool.py checkbin /path/to/check.bin
```

Treat BNF registration and physical OID playback as separate validation gates.

### Capture a device fingerprint

```bash
python3 scripts/pen_fingerprint.py collect /Volumes/TARGET --output /tmp/target.json
```

Compare fingerprints before transferring conclusions between devices.

## Enforce these decision rules

- Preserve a working package while investigating a new entry method.
- Never infer a raw OID from a printed sticker number across brands.
- Never treat a file rename as a route conversion.
- Never equate successful package registration with successful physical OID playback.
- Never claim an install succeeded from copy completion alone; validate both tokens and bytes outside documented mutable ranges.
- Distinguish a firmware control-code collision from an audio-index error. An “enter/exit mode” prompt indicates the global control layer; widespread wrong audio after a valid entry indicates index or content mapping.
- Keep BNF and common `deb` containers on separate workflows unless a verified converter supplies both index and routing semantics.

## Validate this skill

```bash
python3 -m unittest discover -s tests -v
python3 /path/to/skill-creator/scripts/quick_validate.py .
```
