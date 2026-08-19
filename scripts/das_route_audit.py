#!/usr/bin/env python3
"""Read-only survey of DAS cover routes and book-local content-code overlap."""

from __future__ import annotations

import argparse
import json
import os
import struct
from collections import Counter
from pathlib import Path


HEADER_READ = 0x440
CONTENT_INDEX_START = 0x440
MAX_INDEX_BYTES = 16 * 1024 * 1024


class AuditError(RuntimeError):
    pass


def decode_title(header: bytes) -> str:
    raw = header[:200].split(b"\0", 1)[0].rstrip(b"\xff")
    return raw.decode("gb18030", errors="replace").strip()


def read_header(path: Path) -> dict:
    fd = os.open(path, os.O_RDONLY)
    try:
        header = os.pread(fd, HEADER_READ, 0)
    finally:
        os.close(fd)
    if len(header) < HEADER_READ or not header.startswith(b"deb"):
        raise AuditError(f"Not a common deb/DAS package: {path}")
    payload_start = struct.unpack_from("<I", header, 0x400)[0]
    index_bytes = payload_start - CONTENT_INDEX_START
    index_layout_valid = (
        index_bytes >= 0 and index_bytes % 8 == 0 and index_bytes <= MAX_INDEX_BYTES
    )
    return {
        "file": path.name,
        "path": str(path.resolve()),
        "size": path.stat().st_size,
        "title": decode_title(header),
        "cover_oid": struct.unpack_from("<I", header, 0x14C)[0],
        "book_code": struct.unpack_from("<I", header, 0x150)[0],
        "version": header[0x154],
        "content_start": struct.unpack_from("<I", header, 0x17B)[0],
        "track_count": struct.unpack_from("<H", header, 0x1AF)[0],
        "payload_start": payload_start,
        "content_slots": index_bytes // 8 if index_layout_valid else None,
        "index_layout_valid": index_layout_valid,
    }


def occupied_codes(row: dict) -> set[int]:
    if not row["index_layout_valid"]:
        raise AuditError(f"Unsupported index layout: {row['file']}")
    byte_count = row["payload_start"] - CONTENT_INDEX_START
    path = Path(row["path"])
    fd = os.open(path, os.O_RDONLY)
    try:
        table = os.pread(fd, byte_count, CONTENT_INDEX_START)
    finally:
        os.close(fd)
    if len(table) != byte_count:
        raise AuditError(f"Short index read: {path}")
    start = row["content_start"]
    result: set[int] = set()
    for slot in range(byte_count // 8):
        offset, length_minus_one = struct.unpack_from("<II", table, slot * 8)
        if (offset, length_minus_one) != (0xFFFFFFFF, 0xFFFFFFFF):
            result.add(start + slot)
    return result


def resolve_custom(target: Path) -> Path:
    target = target.expanduser().resolve()
    direct = target / "USER" / "CUSTOM"
    if direct.is_dir():
        return direct
    if target.name.casefold() == "custom" and target.is_dir():
        return target
    raise AuditError(f"Expected TARGET/USER/CUSTOM or a CUSTOM directory: {target}")


def normalize_focus(value: str) -> str:
    if value.isdigit():
        return f"{int(value):03d}.das"
    return value


def audit_routes(target: Path, focus: str | None = None) -> dict:
    custom = resolve_custom(target)
    rows: list[dict] = []
    errors: list[dict[str, str]] = []
    for path in sorted(custom.glob("[0-9][0-9][0-9].[dD][aA][sS]")):
        try:
            rows.append(read_header(path))
        except (OSError, AuditError) as exc:
            errors.append({"file": path.name, "error": str(exc)})

    frequencies = Counter(row["content_start"] for row in rows)
    report: dict = {
        "target": str(target.expanduser().resolve()),
        "read_only": True,
        "das_count": len(rows),
        "errors": errors,
        "content_start_frequencies": [
            {"content_start": code, "count": count}
            for code, count in sorted(frequencies.items(), key=lambda item: (-item[1], item[0]))
        ],
        "headers": rows,
    }
    if focus is None:
        return report

    focus_name = normalize_focus(focus)
    selected = next((row for row in rows if row["file"].casefold() == focus_name.casefold()), None)
    if selected is None:
        raise AuditError(f"Focus DAS is missing: {focus_name}")
    selected_codes = occupied_codes(selected)
    intersections: list[dict] = []
    for row in rows:
        if row is selected or row["content_start"] != selected["content_start"]:
            continue
        try:
            other_codes = occupied_codes(row)
        except AuditError as exc:
            intersections.append({"file": row["file"], "error": str(exc)})
            continue
        shared = selected_codes & other_codes
        intersections.append(
            {
                "file": row["file"],
                "shared_occupied_codes": len(shared),
                "focus_occupied_codes": len(selected_codes),
                "focus_overlap_fraction": (
                    round(len(shared) / len(selected_codes), 6) if selected_codes else 0.0
                ),
                "first_shared_codes": sorted(shared)[:20],
            }
        )
    report["focus"] = {
        **selected,
        "occupied_codes": len(selected_codes),
        "intersections": sorted(
            intersections,
            key=lambda row: (-int(row.get("shared_occupied_codes", -1)), row["file"]),
        ),
        "routing_inference": (
            "Shared occupied content OIDs require an active-book selector; a content OID alone "
            "does not identify the package when overlap is nonzero."
        ),
    }
    return report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Audit DAS routing without writing the device")
    parser.add_argument("--target", type=Path, required=True)
    parser.add_argument("--focus", help="three-digit slot or DAS filename")
    parser.add_argument("--output", type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result = audit_routes(args.target, args.focus)
        rendered = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
        if args.output:
            args.output.expanduser().resolve().write_text(rendered, encoding="utf-8")
        print(rendered, end="")
        return 0
    except (OSError, AuditError) as exc:
        print(json.dumps({"status": "error", "error": str(exc)}, ensure_ascii=False, indent=2))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
