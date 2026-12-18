#!/usr/bin/env python3
"""Reproduce the DAB header binding performed by the point-reading clients.

The common ``deb`` container has two independent routing layers:

* ``q0.a.b`` / ``SetSmartBookInfo`` binds a DAS file to a three-digit slot
  and to the device marker from ``SYS/INI/PRODUCT.INI``.
* direct-point books additionally store their printed cover OID as a u32 at
  0x14C.  The desktop ``BookConvert`` tool calls this the cover code.

Only header bytes are changed.  The index, audio payload, and trailing EOID
marker are preserved byte-for-byte.
"""

from __future__ import annotations

import os
import re
import secrets
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable


HEADER_SIZE = 0x17F
COVER_CODE_OFFSET = 0x14C
BOOK_CODE_OFFSET = 0x150
RANDOM_START = 0x156
RANDOM_LENGTH = 35
DEVICE_SELECTOR_OFFSET = 0x156
BOOK_SELECTOR_OFFSET = 0x157
DEVICE_TOKEN_OFFSET = 0x159
DEVICE_TOKEN_LENGTH = 4
BOOK_TOKEN_OFFSET = 0x175
BOOK_TOKEN_LENGTH = 4
CONTENT_NUMBER_OFFSET = 0x17B

DAS_OLD_BASE = 0xFECE
DAS_NEW_BASE = 0xFAE6
DAR_BASE = 0xDAC0
DEVICE_KEY = bytes.fromhex("52 7a a7 de")

TITLE_ROUTE_RE = re.compile(r"\((?P<cover>\d{1,10})\)\s*(?P<slot>\d{3})\s*$")


class BindingError(RuntimeError):
    """Header or binding input failed validation."""


@dataclass(frozen=True)
class DeclaredRoute:
    cover_code: int
    slot: int


def _is_common_dab(header: bytes) -> bool:
    # Title-first packages (e.g. ordinary DAR shipped as .dab) carry no "deb"
    # magic but share the version-2 header layout.
    return header.startswith(b"deb") or header[0x154:0x155] == b"\x02"


def read_header(path: Path, size: int = HEADER_SIZE) -> bytes:
    path = path.expanduser().resolve()
    with path.open("rb") as stream:
        header = stream.read(size)
    if len(header) < size:
        raise BindingError(f"Package header is shorter than 0x{size:X}: {path}")
    if not _is_common_dab(header):
        raise BindingError(f"Common DAB binder expects deb magic: {path}")
    return header


def parse_declared_route(title: str) -> DeclaredRoute | None:
    match = TITLE_ROUTE_RE.search(title)
    if match is None:
        return None
    cover_code = int(match.group("cover"), 10)
    slot = int(match.group("slot"), 10)
    if 1 <= cover_code <= 0xFFFF and 1 <= slot <= 999:
        return DeclaredRoute(cover_code=cover_code, slot=slot)
    return None


def das_book_code(slot: int) -> int:
    if not 1 <= slot <= 999:
        raise BindingError("DAS slot must be in 001..999")
    base = DAS_OLD_BASE if slot <= 302 else DAS_NEW_BASE
    return base + slot


def dar_book_code(slot: int) -> int:
    if not 1 <= slot <= 999:
        raise BindingError("DAR slot must be in 001..999")
    return DAR_BASE + slot


