from __future__ import annotations

import struct
import tempfile
import unittest
from pathlib import Path

from scripts.das_route_audit import audit_routes
from scripts.oid_code import classify_oid, expected_codes


def make_das(path: Path, *, cover: int, book: int, start: int, occupied: set[int]) -> None:
    slots = max(occupied, default=-1) + 1
    payload_start = 0x440 + slots * 8
    data = bytearray(b"\xff" * (payload_start + 16))
    data[:12] = b"deb3fixture\0"
    struct.pack_into("<I", data, 0x14C, cover)
    struct.pack_into("<I", data, 0x150, book)
    data[0x154] = 2
    struct.pack_into("<I", data, 0x17B, start)
    struct.pack_into("<H", data, 0x1AF, len(occupied))
    struct.pack_into("<II", data, 0x400, payload_start, 0)
    for slot in range(slots):
        entry = (payload_start, 0) if slot in occupied else (0xFFFFFFFF, 0xFFFFFFFF)
        struct.pack_into("<II", data, 0x440 + slot * 8, *entry)
    data[-4:] = b"EOID"
    path.write_bytes(data)


class OidAndRouteAuditTests(unittest.TestCase):
    def test_oid_label_formulas_and_foreign_label_guard(self) -> None:
        self.assertEqual(expected_codes(5)["smart_das"]["decimal"], 65235)
        self.assertEqual(expected_codes(340)["smart_das"]["decimal"], 64570)
        self.assertEqual(expected_codes(5)["ordinary_dar"]["decimal"], 56005)
        self.assertEqual(classify_oid(65235, 5)["exact_visible_label_matches"], ["smart_das"])
        self.assertEqual(classify_oid(64235, 5)["known_installer_matches"], [])

    def test_read_only_overlap_audit(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            custom = root / "USER" / "CUSTOM"
            custom.mkdir(parents=True)
            make_das(custom / "340.das", cover=64570, book=64570, start=25001, occupied={0, 1, 3})
            make_das(custom / "537.das", cover=0, book=64767, start=25001, occupied={0, 1, 2, 3})
            make_das(custom / "001.das", cover=222, book=65231, start=10000, occupied={0})
            result = audit_routes(root, "340")
            self.assertTrue(result["read_only"])
            self.assertEqual(result["focus"]["occupied_codes"], 3)
            self.assertEqual(result["focus"]["intersections"][0]["file"], "537.das")
            self.assertEqual(result["focus"]["intersections"][0]["shared_occupied_codes"], 3)
            self.assertEqual(result["focus"]["intersections"][0]["focus_overlap_fraction"], 1.0)


if __name__ == "__main__":
    unittest.main()
