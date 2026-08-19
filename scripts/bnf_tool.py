#!/usr/bin/env python3
"""Inspect and minimally patch Beiling/Sonix BNF registration metadata.

The tool deliberately does not touch the encrypted payload.  For an old-mode
BNF it changes only the 16-byte registration header:

    [u16 version][8-byte id, last u16 = book code][u16 flags][u32 magic]

It can also inspect check.bin and report range collisions.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import struct
from pathlib import Path


MARKER = "SS_Book_Code".encode("utf-16le")
OLD_MAGIC = b"\xff\xff\xff\x03"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def read_prefix(path: Path, size: int = 0x1000) -> bytes:
    with path.open("rb") as f:
        data = f.read(size)
    if len(data) < 0x100:
        raise ValueError(f"file is too short for a BNF header: {path}")
    return data


def bnf_info(path: Path) -> dict:
    data = read_prefix(path)
    marker_at = data.find(MARKER)
    # Layout after the UTF-16 marker is:
    #   8-byte per-book value, 4 reserved bytes, u16 range count.
    # For the observed files marker_at=0xB0 and count_offset=0xD4.
    count_offset = marker_at + len(MARKER) + 12 if marker_at >= 0 else None
    count = None
    ranges: list[dict[str, int]] = []
    if count_offset is not None and count_offset + 2 <= len(data):
        count = struct.unpack_from("<H", data, count_offset)[0]
        pos = count_offset + 2
        for _ in range(count):
            if pos + 8 > len(data):
                break
            start, end = struct.unpack_from("<II", data, pos)
            ranges.append({"start": start, "end": end})
            pos += 8

    return {
        "path": str(path.resolve()),
        "size": path.stat().st_size,
        "version": struct.unpack_from("<H", data, 0)[0],
        "id_hex": data[2:10].hex(),
        "old_book_code": struct.unpack_from("<H", data, 8)[0],
        "flags_hex": data[10:12].hex(),
        "magic_hex": data[12:16].hex(),
        "ss_book_code_offset": marker_at if marker_at >= 0 else None,
        "range_count": count,
        "ranges": ranges,
        "header_hex": data[:16].hex(" "),
    }


def differing_offsets(a: Path, b: Path) -> list[int]:
    if a.stat().st_size != b.stat().st_size:
        raise ValueError("files have different sizes")
    out: list[int] = []
    base = 0
    with a.open("rb") as fa, b.open("rb") as fb:
        while True:
            ca = fa.read(8 * 1024 * 1024)
            cb = fb.read(8 * 1024 * 1024)
            if not ca:
                break
            out.extend(base + i for i, (x, y) in enumerate(zip(ca, cb)) if x != y)
            base += len(ca)
    return out


def patch_old_mode(src: Path, dst: Path, code: int, force: bool = False) -> dict:
    if not 0 <= code <= 0xFFFF:
        raise ValueError("old-mode book code must fit in u16")

    before = bnf_info(src)
    if before["ss_book_code_offset"] is None:
        raise ValueError("SS_Book_Code marker was not found")
    if before["range_count"] != 0:
        raise ValueError("source is range-mode; refusing an old-mode header patch")
    if dst.exists() and not force:
        raise FileExistsError(f"destination exists: {dst}")

    dst.parent.mkdir(parents=True, exist_ok=True)
    with src.open("rb") as fi, dst.open("wb") as fo:
        shutil.copyfileobj(fi, fo, length=8 * 1024 * 1024)
        fo.flush()
        os.fsync(fo.fileno())

    # Keep the first six ID bytes. Assign the final u16 book code, classic
    # flags, and the classic 0x03ffffff magic used by known working old books.
    with dst.open("r+b") as f:
        f.seek(8)
        f.write(struct.pack("<H", code))
        f.write(b"\x00\x00")
        f.write(OLD_MAGIC)
        f.flush()
        os.fsync(f.fileno())

    after = bnf_info(dst)
    diffs = differing_offsets(src, dst)
    expected = [8, 9, 10, 11, 15]
    if diffs != expected:
        dst.unlink(missing_ok=True)
        raise RuntimeError(f"verification failed: offsets {diffs}, expected {expected}")
    if after["old_book_code"] != code or after["magic_hex"] != OLD_MAGIC.hex():
        dst.unlink(missing_ok=True)
        raise RuntimeError("verification failed: patched fields did not round-trip")

    result = {
        "source": before,
        "output": after,
        "book_code_decimal": code,
        "book_code_hex": f"0x{code:04X}",
        "changed_offsets_hex": [f"0x{x:02X}" for x in diffs],
        "source_sha256": sha256(src),
        "output_sha256": sha256(dst),
    }
    manifest = dst.with_suffix(dst.suffix + ".manifest.json")
    manifest.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    result["manifest"] = str(manifest.resolve())
    return result


def checkbin_info(path: Path) -> dict:
    data = path.read_bytes()
    if len(data) % 32:
        raise ValueError("check.bin size is not a multiple of 32")
    records = []
    for i in range(len(data) // 32):
        words = struct.unpack_from("<8I", data, i * 32)
        if all(x == 0xCCCCCCCC for x in words):
            continue
        records.append(
            {
                "record": i,
                "start": words[0],
                "end": words[1],
                "magic": f"0x{words[2]:08X}",
                "book_or_flags": f"0x{words[3]:08X}",
                "file_id": words[4],
            }
        )

    collisions = []
    ranges = [r for r in records if r["start"] < r["end"]]
    for i, a in enumerate(ranges):
        for b in ranges[i + 1 :]:
            if max(a["start"], b["start"]) <= min(a["end"], b["end"]):
                collisions.append(
                    {
                        "records": [a["record"], b["record"]],
                        "overlap_start": max(a["start"], b["start"]),
                        "overlap_end": min(a["end"], b["end"]),
                    }
                )
    return {
        "path": str(path.resolve()),
        "size": len(data),
        "physical_slots": len(data) // 32,
        "records": records,
        "range_collisions": collisions,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("inspect", help="inspect BNF registration metadata")
    p.add_argument("path", type=Path)
    p.add_argument("--hash", action="store_true")

    p = sub.add_parser("patch-old", help="assign an old-mode u16 book code")
    p.add_argument("source", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--code", type=lambda x: int(x, 0), required=True)
    p.add_argument("--force", action="store_true")

    p = sub.add_parser("checkbin", help="inspect 32-byte check.bin records")
    p.add_argument("path", type=Path)

    args = ap.parse_args()
    if args.command == "inspect":
        result = bnf_info(args.path)
        if args.hash:
            result["sha256"] = sha256(args.path)
    elif args.command == "patch-old":
        result = patch_old_mode(args.source, args.output, args.code, args.force)
    else:
        result = checkbin_info(args.path)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