def derive_device_base(device_id: str) -> bytes:
    """Port of q0.a.c(String, byte[6], firstChar).

    The marker's first character is the arithmetic seed.  The remaining text
    is consumed as at most five two-character pairs.  Java byte arithmetic is
    equivalent to the modular operations below.
    """

    if not device_id:
        raise BindingError("PRODUCT.INI first line is empty")
    seed = ord(device_id[0])
    encoded = bytearray(6)
    tail = device_id[1:]
    pair_count = min(len(tail) // 2, 5)
    for index in range(pair_count):
        left = ord(tail[index * 2]) - ord("a")
        right = ord(tail[index * 2 + 1]) - ord("A")
        value = (left * 26 + right - seed) & 0xFF
        encoded[index] = (value - DEVICE_KEY[index % 4]) & 0xFF
    return bytes(encoded)


def device_token(device_id: str, selector: int) -> bytes:
    if not 1 <= selector <= 254:
        raise BindingError("Device selector must be in 1..254")
    base = derive_device_base(device_id)
    mask = base[0] ^ selector ^ 0xDE
    return bytes(value ^ mask for value in base[1:5])


def book_token(book_code: int, selector: int) -> bytes:
    if not 0 <= book_code <= 0xFFFFFFFF:
        raise BindingError("Book code must fit u32")
    if not 1 <= selector <= 254:
        raise BindingError("Book selector must be in 1..254")
    mask = selector ^ 0xDE
    return bytes(value ^ mask for value in book_code.to_bytes(4, "little"))


def _default_random_byte() -> int:
    return secrets.randbelow(254) + 1


def _changed_ranges(offsets: Iterable[int]) -> list[dict[str, int | str]]:
    ordered = sorted(set(offsets))
    if not ordered:
        return []
    ranges: list[tuple[int, int]] = []
    start = previous = ordered[0]
    for offset in ordered[1:]:
        if offset == previous + 1:
            previous = offset
            continue
        ranges.append((start, previous + 1))
        start = previous = offset
    ranges.append((start, previous + 1))
    return [
        {"start": start, "end_exclusive": end, "hex": f"0x{start:X}..0x{end - 1:X}"}
        for start, end in ranges
    ]


def build_bound_header(
    original: bytes,
    *,
    slot: int,
    device_id: str,
    kind: str = "das",
    cover_code: int | None = None,
    content_number: int | None = None,
    random_byte: Callable[[], int] | None = None,
) -> tuple[bytes, dict]:
    """Return an Android/desktop-compatible bound common-DAB header.

    ``kind='das'`` ports q0.a.b.  ``kind='dar'`` ports the common-DAB branch
    of q0.a.a and therefore also writes ``content_number`` at 0x17B.
    Supplying ``cover_code`` adds the direct-point BookConvert field at 0x14C.
    """

    if len(original) < HEADER_SIZE:
        raise BindingError(f"Header needs at least 0x{HEADER_SIZE:X} bytes")
    if not _is_common_dab(original):
        raise BindingError("Common DAB binder expects deb magic")
    if kind not in {"das", "dar"}:
        raise BindingError("Binding kind must be das or dar")
    if cover_code is not None and not 1 <= cover_code <= 0xFFFF:
        raise BindingError("Direct cover code must be in 1..65535")
    if kind == "dar" and content_number is None:
        raise BindingError("DAR binding needs content_number")
    if content_number is not None and not 0 <= content_number <= 0xFFFFFFFF:
        raise BindingError("Content number must fit u32")

    draw = random_byte or _default_random_byte

    def next_byte() -> int:
        value = int(draw())
        if not 1 <= value <= 254:
            raise BindingError(f"Random byte is outside 1..254: {value}")
        return value

    header = bytearray(original)

    # q0.a.a/b first randomize 35 bytes, 0x156 through 0x178 inclusive.
    for index in range(RANDOM_LENGTH):
        header[RANDOM_START + index] = next_byte()

    code = das_book_code(slot) if kind == "das" else dar_book_code(slot)
    header[BOOK_CODE_OFFSET : BOOK_CODE_OFFSET + 4] = code.to_bytes(4, "little")

    if cover_code is not None:
        header[COVER_CODE_OFFSET : COVER_CODE_OFFSET + 4] = cover_code.to_bytes(4, "little")

    if kind == "dar":
        assert content_number is not None
        header[CONTENT_NUMBER_OFFSET : CONTENT_NUMBER_OFFSET + 4] = content_number.to_bytes(4, "little")

    code_selector = next_byte()
    header[BOOK_SELECTOR_OFFSET] = code_selector
    header[BOOK_TOKEN_OFFSET : BOOK_TOKEN_OFFSET + BOOK_TOKEN_LENGTH] = book_token(
        code, code_selector
    )

    device_selector = next_byte()
    header[DEVICE_SELECTOR_OFFSET] = device_selector
    header[DEVICE_TOKEN_OFFSET : DEVICE_TOKEN_OFFSET + DEVICE_TOKEN_LENGTH] = device_token(
        device_id, device_selector
    )

    changed = [index for index, (before, after) in enumerate(zip(original, header)) if before != after]
    report = validate_bound_header(
        bytes(header),
        slot=slot,
        device_id=device_id,
        kind=kind,
        cover_code=cover_code,
        content_number=content_number,
    )
    report.update(
        {
            "algorithm": "q0.a.b/SetSmartBookInfo" if kind == "das" else "q0.a.a/common-DAB",
            "changed_byte_count": len(changed),
            "changed_ranges": _changed_ranges(changed),
            "randomized_region": "0x156..0x178",
        }
    )
    return bytes(header), report


def validate_bound_header(
    header: bytes,
    *,
    slot: int,
    device_id: str,
    kind: str = "das",
    cover_code: int | None = None,
    content_number: int | None = None,
) -> dict:
    if len(header) < HEADER_SIZE:
        raise BindingError(f"Header needs at least 0x{HEADER_SIZE:X} bytes")
    if kind not in {"das", "dar"}:
        raise BindingError("Binding kind must be das or dar")

    expected_code = das_book_code(slot) if kind == "das" else dar_book_code(slot)
    actual_code = int.from_bytes(header[BOOK_CODE_OFFSET : BOOK_CODE_OFFSET + 4], "little")
    device_selector = header[DEVICE_SELECTOR_OFFSET]
    code_selector = header[BOOK_SELECTOR_OFFSET]
    actual_device_token = header[
        DEVICE_TOKEN_OFFSET : DEVICE_TOKEN_OFFSET + DEVICE_TOKEN_LENGTH
    ]
    actual_book_token = header[BOOK_TOKEN_OFFSET : BOOK_TOKEN_OFFSET + BOOK_TOKEN_LENGTH]

    selector_ranges_valid = 1 <= device_selector <= 254 and 1 <= code_selector <= 254
    expected_device_token = (
        device_token(device_id, device_selector) if 1 <= device_selector <= 254 else b""
    )
    expected_book_token = (
        book_token(expected_code, code_selector) if 1 <= code_selector <= 254 else b""
    )
    cover_actual = int.from_bytes(header[COVER_CODE_OFFSET : COVER_CODE_OFFSET + 4], "little")
    content_actual = int.from_bytes(
        header[CONTENT_NUMBER_OFFSET : CONTENT_NUMBER_OFFSET + 4], "little"
    )

    book_code_valid = actual_code == expected_code
    device_token_valid = selector_ranges_valid and actual_device_token == expected_device_token
    book_token_valid = selector_ranges_valid and actual_book_token == expected_book_token
    cover_code_valid = cover_code is None or cover_actual == cover_code
    content_number_valid = content_number is None or content_actual == content_number

    return {
        "kind": kind,
        "slot": f"{slot:03d}",
        "book_code": actual_code,
        "book_code_hex": f"0x{actual_code:08X}",
        "expected_book_code": expected_code,
        "expected_book_code_hex": f"0x{expected_code:08X}",
        "book_code_valid": book_code_valid,
        "device_selector": device_selector,
        "device_token_actual": actual_device_token.hex(" "),
        "device_token_expected": expected_device_token.hex(" "),
        "device_token_valid": device_token_valid,
        "book_selector": code_selector,
        "book_token_actual": actual_book_token.hex(" "),
        "book_token_expected": expected_book_token.hex(" "),
        "book_token_valid": book_token_valid,
        "cover_code": cover_actual,
        "cover_code_expected": cover_code,
        "cover_code_valid": cover_code_valid,
        "content_number": content_actual,
        "content_number_expected": content_number,
        "content_number_valid": content_number_valid,
        "device_base": derive_device_base(device_id).hex(" "),
        "binding_valid": all(
            (
                book_code_valid,
                device_token_valid,
                book_token_valid,
                cover_code_valid,
                content_number_valid,
            )
        ),
    }


def apply_binding(
    path: Path,
    *,
    slot: int,
    device_id: str,
    kind: str = "das",
    cover_code: int | None = None,
    content_number: int | None = None,
    random_byte: Callable[[], int] | None = None,
) -> dict:
    path = path.expanduser().resolve()
    header = read_header(path)
    bound, report = build_bound_header(
        header,
        slot=slot,
        device_id=device_id,
        kind=kind,
        cover_code=cover_code,
        content_number=content_number,
        random_byte=random_byte,
    )
    with path.open("r+b") as stream:
        stream.seek(0)
        stream.write(bound)
        stream.flush()
        os.fsync(stream.fileno())
    verified = validate_bound_header(
        read_header(path),
        slot=slot,
        device_id=device_id,
        kind=kind,
        cover_code=cover_code,
        content_number=content_number,
    )
    if not verified["binding_valid"]:
        raise BindingError(f"Written binding did not verify: {path}")
    report.update({"path": str(path), "post_write": verified})
    return report


def mutable_ranges(kind: str, direct: bool = False) -> list[tuple[int, int]]:
    """Half-open ranges modified by the common binder."""

    ranges = [(BOOK_CODE_OFFSET, BOOK_CODE_OFFSET + 4), (RANDOM_START, RANDOM_START + RANDOM_LENGTH)]
    if direct:
        ranges.append((COVER_CODE_OFFSET, COVER_CODE_OFFSET + 4))
    if kind == "dar":
        ranges.append((CONTENT_NUMBER_OFFSET, CONTENT_NUMBER_OFFSET + 4))
    return sorted(ranges)
