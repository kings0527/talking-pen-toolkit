# Workflow

## Contents

1. Establish state
2. Classify the package
3. Decide the route
4. Handle foreign stickers
5. Build and validate
6. Deploy and roll back
7. Interpret spoken prompts

## 1. Establish state

Record the mounted volume, device marker, package path, package hash if already known, installed filename, and latest physical test. Reuse prior evidence. Do not reinitialize a working volume.

For DAB-family targets, require both:

- `SYS/INI/PRODUCT.INI`
- `USER/CUSTOM`

Capture a small device fingerprint and inspect the target. A full payload hash is useful at the final artifact/deployment boundary, not during every diagnostic step.

## 2. Classify the package

| Evidence | Workflow |
|---|---|
| Header begins `deb`, source suffix DAB/DAS/DAR | Common DAB-family workflow |
| BNF version/header and `SS_Book_Code` metadata | BNF workflow |
| Unknown magic | Preserve and identify before conversion |

A suffix alone is weak evidence. Inspect the header.

## 3. Decide the route

| User behavior | Route | Target |
|---|---|---|
| Book-name sticker plus individual content stickers | ordinary | `.dar` |
| One selector, then printed content OIDs | smart | `.das` |
| Printed cover selects the package, then printed content OIDs | direct | `.das` plus cover OID |

A direct cover is still an active-book selector when content OIDs overlap with other packages.

## 4. Handle foreign stickers

Use read-code mode and capture the raw OID. Run `oid_code.py classify`. If a visible `005` from another ecosystem reports a value other than this toolchain's expected value, preserve that distinction in every report and candidate filename.

Use four separate questions:

1. Does the optical sensor decode the dot pattern?
2. What raw OID did it decode?
3. Does firmware treat that OID as content, selector, or global control?
4. Does an installed package register the same selector and map the content range?

## 5. Build and validate

Generate a local artifact with `dab_bind.py`. Require:

- expected extension;
- expected cover and book code;
- valid device token;
- valid book token;
- equal file size;
- byte equality outside documented mutable header ranges;
- preserved tail marker where present.

Run the bundled tests after changing binding logic.

## 6. Deploy and roll back

Use `dab_importer.py install --dry-run` first. For replacement, use `--force --keep-backup`. The installer writes a temporary file, binds it, validates it, and atomically renames it. Verify again from the mounted target.

Keep a report containing source/output SHA-256, destination path, mutable ranges, binding validation, and rollback path. Safely eject before physical testing.

## 7. Interpret spoken prompts

| Observation | Strongest next inference |
|---|---|
| No optical response | OID generation/sensor/print-quality issue |
| “Add file” | selector decoded; matching registered package absent |
| “Select textbook” | content OID decoded without a selected package context |
| Correct after cover/selector | package binding and active-context content mapping work |
| “Enter/exit mode” on artwork | printed OID collides with a firmware-level control code |
| Many wrong sounds after a valid selector | content index/start/range mismatch |

Treat voice text as routing evidence, then confirm with header and overlap data.
