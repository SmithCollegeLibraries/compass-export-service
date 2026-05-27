from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping, Optional, Sequence


@dataclass(frozen=True)
class SheetColumns:
    node_id: str = "Node ID"
    ingest_date: str = "Ingest Date"
    expected_originals: str = "Original Files"
    type: str = "Type"
    compass_link: str = "Compass Link"
    notes: str = "Notes"


@dataclass(frozen=True)
class GoogleSheetConfig:
    spreadsheet_id: str = ""
    worksheet_gid: str = "0"
    csv_url: str = ""
    insecure_skip_tls_verify: bool = False
    columns: SheetColumns = field(default_factory=SheetColumns)


@dataclass(frozen=True)
class ExportConfig:
    compass_base_url: str = "https://compass.fivecolleges.edu"
    timeout_seconds: int = 30
    include_private_prefix_sweep: bool = True
    include_node_page_sources: bool = True
    insecure_skip_tls_verify: bool = False
    system_files_bucket: str = "compass-prod-i2-files"
    system_files_prefix: str = "s3fs-public/"
    system_files_private_prefix: str = "s3fs-private/"
    private_sweep_bucket: str = "compass-prod-i2-files"
    private_sweep_prefix: str = "s3fs-private/"


@dataclass(frozen=True)
class OutputConfig:
    root_dir: Path = Path("exports/compass-export-service")
    run_name_template: str = "compass-export-{date}"
    log_file: str = "{run_name}.log"
    inventory_csv: str = "{run_name}-inventory.csv"
    inventory_json: str = "{run_name}-inventory.json"
    download_dir: str = "{run_name}-files"


@dataclass(frozen=True)
class TarballConfig:
    enabled: bool = False
    name_template: str = "{run_name}.tar.gz"
    include_inventory: bool = True
    include_logs: bool = True


@dataclass(frozen=True)
class AwsConfig:
    region: str = "us-east-1"
    access_key_id_env: str = "AWS_ACCESS_KEY_ID"
    secret_access_key_env: str = "AWS_SECRET_ACCESS_KEY"


@dataclass(frozen=True)
class ServiceConfig:
    google_sheet: GoogleSheetConfig = field(default_factory=GoogleSheetConfig)
    export: ExportConfig = field(default_factory=ExportConfig)
    output: OutputConfig = field(default_factory=OutputConfig)
    tarball: TarballConfig = field(default_factory=TarballConfig)
    aws: AwsConfig = field(default_factory=AwsConfig)


def load_config(path: Optional[Path]) -> ServiceConfig:
    if path is None:
        return ServiceConfig()

    data = tomllib.loads(path.read_text(encoding="utf-8"))
    google_sheet_data = data.get("google_sheet", {})
    columns_data = google_sheet_data.get("columns", {})
    output_data = data.get("output", {})
    return ServiceConfig(
        google_sheet=GoogleSheetConfig(
            spreadsheet_id=str(google_sheet_data.get("spreadsheet_id", "")),
            worksheet_gid=str(google_sheet_data.get("worksheet_gid", "0")),
            csv_url=str(google_sheet_data.get("csv_url", "")),
            insecure_skip_tls_verify=bool(google_sheet_data.get("insecure_skip_tls_verify", False)),
            columns=SheetColumns(**_known_values(columns_data, SheetColumns)),
        ),
        export=ExportConfig(**_known_values(data.get("export", {}), ExportConfig)),
        output=OutputConfig(
            root_dir=Path(output_data.get("root_dir", "exports/compass-export-service")),
            run_name_template=str(output_data.get("run_name_template", "compass-export-{date}")),
            log_file=str(output_data.get("log_file", "{run_name}.log")),
            inventory_csv=str(output_data.get("inventory_csv", "{run_name}-inventory.csv")),
            inventory_json=str(output_data.get("inventory_json", "{run_name}-inventory.json")),
            download_dir=str(output_data.get("download_dir", "{run_name}-files")),
        ),
        tarball=TarballConfig(**_known_values(data.get("tarball", {}), TarballConfig)),
        aws=AwsConfig(**_known_values(data.get("aws", {}), AwsConfig)),
    )


def validate_sheet_headers(headers: Sequence[str], columns: SheetColumns) -> list[str]:
    normalized_headers = {_normalize_header(header) for header in headers}
    required = [columns.node_id, columns.ingest_date]
    return [column for column in required if _normalize_header(column) not in normalized_headers]


def build_run_name(template: str, now_iso: Optional[str] = None) -> str:
    if now_iso:
        now = datetime.fromisoformat(now_iso.replace("Z", "+00:00"))
    else:
        now = datetime.now(timezone.utc)
    token = now.strftime("%Y%m%d")
    return template.format(date=token, datetime=now.strftime("%Y%m%dT%H%M%SZ"))


def resolve_aws_environment(
    access_key_id: Optional[str],
    secret_access_key: Optional[str],
    region: Optional[str],
    base_env: Optional[Mapping[str, str]] = None,
) -> dict[str, str]:
    resolved = dict(base_env or os.environ)
    if access_key_id:
        resolved["AWS_ACCESS_KEY_ID"] = access_key_id
    if secret_access_key:
        resolved["AWS_SECRET_ACCESS_KEY"] = secret_access_key
    if region:
        resolved["AWS_REGION"] = region
    return resolved


def load_env_file(path: Path, base_env: Optional[Mapping[str, str]] = None, override: bool = False) -> dict[str, str]:
    resolved = dict(base_env or os.environ)
    if not path.exists():
        return resolved

    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, raw_value = stripped.split("=", 1)
        key = key.strip()
        value = _unquote_env_value(raw_value.strip())
        if key and (override or key not in resolved):
            resolved[key] = value
    return resolved


def render_output_path(root_dir: Path, template: str, run_name: str) -> Path:
    return root_dir / template.format(run_name=run_name)


def _known_values(data: Mapping[str, object], cls) -> dict[str, object]:
    allowed = set(cls.__dataclass_fields__.keys())
    return {key: value for key, value in data.items() if key in allowed}


def _normalize_header(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip().lower())


def _unquote_env_value(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
        return value[1:-1]
    return value