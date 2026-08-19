# DAB, DAS, and DAR Routing

## Contents

1. Container roles
2. Header fields
3. Route formulas
4. Binding algorithm
5. Mutable ranges
6. Content context

## 1. Container roles

A common package begins with `deb`. Installation is a copy followed by header binding.

- DAB: portable/source package.
- DAS: smart or printed-cover package.
- DAR: ordinary/self-made package using selected content stickers.

Renaming a suffix does not perform binding.

## 2. Header fields

| Offset | Size | Meaning |
|---:|---:|---|
| `0x14C` | 4 | Printed cover OID for the direct route |
| `0x150` | 4 | Installed book/selector code |
| `0x154` | 1 | Format version |
| `0x156` | 1 | Device-token selector |
| `0x157` | 1 | Book-token selector |
| `0x159` | 4 | Device token |
| `0x175` | 4 | Book-code token |
| `0x17B` | 4 | Content start; installer rewrites it for ordinary DAR |
| `0x1AF` | 2 | Track count in the observed version-2 layout |
| `0x400` | 8 x 8 | Eight guide-audio index entries |
| `0x440` | variable | Content-code index entries |

The direct cover OID and installed selector code are independent. One file can preserve a printed cover selector while being assigned to a different standard smart slot.

## 3. Route formulas

For a three-digit slot `n`:

```text
DAS, n <= 302: book_code = 0xFECE + n
DAS, n >  302: book_code = 0xFAE6 + n
DAR:             book_code = 0xDAC0 + n
```

These are installer formulas, not a cross-brand sticker standard.

## 4. Binding algorithm

For common DAS:

1. Randomize bytes `0x156..0x178` with values `1..254`.
2. Write the slot-derived code at `0x150`.
3. Choose a book selector at `0x157`.
4. XOR the little-endian book code with `(selector ^ 0xDE)` and write four bytes at `0x175`.
5. Derive the device base from the first line of `PRODUCT.INI`.
6. Choose a device selector at `0x156` and write the four-byte device token at `0x159`.
7. For direct route, write the printed cover OID at `0x14C`.

DAR uses the corresponding ordinary binder and writes the chosen content start at `0x17B`.

A successful copy with stale tokens remains an unbound package on firmware that validates these fields.

## 5. Mutable ranges

- Smart DAS: `0x150..0x153`, `0x156..0x178`.
- Direct DAS: add `0x14C..0x14F`.
- Ordinary DAR: smart ranges plus `0x17B..0x17E`.

The index, audio payload, and tail must remain byte-identical.

## 6. Content context

The observed version-2 layout uses 8-byte index entries:

```text
<u32 absolute_offset, u32 length_minus_one>
empty = FFFFFFFF / FFFFFFFF
```

The physical content OID is `content_start + slot_index`. Multiple packages may use the same content start and the same occupied OIDs. In that case the cover or smart selector establishes the active package before content lookup.

Use `das_route_audit.py --focus SLOT` to measure overlap rather than inferring automatic selection from the term “direct.”
