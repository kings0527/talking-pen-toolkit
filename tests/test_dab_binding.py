from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from scripts.dab_binding import (
    BOOK_CODE_OFFSET,
    BOOK_SELECTOR_OFFSET,
    BOOK_TOKEN_OFFSET,
    CONTENT_NUMBER_OFFSET,
    COVER_CODE_OFFSET,
    DEVICE_SELECTOR_OFFSET,
    DEVICE_TOKEN_OFFSET,
    HEADER_SIZE,
    apply_binding,
    build_bound_header,
    dar_book_code,
    das_book_code,
    derive_device_base,
    mutable_ranges,
    parse_declared_route,
    validate_bound_header,
)


DEVICE_ID = "_iTaRcGaLeD"


class CounterRandom:
    def __init__(self) -> None:
        self.value = 0

    def __call__(self) -> int:
        self.value = self.value % 254 + 1
        return self.value


class DabBindingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.header = bytearray(b"\xA5" * HEADER_SIZE)
        self.header[:4] = b"deb3"
        self.header[COVER_CODE_OFFSET : COVER_CODE_OFFSET + 4] = (0).to_bytes(4, "little")
        self.header[BOOK_CODE_OFFSET : BOOK_CODE_OFFSET + 4] = (0xFFFE).to_bytes(4, "little")
        self.header[CONTENT_NUMBER_OFFSET : CONTENT_NUMBER_OFFSET + 4] = (25001).to_bytes(
            4, "little"
        )

    def test_device_derivation_matches_six_sample_audit_formula(self) -> None:
        self.assertEqual(derive_device_base(DEVICE_ID), bytes.fromhex("32 38 34 ce ba 00"))

    def test_das_direct_binding_exact_fields(self) -> None:
        bound, report = build_bound_header(
            bytes(self.header),
            slot=340,
            device_id=DEVICE_ID,
            kind="das",
            cover_code=64570,
            random_byte=CounterRandom(),
        )
        self.assertEqual(das_book_code(340), 0xFC3A)
        self.assertEqual(bound[COVER_CODE_OFFSET : COVER_CODE_OFFSET + 4], bytes.fromhex("3a fc 00 00"))
        self.assertEqual(bound[BOOK_CODE_OFFSET : BOOK_CODE_OFFSET + 4], bytes.fromhex("3a fc 00 00"))
        self.assertEqual(bound[BOOK_SELECTOR_OFFSET], 36)
        self.assertEqual(bound[BOOK_TOKEN_OFFSET : BOOK_TOKEN_OFFSET + 4], bytes.fromhex("c0 06 fa fa"))
        self.assertEqual(bound[DEVICE_SELECTOR_OFFSET], 37)
        self.assertEqual(bound[DEVICE_TOKEN_OFFSET : DEVICE_TOKEN_OFFSET + 4], bytes.fromhex("f1 fd 07 73"))
        self.assertTrue(report["binding_valid"])
        self.assertEqual(bound[0x154:0x156], self.header[0x154:0x156])
        self.assertEqual(bound[0x179:0x17B], self.header[0x179:0x17B])

    def test_dar_common_binding_writes_content_number(self) -> None:
        bound, report = build_bound_header(
            bytes(self.header),
            slot=5,
            device_id=DEVICE_ID,
            kind="dar",
            content_number=25001,
            random_byte=CounterRandom(),
        )
        self.assertEqual(dar_book_code(5), 0xDAC5)
        self.assertEqual(
            int.from_bytes(bound[BOOK_CODE_OFFSET : BOOK_CODE_OFFSET + 4], "little"), 0xDAC5
        )
        self.assertEqual(
            int.from_bytes(bound[CONTENT_NUMBER_OFFSET : CONTENT_NUMBER_OFFSET + 4], "little"),
            25001,
        )
        self.assertTrue(report["binding_valid"])

    def test_validation_detects_each_token_tamper(self) -> None:
        bound, _ = build_bound_header(
            bytes(self.header),
            slot=340,
            device_id=DEVICE_ID,
            kind="das",
            cover_code=64570,
            random_byte=CounterRandom(),
        )
        tampered = bytearray(bound)
        tampered[DEVICE_TOKEN_OFFSET] ^= 1
        checked = validate_bound_header(
            bytes(tampered),
            slot=340,
            device_id=DEVICE_ID,
            kind="das",
            cover_code=64570,
        )
        self.assertFalse(checked["device_token_valid"])
        self.assertFalse(checked["binding_valid"])

        tampered = bytearray(bound)
        tampered[BOOK_TOKEN_OFFSET] ^= 1
        checked = validate_bound_header(
            bytes(tampered),
            slot=340,
            device_id=DEVICE_ID,
            kind="das",
            cover_code=64570,
        )
        self.assertFalse(checked["book_token_valid"])
        self.assertFalse(checked["binding_valid"])

    def test_apply_binding_keeps_payload_and_tail(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "340.das"
            payload = bytes(self.header) + b"payload" * 1000 + b"EOID"
            path.write_bytes(payload)
            report = apply_binding(
                path,
                slot=340,
                device_id=DEVICE_ID,
                kind="das",
                cover_code=64570,
                random_byte=CounterRandom(),
            )
            installed = path.read_bytes()
            self.assertTrue(report["post_write"]["binding_valid"])
            self.assertEqual(installed[HEADER_SIZE:], payload[HEADER_SIZE:])
            self.assertEqual(installed[-4:], b"EOID")

    def test_title_route_and_mutable_ranges(self) -> None:
        route = parse_declared_route("BOOK(64570)340")
        self.assertIsNotNone(route)
        assert route is not None
        self.assertEqual((route.cover_code, route.slot), (64570, 340))
        self.assertEqual(
            mutable_ranges("das", direct=True),
            [(0x14C, 0x150), (0x150, 0x154), (0x156, 0x179)],
        )


if __name__ == "__main__":
    unittest.main()
