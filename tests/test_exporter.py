import tempfile
import unittest
from pathlib import Path
from unittest.mock import sentinel, patch

from compass_export_service.exporter import (
    InventoryRow,
    _extract_s3_urls,
    build_ssl_context,
    read_node_requests,
    resolve_system_file_rows_with_s3,
)


class FakeS3Client:
    def __init__(self, existing_keys):
        self.existing_keys = set(existing_keys)

    def head_object(self, Bucket, Key):
        if (Bucket, Key) in self.existing_keys:
            return {}
        error = Exception("not found")
        error.response = {"Error": {"Code": "404"}}
        raise error


class CompassExporterTest(unittest.TestCase):
    def test_reads_hampshire_sheet_columns(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            csv_path = Path(temp_dir) / "nodes.csv"
            csv_path.write_text(
                "Node ID,Type,Original Files,Ingest Date,Compass Link,Notes\n"
                "49526,PDF,1,Jul-23,https://compass.fivecolleges.edu/node/49526,ok\n",
                encoding="utf-8",
            )

            requests = read_node_requests(csv_path)

        self.assertEqual(requests[0].node_id, "49526")
        self.assertEqual(requests[0].ingest_date, "Jul-23")
        self.assertEqual(requests[0].label, "PDF")

    def test_extracts_encoded_iiif_source_url(self):
        urls = _extract_s3_urls(
            "https://compass.fivecolleges.edu/cantaloupe/iiif/2/"
            "https%3A%2F%2Fcompass.fivecolleges.edu%2Fsystem%2Ffiles%2Fexample.tif/info.json"
        )

        self.assertIn("https://compass.fivecolleges.edu/system/files/example.tif", urls)

    def test_resolves_system_files_to_private_prefix_when_public_missing(self):
        row = InventoryRow(
            node_id="1",
            ingest_date="",
            label="",
            manifest_url="",
            bucket="compass-prod-i2-files",
            key="s3fs-public/example.tif",
            role="master_image",
            source_url="https://compass.fivecolleges.edu/system/files/example.tif",
        )
        s3 = FakeS3Client({("compass-prod-i2-files", "s3fs-private/example.tif")})

        resolve_system_file_rows_with_s3([row], s3, "s3fs-public/", ("s3fs-private/",))

        self.assertEqual(row.key, "s3fs-private/example.tif")

    def test_build_ssl_context_uses_certifi_for_verified_compass_fetches(self):
        with patch("compass_export_service.exporter.certifi.where", return_value="/tmp/certifi.pem"):
            with patch("compass_export_service.exporter.ssl.create_default_context", return_value=sentinel.context) as create_context:
                context = build_ssl_context(skip_tls_verify=False)

        self.assertIs(context, sentinel.context)
        create_context.assert_called_once_with(cafile="/tmp/certifi.pem")


if __name__ == "__main__":
    unittest.main()