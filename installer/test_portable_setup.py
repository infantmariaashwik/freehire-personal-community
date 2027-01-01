import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("portable_setup", Path(__file__).with_name("portable-setup.py"))
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)


class SetupTests(unittest.TestCase):
    def test_existing_board(self):
        with patch.object(setup, "board_status", return_value="active"), patch.object(setup.subprocess, "run") as run:
            setup.ensure_board()
            run.assert_not_called()

    def test_register_board(self):
        with patch.object(setup, "board_status", side_effect=["", "active"]), patch.object(setup.subprocess, "run") as run:
            setup.ensure_board()
            run.assert_called_once()
            self.assertIn("--board=fr-product", run.call_args.args[0])
            self.assertIn("--apply", run.call_args.args[0])

    def test_inactive_board(self):
        with patch.object(setup, "board_status", return_value="pending"), patch.object(setup.subprocess, "run") as run:
            with self.assertRaises(RuntimeError):
                setup.ensure_board()
            run.assert_not_called()

    def test_visibility_skips_enabled(self):
        with patch.object(setup, "req", return_value={"editDocumentsByFunction": True}) as request:
            setup.enable_visibility()
            request.assert_called_once_with("/experimental-features")

    def test_visibility_enables_first_time(self):
        with patch.object(setup, "req", side_effect=[{"editDocumentsByFunction": False}, {"editDocumentsByFunction": True}]) as request:
            setup.enable_visibility()
            request.assert_called_with("/experimental-features", {"editDocumentsByFunction": True})

    def test_index_creates_and_marks(self):
        with tempfile.TemporaryDirectory() as path, patch.object(setup, "STATE", Path(path)), patch.object(setup, "index_exists", side_effect=[False, True]), patch.object(setup.subprocess, "run") as run:
            setup.ensure_index()
            run.assert_called_once()
            self.assertTrue((Path(path)/"bootstrap-index-ready").exists())

    def test_existing_index_not_rebuilt(self):
        with tempfile.TemporaryDirectory() as path, patch.object(setup, "STATE", Path(path)), patch.object(setup, "index_exists", return_value=True), patch.object(setup.subprocess, "run") as run:
            setup.ensure_index()
            run.assert_not_called()
            self.assertTrue((Path(path)/"bootstrap-index-ready").exists())


if __name__ == "__main__":
    unittest.main()
