from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from scripts.dab_binding import BOOK_CODE_OFFSET, CONTENT_NUMBER_OFFSET, COVER_CODE_OFFSET
from scripts.dab_importer import (
    cleanup_target,
    files_equal_except_ranges,
    install_package,
    inspect_target,
    resolve_target,
    scan_books,
    verify_package,
)


class DabImporterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.target = self.root / "TARGET"
        (self.target / "SYS" / "INI").mkdir(parents=True)
        (self.target / "USER" / "CUSTOM").mkdir(parents=True)
        (self.target / "SYS" / "INI" / "PRODUCT.INI").write_bytes(b"FIXTURE\r\nMODEL\r\n")
        payload = bytearray(b"\x5a" * (1024 * 1024 + 64))
        payload[:17] = b"deb3fixture-book\x00"
        payload[COVER_CODE_OFFSET : COVER_CODE_OFFSET + 4] = (0).to_bytes(4, "little")
        payload[BOOK_CODE_OFFSET : BOOK_CODE_OFFSET + 4] = (0xFFFE).to_bytes(4, "little")
        payload[CONTENT_NUMBER_OFFSET : CONTENT_NUMBER_OFFSET + 4] = (25001).to_bytes(4, "little")
        payload[-4:] = b"EOID"
        self.source = self.root / "book.dab"
        self.source.write_bytes(payload)

    def tearDown(self) -> None:
        self.temp.cleanup()

    @property
    def custom(self) -> Path:
        return self.target / "USER" / "CUSTOM"

    def test_layout_and_extension_local_slot_allocation(self) -> None:
        (self.custom / "001.dar").write_bytes(b"one")
        (self.custom / "002.dar").write_bytes(b"two")
        (self.custom / "003.das").write_bytes(b"other-extension")
        info = inspect_target(resolve_target(self.target))
        self.assertEqual(info["next_slots"]["dar"], "003")
        self.assertEqual(info["next_slots"]["das"], "001")

        result = install_package(self.source, self.target, mode="custom")
        self.assertEqual(result["status"], "installed")
        self.assertEqual(result["slot"], "003")
        self.assertTrue(result["verified_android_install"])
        self.assertFalse(result["verified_identical"])
        self.assertTrue(result["immutable_payload_identical"])
        self.assertTrue((self.custom / "003.dar").is_file())

    def test_zero_byte_file_is_occupied_like_android_client(self) -> None:
        (self.custom / "001.dar").write_bytes(b"one")
        (self.custom / "002.dar").write_bytes(b"two")
        (self.custom / "003.dar").write_bytes(b"")
        result = install_package(self.source, self.target, mode="custom")
        self.assertEqual(result["slot"], "004")
        self.assertTrue((self.custom / "004.dar").is_file())

    def test_already_present_and_verify(self) -> None:
        first = install_package(self.source, self.target, mode="smart", slot_value="005")
        second = install_package(self.source, self.target, mode="smart", slot_value="005")
        verified = verify_package(self.source, self.target, "das", "005", route="smart")
        self.assertEqual(first["status"], "installed")
        self.assertEqual(second["status"], "already_present")
        self.assertTrue(verified["verified_android_install"])
        self.assertTrue(verified["immutable_payload_identical"])
        self.assertFalse(verified["verified_identical"])

    def test_cleanup_preview_and_apply(self) -> None:
        empty = self.custom / "003.das"
        sidecar = self.custom / "._005.das"
        empty.write_bytes(b"")
        sidecar.write_bytes(b"sidecar")
        preview = cleanup_target(self.target, apply=False)
        self.assertEqual(preview["status"], "preview")
        self.assertTrue(empty.exists())
        self.assertTrue(sidecar.exists())
        applied = cleanup_target(self.target, apply=True)
        self.assertEqual(applied["status"], "applied")
        self.assertFalse(empty.exists())
        self.assertFalse(sidecar.exists())

    def test_scan_ignores_unrelated_files(self) -> None:
        (self.custom / "notes.txt").write_text("fixture")
        (self.custom / "1000.das").write_bytes(b"ignored")
        (self.custom / "001.DAS").write_bytes(b"accepted")
        books = scan_books(self.target)
        self.assertEqual([(book.slot, book.ext) for book in books], [(1, "das")])

    def test_android_category_mode_extension_mapping(self) -> None:
        smart = install_package(self.source, self.target, mode="smart", slot_value="340")
        custom = install_package(self.source, self.target, mode="custom", slot_value="340")
        self.assertEqual(smart["route"], "smart")
        self.assertEqual(smart["extension"], "das")
        self.assertTrue((self.custom / "340.das").is_file())
        self.assertEqual(custom["route"], "ordinary")
        self.assertEqual(custom["extension"], "dar")
        self.assertTrue((self.custom / "340.dar").is_file())
        self.assertTrue(smart["binding"]["binding_valid"])
        self.assertTrue(custom["binding"]["binding_valid"])

    def test_direct_route_infers_cover_and_slot_from_title(self) -> None:
        payload = bytearray(self.source.read_bytes())
        payload[: len(b"deb3fixture(64570)340\x00")] = b"deb3fixture(64570)340\x00"
        direct_source = self.root / "direct.dab"
        direct_source.write_bytes(payload)
        result = install_package(direct_source, self.target, route="auto", slot_value="auto")
        installed = self.custom / "340.das"
        self.assertEqual(result["route"], "direct")
        self.assertEqual(result["slot"], "340")
        self.assertEqual(result["cover_code"], 64570)
        self.assertTrue(result["binding"]["binding_valid"])
        self.assertEqual(
            int.from_bytes(installed.read_bytes()[COVER_CODE_OFFSET : COVER_CODE_OFFSET + 4], "little"),
            64570,
        )
        self.assertTrue(
            files_equal_except_ranges(
                direct_source,
                installed,
                [(0x14C, 0x154), (0x156, 0x179)],
            )
        )


if __name__ == "__main__":
    unittest.main()
