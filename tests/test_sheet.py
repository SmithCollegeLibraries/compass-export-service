import tempfile
import unittest
from pathlib import Path
from unittest.mock import sentinel, patch

from compass_export_service.config import GoogleSheetConfig, load_config
from compass_export_service.sheet import fetch_sheet_csv


class FakeResponse:
    def __init__(self, body: str):
        self.body = body.encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def read(self):
        return self.body


class CompassExportServiceSheetTest(unittest.TestCase):
    def test_load_config_reads_google_sheet_tls_preference(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "config.toml"
            config_path.write_text(
                "[google_sheet]\n"
                "csv_url = 'https://example.test/sheet.csv'\n"
                "insecure_skip_tls_verify = true\n",
                encoding="utf-8",
            )

            config = load_config(config_path)

        self.assertTrue(config.google_sheet.insecure_skip_tls_verify)

    def test_fetch_sheet_csv_can_use_unverified_tls_context_when_configured(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            destination = Path(temp_dir) / "nodes.csv"
            config = GoogleSheetConfig(
                csv_url="https://example.test/sheet.csv",
                insecure_skip_tls_verify=True,
            )
            with patch("compass_export_service.sheet.ssl._create_unverified_context", return_value=sentinel.context):
                with patch("compass_export_service.sheet.urlopen", return_value=FakeResponse("Node ID,Ingest Date\n1,Jul-23\n")) as urlopen:
                    fetch_sheet_csv(config, destination)

            _args, kwargs = urlopen.call_args
            body = destination.read_text(encoding="utf-8")

        self.assertIs(kwargs["context"], sentinel.context)
        self.assertEqual(body, "Node ID,Ingest Date\n1,Jul-23\n")


if __name__ == "__main__":
    unittest.main()