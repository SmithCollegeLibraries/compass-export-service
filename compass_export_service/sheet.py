from __future__ import annotations

import csv
import ssl
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .config import GoogleSheetConfig, validate_sheet_headers


def build_google_sheet_csv_url(spreadsheet_id: str, worksheet_gid: str = "0") -> str:
    query = urlencode({"format": "csv", "gid": worksheet_gid})
    return f"https://docs.google.com/spreadsheets/d/{spreadsheet_id}/export?{query}"


def resolve_sheet_csv_url(config: GoogleSheetConfig) -> str:
    if config.csv_url:
        return config.csv_url
    if not config.spreadsheet_id:
        raise ValueError("google_sheet.spreadsheet_id or google_sheet.csv_url is required")
    return build_google_sheet_csv_url(config.spreadsheet_id, config.worksheet_gid)


def fetch_sheet_csv(
    config: GoogleSheetConfig,
    destination: Path,
    timeout: int = 30,
    skip_tls_verify: bool | None = None,
) -> Path:
    url = resolve_sheet_csv_url(config)
    request = Request(url, headers={"User-Agent": "compass-export-service/0.1"})
    ssl_context = _build_ssl_context(config.insecure_skip_tls_verify if skip_tls_verify is None else skip_tls_verify)
    with urlopen(request, timeout=timeout, context=ssl_context) as response:
        body = response.read().decode("utf-8-sig")

    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(body, encoding="utf-8")
    headers = _read_headers(destination)
    missing = validate_sheet_headers(headers, config.columns)
    if missing:
        raise ValueError("Google Sheet is missing required columns: " + ", ".join(missing))
    return destination


def _build_ssl_context(skip_tls_verify: bool):
    if skip_tls_verify:
        return ssl._create_unverified_context()
    try:
        import certifi
    except ImportError:
        return None
    return ssl.create_default_context(cafile=certifi.where())


def _read_headers(path: Path) -> list[str]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle)
        for row in reader:
            if any(cell.strip() for cell in row):
                return row
    return []