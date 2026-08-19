# Verified Findings and Evidence Boundaries

## Contents

1. Reproduced installer behavior
2. Direct-cover behavior
3. Client profile caveat
4. Empirical controls
5. Claims that need a fresh device test

## 1. Reproduced installer behavior

The primary Android reference is Xiaodaren/XDR QPen 1.2.7 (`cn.deepcs.java.android.maiya.phone`). Independent implementations in that Android client and a desktop common library perform the same common-DAB header bind: slot-derived code, encrypted book token, and device-derived token. The bundled code reproduces this behavior and validates both tokens.

## 2. Direct-cover behavior

A desktop conversion utility reads and writes a 4-byte cover OID at `0x14C` for version-2 `deb3` packages. It changes only this field after copying the package. The content start at `0x17B` is separate.

## 3. Client profile caveat

One observed device profile takes a client state that sets the decrypt/bind flag to zero, producing a byte-for-byte copy instead of the normal header bind. The bundled installer intentionally performs the binder after copying, independent of that profile gate.

Do not generalize “the app always binds” or “the app only copies” without checking the profile branch.

## 4. Empirical controls

Six working DAS controls validated both token formulas. A failed package with only `0x150` changed retained stale device and book tokens and was ignored until the complete bind was applied.

Content overlap was also observed directly: multiple installed DAS files used the same content start and shared occupied OIDs. This is why the toolkit includes a read-only overlap audit.

## 5. Claims that need a fresh device test

The following remain device/firmware specific:

- whether an arbitrary nonstandard book code is accepted;
- whether two packages may safely share a printed cover OID;
- whether active-book state persists across reboot;
- whether a foreign OID is handled as selector, content, or control;
- whether a BNF registration record reaches playable audio.

Label experimental candidates clearly and preserve rollback.
