#!/usr/bin/env python3
"""Classify observed OID values without assuming sticker labels are portable.

The visible number printed on a sticker is ecosystem-local metadata.  Use a
pen's read-code mode to obtain the raw OID, then use this tool to compare it
with the routing formulas reproduced by the DAB installer.
"""

from __future__ import annotations

import argparse
import json

try:
    from .dab_binding import DAR_BASE, DAS_NEW_BASE, DAS_OLD_BASE, dar_book_code, das_book_code
except ImportError:  # direct: python3 scripts/oid_code.py
    from dab_binding import (  # type: ignore[no-redef]
        DAR_BASE,
        DAS_NEW_BASE,
        DAS_OLD_BASE,
        dar_book_code,
        das_book_code,
    )


def parse_int(value: str) -> int:
    parsed = int(value, 0)
    if not 0 <= parsed <= 0xFFFFFFFF:
        raise argparse.ArgumentTypeError("OID must fit an unsigned 32-bit integer")
    return parsed


def classify_oid(raw_oid: int, visible_label: int | None = None) -> dict:
    matches: list[dict[str, int | str]] = []

    old_label = raw_oid - DAS_OLD_BASE
    if 1 <= old_label <= 302:
        matches.append(
            {
                "route": "smart/das-old-segment",
                "label": old_label,
                "formula": "0xFECE + label (labels 001..302)",
            }
        )

    new_label = raw_oid - DAS_NEW_BASE
    if 303 <= new_label <= 999:
        matches.append(
            {
                "route": "smart/das-new-segment",
                "label": new_label,
                "formula": "0xFAE6 + label (labels 303..999)",
            }
        )

    ordinary_label = raw_oid - DAR_BASE
    if 1 <= ordinary_label <= 999:
        matches.append(
            {
                "route": "ordinary/dar",
                "label": ordinary_label,
                "formula": "0xDAC0 + label",
            }
        )

    result: dict = {
        "raw_oid": raw_oid,
        "raw_oid_hex": f"0x{raw_oid:08X}",
        "known_installer_matches": matches,
        "rule": "Treat the raw OID as authoritative; never transfer a visible sticker number across ecosystems.",
    }
    if visible_label is not None:
        if not 1 <= visible_label <= 999:
            raise ValueError("Visible sticker label must be in 001..999")
        expected = {
            "smart_das": das_book_code(visible_label),
            "ordinary_dar": dar_book_code(visible_label),
        }
        result.update(
            {
                "visible_label": f"{visible_label:03d}",
                "expected_for_this_toolchain": {
                    name: {"decimal": code, "hex": f"0x{code:04X}"}
                    for name, code in expected.items()
                },
                "exact_visible_label_matches": [
                    name for name, code in expected.items() if code == raw_oid
                ],
            }
        )
    return result


def expected_codes(label: int) -> dict:
    if not 1 <= label <= 999:
        raise ValueError("Sticker label must be in 001..999")
    smart = das_book_code(label)
    ordinary = dar_book_code(label)
    return {
        "visible_label": f"{label:03d}",
        "smart_das": {"decimal": smart, "hex": f"0x{smart:04X}"},
        "ordinary_dar": {"decimal": ordinary, "hex": f"0x{ordinary:04X}"},
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Classify raw talking-pen OID values")
    sub = parser.add_subparsers(dest="command", required=True)
    classify = sub.add_parser("classify", help="compare a read-code value with known routes")
    classify.add_argument("raw_oid", type=parse_int)
    classify.add_argument("--visible-label", type=int)
    expected = sub.add_parser("expected", help="show this toolchain's codes for a label")
    expected.add_argument("label", type=int)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result = (
            classify_oid(args.raw_oid, args.visible_label)
            if args.command == "classify"
            else expected_codes(args.label)
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except ValueError as exc:
        print(json.dumps({"status": "error", "error": str(exc)}, ensure_ascii=False, indent=2))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
