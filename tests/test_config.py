import os
import tempfile
import unittest
from pathlib import Path

from compass_export_service.config import (
    build_run_name,
    load_env_file,
    load_config,
    resolve_aws_environment,
    validate_sheet_headers,
)
from compass_export_service.sheet import build_google_sheet_csv_url


class CompassExportServiceConfigTest(unittest.TestCase):
    def test_load_config_defines_google_sheet_columns_and_tarball_preferences(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "config.toml"
            config_path.write_text(
                "[google_sheet]\n"
                "spreadsheet_id = 'sheet-id-123'\n"
                "worksheet_gid = '456'\n"
                "\n"
                "[google_sheet.columns]\n"
                "node_id = 'Node ID'\n"
                "ingest_date = 'Ingest Date'\n"
                "expected_originals = 'Original Files'\n"
                "\n"
                "[output]\n"
                "root_dir = 'exports/production'\n"
                "run_name_template = 'hampshire-{date}'\n"
                "\n"
                "[tarball]\n"
                "enabled = true\n"
                "name_template = '{run_name}.tar.gz'\n",
                encoding="utf-8",
            )

            config = load_config(config_path)

        self.assertEqual(config.google_sheet.spreadsheet_id, "sheet-id-123")
        self.assertEqual(config.google_sheet.worksheet_gid, "456")
        self.assertEqual(config.google_sheet.columns.node_id, "Node ID")
        self.assertEqual(config.google_sheet.columns.ingest_date, "Ingest Date")
        self.assertEqual(config.output.root_dir, Path("exports/production"))
        self.assertTrue(config.tarball.enabled)
        self.assertEqual(config.tarball.name_template, "{run_name}.tar.gz")

    def test_validate_sheet_headers_reports_required_columns(self):
        config = load_config(None)

        missing = validate_sheet_headers(["Node ID", "Type", "Compass Link"], config.google_sheet.columns)

        self.assertEqual(missing, ["Ingest Date"])

    def test_build_google_sheet_csv_url_uses_sheet_id_and_gid(self):
        url = build_google_sheet_csv_url(spreadsheet_id="abc123", worksheet_gid="987")

        self.assertEqual(
            url,
            "https://docs.google.com/spreadsheets/d/abc123/export?format=csv&gid=987",
        )

    def test_build_run_name_uses_utc_date_token(self):
        run_name = build_run_name("hampshire-{date}", now_iso="2026-05-27T12:30:00Z")

        self.assertEqual(run_name, "hampshire-20260527")

    def test_resolve_aws_environment_prefers_cli_without_logging_secret_values(self):
        env = {"AWS_ACCESS_KEY_ID": "from-env", "AWS_SECRET_ACCESS_KEY": "from-env-secret"}

        resolved = resolve_aws_environment(
            access_key_id="from-cli",
            secret_access_key="from-cli-secret",
            region="us-east-1",
            base_env=env,
        )

        self.assertEqual(resolved["AWS_ACCESS_KEY_ID"], "from-cli")
        self.assertEqual(resolved["AWS_SECRET_ACCESS_KEY"], "from-cli-secret")
        self.assertEqual(resolved["AWS_REGION"], "us-east-1")
        self.assertEqual(env["AWS_ACCESS_KEY_ID"], "from-env")

    def test_load_env_file_adds_values_without_overwriting_existing_env(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            env_path = Path(temp_dir) / ".env"
            env_path.write_text(
                "AWS_ACCESS_KEY_ID=file-key\n"
                "AWS_SECRET_ACCESS_KEY='file-secret'\n"
                "AWS_REGION=us-east-1\n",
                encoding="utf-8",
            )

            env = load_env_file(env_path, base_env={"AWS_ACCESS_KEY_ID": "existing-key"})

        self.assertEqual(env["AWS_ACCESS_KEY_ID"], "existing-key")
        self.assertEqual(env["AWS_SECRET_ACCESS_KEY"], "file-secret")
        self.assertEqual(env["AWS_REGION"], "us-east-1")


if __name__ == "__main__":
    unittest.main()