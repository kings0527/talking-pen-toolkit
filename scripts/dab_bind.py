#!/usr/bin/env python3
"""Create a device-bound DAS/DAR artifact from a common DAB package."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from pathlib import Path

try:
    from .dab_binding import BindingError, apply_binding, mutable_ranges
    from .dab_importer import (
        ToolError,
        files_equal_except_ranges,
        installation_profile,
        read_source_info,
        sha256_file,
    )
except ImportError:  # direct: python3 scripts/dab_bind.py
    from dab_binding import BindingError, apply_binding, mutable_ranges  # type: ignore
    from dab_importer import (  # type: ignore
        ToolError,
        files_equal_except_ranges,
        installation_profile,
        read_source_info,
        sha256_file,
    )


COPY_CHUNK = 4 * 1024 * 1024


def first_product_line(path: Path) -> str:
    raw = path.expanduser().read_bytes()
    for encoding in ("utf-8", "gb18030", "latin1"):
        try:
            lines = [line.strip() for line in raw.decode(encoding).splitlines() if line.strip()]
            if lines:
                return lines[0]
        except UnicodeDecodeError:
            continue
    raise ToolError(f"PRODUCT.INI has no binding line: {path}")


def copy_and_bind(
    source: Path,
    output: Path,
    *,
    slot: int,
    device_id: str,
    route: str = "auto",
    cover_code: int | None = None,
    content_number: int | None = None,
    force: bool = False,
) -> dict:
    source = source.expanduser().resolve()
    output = output.expanduser().resolve()
    source_info = read_source_info(source, include_hash=False)
    profile = installation_profile(
        source,
        source_info,
        route=route,
        cover_code=cover_code,
        content_number=content_number,
    )
    expected_suffix = "." + profile["extension"]
    if output.suffix.lower() != expected_suffix:
        raise ToolError(f"Route {profile['route']} output name must end with {expected_suffix}")
    if output.exists() and not force:
        raise ToolError(f"Output is occupied; pass --force: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.name}.{os.getpid()}.tmp")
    started = time.monotonic()
    written = 0
    try:
        temporary.unlink(missing_ok=True)
        with source.open("rb") as src, temporary.open("xb") as dst:
            while chunk := src.read(COPY_CHUNK):
                dst.write(chunk)
                written += len(chunk)
            dst.flush()
            os.fsync(dst.fileno())
        if written != source.stat().st_size:
            raise ToolError(f"Short copy: expected {source.stat().st_size}, wrote {written}")

        binding_write = apply_binding(
            temporary,
            slot=slot,
            device_id=device_id,
            kind=profile["extension"],
            cover_code=profile["cover_code"],
            content_number=profile["content_number"]
            if profile["extension"] == "dar"
            else None,
        )
        ignored = mutable_ranges(
            profile["extension"], direct=profile["route"] == "direct"
        )
        immutable_identical = files_equal_except_ranges(source, temporary, ignored)
        if not immutable_identical:
            raise ToolError("Bytes outside documented routing fields changed")

        source_hash = sha256_file(source)
        output_hash = sha256_file(temporary)
        os.replace(temporary, output)
        with output.open("rb") as stream:
            os.fsync(stream.fileno())
        binding_write["path"] = str(output)

        return {
            "command": "bind",
            "status": "created",
            "source": str(source),
            "output": str(output),
            "route": profile["route"],
            "extension": profile["extension"],
            "slot": f"{slot:03d}",
            "cover_code": profile["cover_code"],
            "content_number": profile["content_number"],
            "size": output.stat().st_size,
            "source_sha256": source_hash,
            "output_sha256": output_hash,
            "immutable_payload_identical": immutable_identical,
            "binding": binding_write["post_write"],
            "binding_write": binding_write,
            "elapsed_seconds": round(time.monotonic() - started, 3),
        }
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Create a bound DAS/DAR artifact")
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--slot", type=int, required=True)
    parser.add_argument(
        "--route", choices=("auto", "ordinary", "smart", "direct"), default="auto"
    )
    device = parser.add_mutually_exclusive_group(required=True)
    device.add_argument("--device-id")
    device.add_argument("--product-ini", type=Path)
    parser.add_argument("--cover-code", type=lambda value: int(value, 0))
    parser.add_argument("--content-number", type=lambda value: int(value, 0))
    parser.add_argument("--report", type=Path)
    parser.add_argument("--force", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        device_id = args.device_id or first_product_line(args.product_ini)
        result = copy_and_bind(
            args.source,
            args.output,
            slot=args.slot,
            device_id=device_id,
            route=args.route,
            cover_code=args.cover_code,
            content_number=args.content_number,
            force=args.force,
        )
        rendered = json.dumps(result, ensure_ascii=False, indent=2)
        if args.report:
            args.report.expanduser().resolve().write_text(rendered + "\n", encoding="utf-8")
        print(rendered)
        return 0
    except (OSError, ToolError, BindingError) as exc:
        print(json.dumps({"status": "error", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
