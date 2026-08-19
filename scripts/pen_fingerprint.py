#!/usr/bin/env python3
"""Read-only fingerprint collector for comparing two OID talking pens on macOS.

It intentionally avoids hashing the full audio/book payload.  For BNF packages it
records file size, a small header digest, and the fields that have mattered in the
current investigation.  Small control files (for example check.bin) are hashed in
full.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any


def run(*argv: str) -> str:
    try:
        return subprocess.run(
            argv,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        ).stdout
    except OSError as exc:
        return f"ERROR: {exc}"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path, chunk: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while block := fh.read(chunk):
            h.update(block)
    return h.hexdigest()


def edge_digest(path: Path, edge: int = 65536) -> dict[str, Any]:
    size = path.stat().st_size
    with path.open("rb") as fh:
        head = fh.read(edge)
        if size > edge:
            fh.seek(max(0, size - edge))
            tail = fh.read(edge)
        else:
            tail = b""
    return {
        "size": size,
        "head_len": len(head),
        "head_sha256": sha256_bytes(head),
        "tail_len": len(tail),
        "tail_sha256": sha256_bytes(tail) if tail else None,
    }


def bnf_record(path: Path) -> dict[str, Any]:
    with path.open("rb") as fh:
        header = fh.read(0xE0)
    marker = header.find("SS_Book_Code".encode("utf-16le"))
    rec: dict[str, Any] = {
        "path": str(path),
        "relative_path": None,
        "size": path.stat().st_size,
        "header_len": len(header),
        "header_sha256": sha256_bytes(header),
        "first16_hex": header[:16].hex(),
        "ss_book_code_offset": marker if marker >= 0 else None,
        "range_count_le_u16_at_d4": int.from_bytes(header[0xD4:0xD6], "little")
        if len(header) >= 0xD6
        else None,
    }
    if len(header) >= 16:
        rec["legacy_book_code_le_u16_at_8"] = int.from_bytes(header[8:10], "little")
        rec["legacy_flags_le_u16_at_a"] = int.from_bytes(header[10:12], "little")
        rec["legacy_magic_le_u32_at_c"] = int.from_bytes(header[12:16], "little")
    return rec


def find_usb_node(volume: Path) -> dict[str, Any] | None:
    raw = run("system_profiler", "SPUSBDataType", "-json")
    # system_profiler can print transient IOKit diagnostics before otherwise
    # valid JSON.  Keep the JSON object and retain a compact note separately.
    prefix = ""
    if not raw.lstrip().startswith("{"):
        start = raw.find("{")
        if start >= 0:
            prefix, raw = raw[:start], raw[start:]
    try:
        tree = json.loads(raw)
    except json.JSONDecodeError:
        return {"parse_error": raw[:2000]}

    target = str(volume.resolve())

    def contains_mount(obj: Any) -> bool:
        if isinstance(obj, dict):
            if obj.get("mount_point") == target:
                return True
            return any(contains_mount(v) for v in obj.values())
        if isinstance(obj, list):
            return any(contains_mount(v) for v in obj)
        return False

    def walk(obj: Any) -> dict[str, Any] | None:
        if isinstance(obj, dict):
            # Search descendants first so a USB hub is not selected instead of
            # the actual pen device nested below it.
            for value in obj.values():
                found = walk(value)
                if found is not None:
                    return found
            if contains_mount(obj) and (
                "vendor_id" in obj or "product_id" in obj or "Media" in obj
            ):
                return obj
        elif isinstance(obj, list):
            for value in obj:
                found = walk(value)
                if found is not None:
                    return found
        return None

    found = walk(tree)
    if found is not None and prefix.strip():
        found = dict(found)
        found["collector_diagnostic"] = prefix.strip()[:2000]
    return found


def collect(volume: Path) -> dict[str, Any]:
    volume = volume.resolve()
    if not volume.is_dir():
        raise SystemExit(f"volume is not a directory: {volume}")

    result: dict[str, Any] = {
        "schema": "talking-pen.fingerprint.v1",
        "created_at": dt.datetime.now().astimezone().isoformat(),
        "collector": str(Path(__file__).resolve()),
        "volume": str(volume),
        "read_only_collection": True,
        "usb": find_usb_node(volume),
        "diskutil_info": run("diskutil", "info", str(volume)),
        "diskutil_list": run("diskutil", "list"),
    }

    top: list[dict[str, Any]] = []
    try:
        entries = sorted(volume.iterdir(), key=lambda p: p.name.casefold())
    except OSError as exc:
        entries = []
        result["top_level_error"] = str(exc)
    for p in entries:
        try:
            st = p.stat()
            top.append(
                {
                    "name": p.name,
                    "kind": "dir" if p.is_dir() else "file",
                    "size": st.st_size,
                    "mtime_ns": st.st_mtime_ns,
                }
            )
        except OSError as exc:
            top.append({"name": p.name, "error": str(exc)})
    result["top_level"] = top

    bnfs: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    for root, dirs, files in os.walk(volume):
        dirs[:] = [d for d in dirs if d not in {".Spotlight-V100", ".Trashes"}]
        for name in files:
            if not name.lower().endswith(".bnf") or name.startswith("._"):
                continue
            p = Path(root, name)
            try:
                rec = bnf_record(p)
                rec["relative_path"] = str(p.relative_to(volume))
                rec.pop("path", None)
                bnfs.append(rec)
            except OSError as exc:
                errors.append({"path": str(p), "error": str(exc)})
    bnfs.sort(key=lambda r: r["relative_path"].casefold())
    result["bnf"] = {
        "count": len(bnfs),
        "total_bytes": sum(r["size"] for r in bnfs),
        "records": bnfs,
    }

    controls: list[dict[str, Any]] = []
    candidates: list[Path] = []
    for rel in ("System", ".", "SYSTEM", "system", "SYS/INI"):
        base = volume / rel
        if not base.exists() or not base.is_dir():
            continue
        try:
            candidates.extend(p for p in base.iterdir() if p.is_file())
        except OSError as exc:
            errors.append({"path": str(base), "error": str(exc)})
    unique: dict[tuple[int, int], Path] = {}
    for p in candidates:
        try:
            st = p.stat()
            unique.setdefault((st.st_dev, st.st_ino), p)
        except OSError as exc:
            errors.append({"path": str(p), "error": str(exc)})
    for p in sorted(unique.values(), key=lambda x: str(x).casefold()):
        if p.name.startswith("._") or p.suffix.lower() in {
            ".bnf",
            ".mp3",
            ".wav",
        }:
            continue
        try:
            rel = str(p.relative_to(volume))
            size = p.stat().st_size
            rec: dict[str, Any] = {"relative_path": rel, "size": size}
            if size <= 16 * 1024 * 1024:
                rec["sha256"] = sha256_file(p)
            else:
                rec["edge_digest"] = edge_digest(p)
            controls.append(rec)
        except OSError as exc:
            errors.append({"path": str(p), "error": str(exc)})
    result["control_files"] = controls
    result["errors"] = errors
    return result


def value_at(obj: dict[str, Any], path: str) -> Any:
    cur: Any = obj
    for part in path.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return cur


def compare(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    fields = [
        "usb._name",
        "usb.product_id",
        "usb.vendor_id",
        "usb.bcd_device",
        "usb.serial_num",
        "usb.device_speed",
        "bnf.count",
        "bnf.total_bytes",
    ]
    summary = {
        field: {"a": value_at(a, field), "b": value_at(b, field)}
        for field in fields
        if value_at(a, field) != value_at(b, field)
    }

    def keyed(items: list[dict[str, Any]], key: str) -> dict[str, dict[str, Any]]:
        return {str(item.get(key)): item for item in items}

    ac = keyed(a.get("control_files", []), "relative_path")
    bc = keyed(b.get("control_files", []), "relative_path")
    control_diff: dict[str, Any] = {}
    for name in sorted(set(ac) | set(bc)):
        if ac.get(name) != bc.get(name):
            control_diff[name] = {"a": ac.get(name), "b": bc.get(name)}

    ar = keyed(a.get("bnf", {}).get("records", []), "relative_path")
    br = keyed(b.get("bnf", {}).get("records", []), "relative_path")
    bnf_presence = {
        "only_a": sorted(set(ar) - set(br)),
        "only_b": sorted(set(br) - set(ar)),
        "same_path_changed_header": sorted(
            name
            for name in set(ar) & set(br)
            if ar[name].get("header_sha256") != br[name].get("header_sha256")
        ),
    }
    return {
        "schema": "talking-pen.fingerprint-comparison.v1",
        "a_volume": a.get("volume"),
        "b_volume": b.get("volume"),
        "summary_differences": summary,
        "control_file_differences": control_diff,
        "bnf_differences": bnf_presence,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)

    fp = sub.add_parser("collect", help="collect a read-only pen fingerprint")
    fp.add_argument("volume", type=Path)
    fp.add_argument("-o", "--output", type=Path, required=True)

    cp = sub.add_parser("compare", help="compare two collected fingerprints")
    cp.add_argument("a", type=Path)
    cp.add_argument("b", type=Path)
    cp.add_argument("-o", "--output", type=Path)

    args = parser.parse_args()
    if args.command == "collect":
        data = collect(args.volume)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(args.output.resolve())
    else:
        data = compare(
            json.loads(args.a.read_text(encoding="utf-8")),
            json.loads(args.b.read_text(encoding="utf-8")),
        )
        encoded = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(encoded, encoding="utf-8")
            print(args.output.resolve())
        else:
            sys.stdout.write(encoded)


if __name__ == "__main__":
    main()
