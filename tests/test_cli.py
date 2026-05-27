import csv
import tarfile
import tempfile
import unittest
from pathlib import Path

from compass_export_service.archive import create_tarball
from compass_export_service.cli import (
    build_exporter_command,
    count_node_requests,
    format_operator_report,
    should_create_tarball,
    summarize_inventory,
)
from compass_export_service.config import ServiceConfig


class CompassExportServiceCliTest(unittest.TestCase):
    def test_build_exporter_command_defaults_to_dry_run_inventory_only(self):
        config = ServiceConfig()
        command = build_exporter_command(
            config=config,
            exporter_script=Path("../scripts/export_compass_s3_package.py"),
            nodes_csv=Path("work/nodes.csv"),
            inventory_csv=Path("work/inventory.csv"),
            inventory_json=Path("work/inventory.json"),
            download_dir=Path("work/files"),
            execute=False,
        )

        self.assertIn("--nodes", command)
        self.assertIn("work/nodes.csv", command)
        self.assertIn("--inventory-csv", command)
        self.assertIn("--include-private-prefix-sweep", command)
        self.assertIn("--include-node-page-sources", command)
        self.assertNotIn("--execute", command)
        self.assertNotIn("--download-dir", command)

    def test_build_exporter_command_execute_adds_download_dir(self):
        config = ServiceConfig()
        command = build_exporter_command(
            config=config,
            exporter_script=Path("../scripts/export_compass_s3_package.py"),
            nodes_csv=Path("work/nodes.csv"),
            inventory_csv=Path("work/inventory.csv"),
            inventory_json=Path("work/inventory.json"),
            download_dir=Path("work/files"),
            execute=True,
        )

        self.assertIn("--execute", command)
        self.assertIn("--download-dir", command)
        self.assertIn("work/files", command)

    def test_summarize_inventory_counts_statuses_roles_and_nodes(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            inventory_path = Path(temp_dir) / "inventory.csv"
            with inventory_path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=["node_id", "role", "status", "key"])
                writer.writeheader()
                writer.writerow({"node_id": "1", "role": "pdf", "status": "planned", "key": "a.pdf"})
                writer.writerow({"node_id": "1", "role": "text_sidecar", "status": "planned", "key": "a.xml"})
                writer.writerow({"node_id": "2", "role": "master_image", "status": "download_failed", "key": "b.tif"})

            summary = summarize_inventory(inventory_path)

        self.assertEqual(summary.total_rows, 3)
        self.assertEqual(summary.node_count, 2)
        self.assertEqual(summary.status_counts["planned"], 2)
        self.assertEqual(summary.role_counts["master_image"], 1)
        self.assertEqual(summary.failed_rows, 1)

    def test_count_node_requests_counts_sheet_rows_not_only_inventory_hits(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            nodes_path = Path(temp_dir) / "nodes.csv"
            nodes_path.write_text(
                "Node ID,Ingest Date\n"
                "1,Jul-23\n"
                "2,Jul-23\n"
                "3,Jul-23\n",
                encoding="utf-8",
            )

            self.assertEqual(count_node_requests(nodes_path), 3)

    def test_format_operator_report_explains_dry_run_checks_and_next_files(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            inventory_path = Path(temp_dir) / "inventory.csv"
            with inventory_path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=["node_id", "role", "status", "key"])
                writer.writeheader()
                writer.writerow({"node_id": "1", "role": "text_sidecar", "status": "planned", "key": "a.xml"})

            summary = summarize_inventory(inventory_path)
            report = format_operator_report(
                summary,
                mode="dry-run",
                exporter_exit_code=0,
                nodes_requested=6,
                input_source="Google Sheet CSV fetched and validated",
                google_sheet_checked=True,
                compass_checked=True,
                aws_checked=True,
                downloads_enabled=False,
                inventory_csv=Path("work/inventory.csv"),
                inventory_json=Path("work/inventory.json"),
                log_file=Path("work/run.log"),
                download_dir=Path("work/files"),
            )

        self.assertIn("Compass export dry-run complete", report)
        self.assertIn("Mode: dry-run (inventory only; no files downloaded)", report)
        self.assertIn("Nodes requested: 6", report)
        self.assertIn("Nodes with S3 matches: 1", report)
        self.assertIn("Google Sheet: yes - CSV fetched and required headers validated", report)
        self.assertIn("Compass: yes - manifest/page discovery attempted; review warnings for failed nodes", report)
        self.assertIn("AWS S3: yes - listed/checked objects for private sweeps and /system/files resolution", report)
        self.assertIn("Only text sidecars were found", report)
        self.assertIn("Inventory CSV: work/inventory.csv", report)
        self.assertIn("Downloads: not run during dry-run", report)

    def test_format_operator_report_warns_when_exporter_reported_errors(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            inventory_path = Path(temp_dir) / "inventory.csv"
            with inventory_path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=["node_id", "role", "status", "key"])
                writer.writeheader()
                writer.writerow({"node_id": "1", "role": "text_sidecar", "status": "planned", "key": "a.xml"})

            report = format_operator_report(
                summarize_inventory(inventory_path),
                mode="dry-run",
                exporter_exit_code=1,
                nodes_requested=1,
                input_source="Google Sheet CSV fetched and validated",
                google_sheet_checked=True,
                compass_checked=True,
                aws_checked=True,
                downloads_enabled=False,
                inventory_csv=Path("work/inventory.csv"),
                inventory_json=Path("work/inventory.json"),
                log_file=Path("work/run.log"),
                download_dir=Path("work/files"),
            )

        self.assertIn("Compass export dry-run completed with warnings", report)
        self.assertIn("Exporter exit code: 1", report)
        self.assertIn("Some discovery steps failed; review the log before executing downloads", report)

    def test_create_tarball_includes_downloads_inventory_and_log(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            downloads = root / "files"
            downloads.mkdir()
            (downloads / "a.pdf").write_text("pdf", encoding="utf-8")
            inventory = root / "inventory.csv"
            inventory.write_text("node_id\n1\n", encoding="utf-8")
            log = root / "run.log"
            log.write_text("started\n", encoding="utf-8")
            tarball = root / "package.tar.gz"

            create_tarball(tarball, downloads, extra_files=[inventory, log])

            with tarfile.open(tarball, "r:gz") as handle:
                names = sorted(handle.getnames())

        self.assertEqual(names, ["files/a.pdf", "inventory.csv", "run.log"])

    def test_should_create_tarball_when_requested_and_downloads_exist(self):
        should_create = should_create_tarball(
            execute=True,
            tarball_requested=True,
            download_dir_exists=True,
        )

        self.assertTrue(should_create)

    def test_should_not_create_tarball_without_downloads(self):
        should_create = should_create_tarball(
            execute=True,
            tarball_requested=True,
            download_dir_exists=False,
        )

        self.assertFalse(should_create)


if __name__ == "__main__":
    unittest.main()