#!/usr/bin/env python3
"""Install and bind DAB-family point-reading packages without Android.

DEX and the desktop ``Common.dll`` show that the successful import path is a
stream copy followed by an in-place header bind.  A common ``deb`` package is
not ready after a byte-for-byte copy: the installer assigns its slot code,
generates a book-code token, and generates a token tied to the first line of
``SYS/INI/PRODUCT.INI``.  A direct-point book also needs its printed cover OID
at 0x14C.

This tool reproduces that path while adding transactional checks:

* automatic target discovery and layout validation;
* the three documented routes: ordinary/DAR, smart/DAS, direct/DAS;
* extension-local slot allocation (``001.dar`` and ``001.das`` may coexist);
* temporary-file + rename installation;
* q0.a.a/q0.a.b token validation and immutable-payload comparison;
* rollback when replacing an existing slot;
* discovery/removal of zero-byte failed installs and macOS AppleDouble files.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable, Iterable

try:
    from .dab_binding import (
        BindingError,
        HEADER_SIZE,
        apply_binding,
        mutable_ranges,
        parse_declared_route,
        read_header,
        validate_bound_header,
    )
except ImportError:  # direct: python3 scripts/dab_importer.py
    from dab_binding import (  # type: ignore[no-redef]
        BindingError,
        HEADER_SIZE,
        apply_binding,
        mutable_ranges,
        parse_declared_route,
        read_header,
        validate_bound_header,
    )


BOOK_RE = re.compile(r"^(?P<slot>\d{3})\.(?P<ext>dar|das)$", re.IGNORECASE)
PACKAGE_SUFFIXES = {".dab", ".dar", ".das"}
COPY_CHUNK = 4 * 1024 * 1024
MIN_FREE_MARGIN = 16 * 1024 * 1024
ROUTE_EXTENSION = {"ordinary": "dar", "smart": "das", "direct": "das"}


class ToolError(RuntimeError):
    """A user-facing validation or installation failure."""


@dataclass(frozen=True)
class BookFile:
    slot: int
    ext: str
    size: int
    path: str


def sha256_file(path: Path, chunk_size: int = COPY_CHUNK) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_source_info(path: Path, include_hash: bool = False) -> dict:
    path = path.expanduser().resolve()
    if not path.is_file():
        raise ToolError(f"SOURCE is not a regular file: {path}")
    size = path.stat().st_size
    if size == 0:
        raise ToolError(f"SOURCE is empty: {path}")

    with path.open("rb") as stream:
        prefix = stream.read(512)
        stream.seek(max(0, size - 4))
        tail = stream.read(4)

    raw_title = prefix[4:]
    stops = [pos for token in (b"{", b"\x00", b"\xff") if (pos := raw_title.find(token)) >= 0]
    if stops:
        raw_title = raw_title[: min(stops)]
    try:
        title = raw_title.decode("gb18030").strip()
    except UnicodeDecodeError:
        title = raw_title.decode("latin1", errors="replace").strip()

    info = {
        "path": str(path),
        "size": size,
        "suffix": path.suffix.lower(),
        "header_magic_ascii": prefix[:4].decode("ascii", errors="replace"),
        "header_hex": prefix[:16].hex(" "),
        "title": title,
        "tail_ascii": tail.decode("ascii", errors="replace"),
        "looks_like_deb_package": prefix.startswith(b"deb"),
    }
    if len(prefix) >= HEADER_SIZE:
        info.update(
            {
                "cover_code_u32_at_0x14c": int.from_bytes(prefix[0x14C:0x150], "little"),
                "book_code_u32_at_0x150": int.from_bytes(prefix[0x150:0x154], "little"),
                "content_number_u32_at_0x17b": int.from_bytes(prefix[0x17B:0x17F], "little"),
            }
        )
    declared = parse_declared_route(title)
    if declared is not None:
        info["declared_cover_code"] = declared.cover_code
        info["declared_slot"] = f"{declared.slot:03d}"
        info["inferred_route"] = "direct"
    if include_hash:
        info["sha256"] = sha256_file(path)
    return info


def target_candidates(search_root: Path = Path("/Volumes")) -> list[Path]:
    candidates: list[Path] = []
    if not search_root.is_dir():
        return candidates
    for item in search_root.iterdir():
        if (
            item.is_dir()
            and (item / "SYS" / "INI" / "PRODUCT.INI").is_file()
            and (item / "USER" / "CUSTOM").is_dir()
        ):
            candidates.append(item.resolve())
    return sorted(candidates, key=lambda value: str(value).casefold())


def resolve_target(value: Path | None) -> Path:
    if value is None:
        candidates = target_candidates()
        if len(candidates) == 1:
            target = candidates[0]
        elif not candidates:
            raise ToolError("No TARGET with SYS/INI/PRODUCT.INI and USER/CUSTOM was found")
        else:
            joined = ", ".join(str(path) for path in candidates)
            raise ToolError(f"More than one TARGET was found; pass --target: {joined}")
    else:
        target = value.expanduser().resolve()

    product = target / "SYS" / "INI" / "PRODUCT.INI"
    custom = target / "USER" / "CUSTOM"
    if not target.is_dir():
        raise ToolError(f"TARGET directory is missing: {target}")
    if not product.is_file():
        raise ToolError(f"TARGET marker is missing: {product}")
    if not custom.is_dir():
        raise ToolError(f"TARGET content directory is missing: {custom}")
    if not os.access(custom, os.R_OK | os.W_OK | os.X_OK):
        raise ToolError(f"TARGET content directory is not writable: {custom}")
    return target


def product_lines(target: Path) -> list[str]:
    raw = (target / "SYS" / "INI" / "PRODUCT.INI").read_bytes()
    for encoding in ("utf-8", "gb18030", "latin1"):
        try:
            return [line.strip() for line in raw.decode(encoding).splitlines() if line.strip()]
        except UnicodeDecodeError:
            pass
    return []


def scan_books(target: Path) -> list[BookFile]:
    custom = target / "USER" / "CUSTOM"
    books: list[BookFile] = []
    for item in custom.iterdir():
        if not item.is_file():
            continue
        match = BOOK_RE.fullmatch(item.name)
        if not match:
            continue
        books.append(
            BookFile(
                slot=int(match.group("slot")),
                ext=match.group("ext").lower(),
                size=item.stat().st_size,
                path=str(item.resolve()),
            )
        )
    return sorted(books, key=lambda item: (item.ext, item.slot))


def next_slot(books: Iterable[BookFile], ext: str) -> int:
    occupied = {book.slot for book in books if book.ext == ext}
    # The Android client loops while candidate < 999, so its automatic
    # allocator covers 001..998.  An explicitly entered 999 remains valid.
    for slot in range(1, 999):
        if slot not in occupied:
            return slot
    raise ToolError(f"Every automatic {ext} book-name-sticker slot from 001 through 998 is occupied")


def parse_slot(value: str, books: Iterable[BookFile], ext: str) -> int:
    if value.casefold() == "auto":
        return next_slot(books, ext)
    try:
        slot = int(value, 10)
    except ValueError as exc:
        raise ToolError(f"Invalid slot: {value}") from exc
    if not 1 <= slot <= 999:
        raise ToolError("Book-name-sticker slot must be between 001 and 999")
    return slot


def installation_profile(
    source: Path,
    source_info: dict,
    *,
    route: str = "auto",
    legacy_mode: str | None = None,
    explicit_ext: str | None = None,
    cover_code: int | None = None,
    content_number: int | None = None,
) -> dict:
    """Resolve the article's ordinary/smart/direct routes.

    ``deb`` is category 1 in the APK and therefore uses DAS/q0.a.b.  Ordinary
    self-made content is the DAR/q0.a.a path.  Smart and direct both use DAS;
    direct is distinguished by the printed cover code stored at 0x14C.
    """

    if route not in {"auto", *ROUTE_EXTENSION}:
        raise ToolError(f"Unknown route: {route}")
    declared = parse_declared_route(source_info.get("title", ""))

    if route == "auto":
        if legacy_mode == "custom" or source.suffix.lower() == ".dar":
            resolved_route = "ordinary"
        elif declared is not None:
            resolved_route = "direct"
        else:
            resolved_route = "smart"
    else:
        resolved_route = route

    expected_ext = ROUTE_EXTENSION[resolved_route]
    ext = explicit_ext.lower() if explicit_ext else expected_ext
    if ext != expected_ext:
        raise ToolError(
            f"Route {resolved_route} writes .{expected_ext}; received extension override .{ext}"
        )

    resolved_cover = cover_code
    if resolved_route == "direct" and resolved_cover is None and declared is not None:
        resolved_cover = declared.cover_code
    if resolved_route == "direct" and resolved_cover is None:
        raise ToolError("Direct route needs --cover-code or a title ending in (COVER)NNN")

    resolved_content = content_number
    if resolved_route == "ordinary" and resolved_content is None:
        candidate = source_info.get("content_number_u32_at_0x17b")
        if isinstance(candidate, int):
            resolved_content = candidate
    if resolved_route == "ordinary" and resolved_content is None:
        raise ToolError("Ordinary route needs --content-number")

    return {
        "route": resolved_route,
        "kind": ext,
        "extension": ext,
        "cover_code": resolved_cover,
        "content_number": resolved_content,
        "declared_slot": declared.slot if declared is not None else None,
        "declared_cover_code": declared.cover_code if declared is not None else None,
    }


def _segments_equal(left: Path, right: Path, start: int, end: int) -> bool:
    remaining = end - start
    with left.open("rb") as lhs, right.open("rb") as rhs:
        lhs.seek(start)
        rhs.seek(start)
        while remaining:
            amount = min(COPY_CHUNK, remaining)
            left_chunk = lhs.read(amount)
            right_chunk = rhs.read(amount)
            if left_chunk != right_chunk or len(left_chunk) != amount:
                return False
            remaining -= amount
    return True


def files_equal_except_ranges(
    source: Path, destination: Path, ignored_ranges: Iterable[tuple[int, int]]
) -> bool:
    source_size = source.stat().st_size
    if destination.stat().st_size != source_size:
        return False
    cursor = 0
    for start, end in sorted(ignored_ranges):
        if start < cursor or end < start or end > source_size:
            raise ToolError(f"Invalid ignored range: {start}..{end}")
        if cursor < start and not _segments_equal(source, destination, cursor, start):
            return False
        cursor = end
    return cursor >= source_size or _segments_equal(source, destination, cursor, source_size)


def inspect_target(target: Path, source: Path | None = None, include_hash: bool = False) -> dict:
    books = scan_books(target)
    custom = target / "USER" / "CUSTOM"
    counts = {ext: sum(book.ext == ext for book in books) for ext in ("dar", "das")}
    zero_byte = [asdict(book) for book in books if book.size == 0]
    apple_double = sorted(str(path.resolve()) for path in custom.glob("._*"))
    usage = shutil.disk_usage(target)
    result = {
        "command": "inspect",
        "target": str(target),
        "product_ini_lines": product_lines(target),
        "content_directory": str(custom),
        "counts": counts,
        "next_slots": {ext: f"{next_slot(books, ext):03d}" for ext in ("dar", "das")},
        "zero_byte_packages": zero_byte,
        "apple_double_files": apple_double,
        "disk": {"total": usage.total, "used": usage.used, "free": usage.free},
        "books": [asdict(book) for book in books],
    }
    if source is not None:
        result["source"] = read_source_info(source, include_hash=include_hash)
    return result


def _remove_apple_double(path: Path) -> list[str]:
    removed: list[str] = []
    sidecar = path.with_name("._" + path.name)
    if sidecar.exists():
        sidecar.unlink()
        removed.append(str(sidecar.resolve()))
    return removed


def install_package(
    source: Path,
    target: Path,
    *,
    mode: str | None = "smart",
    route: str = "auto",
    explicit_ext: str | None = None,
    slot_value: str = "auto",
    cover_code: int | None = None,
    content_number: int | None = None,
    force: bool = False,
    keep_backup: bool = False,
    dry_run: bool = False,
    progress: Callable[[int, int], None] | None = None,
    random_byte: Callable[[], int] | None = None,
) -> dict:
    source = source.expanduser().resolve()
    source_info = read_source_info(source, include_hash=False)
    if source.suffix.lower() not in PACKAGE_SUFFIXES:
        raise ToolError(
            f"Unsupported SOURCE suffix {source.suffix!r}; expected one of "
            + ", ".join(sorted(PACKAGE_SUFFIXES))
        )

    profile = installation_profile(
        source,
        source_info,
        route=route,
        legacy_mode=mode,
        explicit_ext=explicit_ext,
        cover_code=cover_code,
        content_number=content_number,
    )
    ext = profile["extension"]
    books = scan_books(target)
    if slot_value.casefold() == "auto" and profile["route"] == "direct" and profile["declared_slot"]:
        slot = int(profile["declared_slot"])
    else:
        slot = parse_slot(slot_value, books, ext)
    custom = target / "USER" / "CUSTOM"
    destination = custom / f"{slot:03d}.{ext}"
    existing_size = destination.stat().st_size if destination.exists() else None
    lines = product_lines(target)
    if not lines:
        raise ToolError("TARGET PRODUCT.INI has no device-binding line")
    device_id = lines[0]
    ignored = mutable_ranges(ext, direct=profile["route"] == "direct")

    plan = {
        "command": "install",
        "status": "planned" if dry_run else "installing",
        "route": profile["route"],
        "android_category": 0 if ext == "dar" else 1,
        "source": source_info,
        "target": str(target),
        "destination": str(destination),
        "extension": ext,
        "slot": f"{slot:03d}",
        "cover_code": profile["cover_code"],
        "content_number": profile["content_number"],
        "existing_size": existing_size,
        "operation": "stream_copy_then_forced_android_header_bind",
        "binding_reason": "908d client state0 skips q0.a.b; tool executes the state1 binder",
        "mutable_header_ranges": [f"0x{start:X}..0x{end - 1:X}" for start, end in ignored],
    }
    if dry_run:
        return plan

    source_size = source.stat().st_size
    source_hash_if_known: str | None = None
    if destination.exists():
        if destination.is_file() and destination.stat().st_size == source_size:
            try:
                current_binding = validate_bound_header(
                    read_header(destination),
                    slot=slot,
                    device_id=device_id,
                    kind=ext,
                    cover_code=profile["cover_code"],
                    content_number=profile["content_number"] if ext == "dar" else None,
                )
            except BindingError:
                current_binding = {"binding_valid": False}
            if current_binding["binding_valid"] and files_equal_except_ranges(
                source, destination, ignored
            ):
                source_hash_if_known = sha256_file(source)
                destination_hash = sha256_file(destination)
                plan.update(
                    {
                        "status": "already_present",
                        "bytes_written": 0,
                        "source_sha256": source_hash_if_known,
                        "destination_sha256": destination_hash,
                        "verified_identical": False,
                        "immutable_payload_identical": True,
                        "binding": current_binding,
                        "verified_android_install": True,
                    }
                )
                return plan
        if not force:
            raise ToolError(f"Destination is occupied; pass --force to replace it: {destination}")

    free = shutil.disk_usage(target).free
    if free < source_size + MIN_FREE_MARGIN:
        raise ToolError(
            f"TARGET free space is too small: need at least {source_size + MIN_FREE_MARGIN}, have {free}"
        )

    temporary = custom / f".{destination.name}.{os.getpid()}.tmp"
    backup: Path | None = None
    written = 0
    digest = hashlib.sha256()
    started = time.monotonic()
    removed_sidecars: list[str] = []
    destination_committed = False

    try:
        temporary.unlink(missing_ok=True)
        with source.open("rb") as src, temporary.open("xb") as dst:
            while True:
                chunk = src.read(COPY_CHUNK)
                if not chunk:
                    break
                dst.write(chunk)
                digest.update(chunk)
                written += len(chunk)
                if progress:
                    progress(written, source_size)
            dst.flush()
            os.fsync(dst.fileno())

        if written != source_size:
            raise ToolError(f"Short copy: expected {source_size} bytes, wrote {written}")

        binding = apply_binding(
            temporary,
            slot=slot,
            device_id=device_id,
            kind=ext,
            cover_code=profile["cover_code"],
            content_number=profile["content_number"] if ext == "dar" else None,
            random_byte=random_byte,
        )
        immutable_identical = files_equal_except_ranges(source, temporary, ignored)
        if not immutable_identical:
            raise ToolError("Bytes outside the documented header fields changed")
        destination_hash = sha256_file(temporary)

        if destination.exists():
            stamp = time.strftime("%Y%m%d-%H%M%S")
            backup = custom / f".{destination.name}.backup-{stamp}"
            if backup.exists():
                raise ToolError(f"Rollback path is already occupied: {backup}")
            os.replace(destination, backup)

        os.replace(temporary, destination)
        destination_committed = True
        if hasattr(os, "sync"):
            os.sync()

        source_hash = source_hash_if_known or digest.hexdigest()
        installed_binding = validate_bound_header(
            read_header(destination),
            slot=slot,
            device_id=device_id,
            kind=ext,
            cover_code=profile["cover_code"],
            content_number=profile["content_number"] if ext == "dar" else None,
        )
        if destination.stat().st_size != source_size or not installed_binding["binding_valid"]:
            raise ToolError("Committed package failed binding verification")

        removed_sidecars.extend(_remove_apple_double(destination))
        removed_sidecars.extend(_remove_apple_double(temporary))
        if backup and not keep_backup:
            backup.unlink(missing_ok=True)
            removed_sidecars.extend(_remove_apple_double(backup))
            backup = None

        plan.update(
            {
                "status": "installed",
                "bytes_written": written,
                "elapsed_seconds": round(time.monotonic() - started, 3),
                "source_sha256": source_hash,
                "destination_sha256": destination_hash,
                "verified_identical": False,
                "immutable_payload_identical": immutable_identical,
                "binding": installed_binding,
                "binding_write": binding,
                "verified_android_install": True,
                "rollback_backup": str(backup) if backup else None,
                "removed_apple_double": removed_sidecars,
            }
        )
        return plan
    except BaseException:
        temporary.unlink(missing_ok=True)
        _remove_apple_double(temporary)
        if backup is not None and backup.exists():
            destination.unlink(missing_ok=True)
            os.replace(backup, destination)
        elif destination_committed:
            destination.unlink(missing_ok=True)
            _remove_apple_double(destination)
        raise


def verify_package(
    source: Path,
    target: Path,
    ext: str,
    slot_value: str,
    *,
    route: str = "auto",
    cover_code: int | None = None,
    content_number: int | None = None,
) -> dict:
    source = source.expanduser().resolve()
    source_info = read_source_info(source, include_hash=False)
    slot = parse_slot(slot_value, [], ext)
    destination = target / "USER" / "CUSTOM" / f"{slot:03d}.{ext}"
    if not destination.is_file():
        raise ToolError(f"Destination is missing: {destination}")
    if route == "auto":
        declared = parse_declared_route(source_info.get("title", ""))
        resolved_route = "ordinary" if ext == "dar" else ("direct" if declared else "smart")
    else:
        resolved_route = route
    profile = installation_profile(
        source,
        source_info,
        route=resolved_route,
        explicit_ext=ext,
        cover_code=cover_code,
        content_number=content_number,
    )
    lines = product_lines(target)
    if not lines:
        raise ToolError("TARGET PRODUCT.INI has no device-binding line")
    binding = validate_bound_header(
        read_header(destination),
        slot=slot,
        device_id=lines[0],
        kind=ext,
        cover_code=profile["cover_code"],
        content_number=profile["content_number"] if ext == "dar" else None,
    )
    ignored = mutable_ranges(ext, direct=resolved_route == "direct")
    immutable_identical = files_equal_except_ranges(source, destination, ignored)
    source_hash = sha256_file(source)
    destination_hash = sha256_file(destination)
    source_size = source.stat().st_size
    destination_size = destination.stat().st_size
    return {
        "command": "verify",
        "source": str(source),
        "destination": str(destination),
        "source_size": source_size,
        "destination_size": destination_size,
        "source_sha256": source_hash,
        "destination_sha256": destination_hash,
        "verified_identical": source_size == destination_size and source_hash == destination_hash,
        "immutable_payload_identical": immutable_identical,
        "binding": binding,
        "verified_android_install": (
            source_size == destination_size and immutable_identical and binding["binding_valid"]
        ),
        "route": resolved_route,
        "slot": f"{slot:03d}",
    }


def cleanup_target(target: Path, apply: bool) -> dict:
    custom = target / "USER" / "CUSTOM"
    books = scan_books(target)
    empty = [Path(book.path) for book in books if book.size == 0]
    apple_double = sorted(path for path in custom.glob("._*") if path.is_file())
    candidates = sorted({*empty, *apple_double}, key=lambda path: str(path).casefold())
    removed: list[str] = []
    if apply:
        for path in candidates:
            path.unlink(missing_ok=True)
            removed.append(str(path.resolve()))
    return {
        "command": "cleanup",
        "status": "applied" if apply else "preview",
        "target": str(target),
        "empty_packages": [str(path.resolve()) for path in empty],
        "apple_double_files": [str(path.resolve()) for path in apple_double],
        "removed": removed,
    }


def emit_progress(done: int, total: int) -> None:
    percent = int(done * 100 / total)
    print(f"copy {done}/{total} {percent}%", file=sys.stderr, flush=True)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Inspect, bind, and install DAB-family packages into USER/CUSTOM"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    inspect_parser = sub.add_parser("inspect", help="inspect TARGET slots and failed installs")
    inspect_parser.add_argument("--target", type=Path)
    inspect_parser.add_argument("--source", type=Path)
    inspect_parser.add_argument("--hash", action="store_true", help="hash SOURCE while inspecting")

    install_parser = sub.add_parser("install", help="install SOURCE into USER/CUSTOM")
    install_parser.add_argument("source", type=Path)
    install_parser.add_argument("--target", type=Path)
    install_parser.add_argument(
        "--route",
        choices=("auto", "ordinary", "smart", "direct"),
        default="auto",
        help="ordinary=.dar; smart=.das; direct=.das plus printed cover OID",
    )
    install_parser.add_argument(
        "--mode",
        choices=("smart", "custom"),
        help="legacy alias: smart selects DAS class; custom selects ordinary/DAR",
    )
    install_parser.add_argument("--ext", choices=("dar", "das"), help="validate/override route extension")
    install_parser.add_argument("--slot", default="auto", help="001..999 or auto")
    install_parser.add_argument(
        "--cover-code",
        type=lambda value: int(value, 0),
        help="direct-route printed cover OID; inferred from a title ending (COVER)NNN",
    )
    install_parser.add_argument(
        "--content-number", type=lambda value: int(value, 0), help="ordinary/DAR content start"
    )
    install_parser.add_argument("--force", action="store_true", help="replace an occupied slot with rollback")
    install_parser.add_argument("--keep-backup", action="store_true")
    install_parser.add_argument("--dry-run", action="store_true")
    install_parser.add_argument("--progress", action="store_true")

    verify_parser = sub.add_parser("verify", help="validate binding and immutable package payload")
    verify_parser.add_argument("source", type=Path)
    verify_parser.add_argument("--target", type=Path)
    verify_parser.add_argument("--ext", choices=("dar", "das"), required=True)
    verify_parser.add_argument("--slot", required=True)
    verify_parser.add_argument(
        "--route", choices=("auto", "ordinary", "smart", "direct"), default="auto"
    )
    verify_parser.add_argument("--cover-code", type=lambda value: int(value, 0))
    verify_parser.add_argument("--content-number", type=lambda value: int(value, 0))

    cleanup_parser = sub.add_parser("cleanup", help="list or remove failed/sidecar files")
    cleanup_parser.add_argument("--target", type=Path)
    cleanup_parser.add_argument("--apply", action="store_true", help="perform the listed removals")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        target = resolve_target(args.target)
        if args.command == "inspect":
            result = inspect_target(target, args.source, args.hash)
        elif args.command == "install":
            result = install_package(
                args.source,
                target,
                mode=args.mode,
                route=args.route,
                explicit_ext=args.ext,
                slot_value=args.slot,
                cover_code=args.cover_code,
                content_number=args.content_number,
                force=args.force,
                keep_backup=args.keep_backup,
                dry_run=args.dry_run,
                progress=emit_progress if args.progress else None,
            )
        elif args.command == "verify":
            result = verify_package(
                args.source,
                target,
                args.ext,
                args.slot,
                route=args.route,
                cover_code=args.cover_code,
                content_number=args.content_number,
            )
            if not result["verified_android_install"]:
                print(json.dumps(result, ensure_ascii=False, indent=2))
                return 2
        else:
            result = cleanup_target(target, args.apply)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ToolError, BindingError) as exc:
        print(json.dumps({"status": "error", "error": str(exc)}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
