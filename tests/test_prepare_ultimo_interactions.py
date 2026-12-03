import importlib.util
from pathlib import Path
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("ultimo_prepare", ROOT / "tools/prepare_ultimo_interactions.py")
port = importlib.util.module_from_spec(spec)
spec.loader.exec_module(port)


class PortSafetyTests(unittest.TestCase):
    def test_unique_anchor(self):
        self.assertEqual(port.replace_once("left anchor right", "anchor", "new"), "left new right")
        for source in ("missing", "anchor anchor"):
            with self.assertRaises(ValueError):
                port.replace_once(source, "anchor", "new")

    def test_sections_reject_missing_ambiguous_and_reversed(self):
        self.assertEqual(port.section("before START middle END after", "START", "END"), "START middle ")
        for source in ("missing", "START START END", "END START"):
            with self.assertRaises(ValueError):
                port.section(source, "START", "END")

    def test_identity_is_order_independent(self):
        self.assertEqual(port.fingerprint({"b": "2", "a": "1"}), port.fingerprint({"a": "1", "b": "2"}))

    def test_newline_normalization(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "source.cpp"
            path.write_bytes(b"line\r\nline\r\n")
            self.assertEqual(port.text(path), "line\nline\n")

    def test_destination_cannot_overwrite_inputs_or_existing_tree(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            reference, current = root / "reference", root / "current"
            reference.mkdir()
            current.mkdir()
            for output in (reference, current, root, reference / "nested", current / "nested"):
                with self.assertRaises(ValueError):
                    port.prepare(reference, current, output)

    def test_wrong_reference_creates_no_destination(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            reference, current, output = root / "reference", root / "current", root / "output"
            reference.mkdir()
            current.mkdir()
            for tree in (reference, current):
                (tree / "CMakeLists.txt").write_text("not the reviewed reference", encoding="utf-8")
                (tree / "build.bat").write_text("", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "reviewed reference"):
                port.prepare(reference, current, output)
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
