from __future__ import annotations

import argparse
import csv
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Sequence

from .archive import create_tarball
from .config import (
    ServiceConfig,
    build_run_name,
    load_env_file,
    load_config,
    render_output_path,
    resolve_aws_environment,
)
from .exporter import read_node_requests
from .sheet import fetch_sheet_csv


@dataclass(frozen=True)
class InventorySummary:
    total_rows: int
    node_count: int
    status_counts: Counter
    role_counts: Counter
    failed_rows: int


def build_exporter_command(
    config: ServiceConfig,
    exporter_script: Path,
    nodes_csv: Path,
    inventory_csv: Path,
    inventory_json: Path,
    download_dir: Path,
    execute: bool,
    skip_tls_verify: bool = False,
) -> list[str]:
    export = config.export
    command = [
        sys.executable,
        str(exporter_script),
        "--nodes",
        str(nodes_csv),
        "--inventory-json",
        str(inventory_json),
        "--inventory-csv",
        str(inventory_csv),
        "--compass-base-url",
        export.compass_base_url,
        "--timeout",
        str(export.timeout_seconds),
        "--system-files-bucket",
        export.system_files_bucket,
        "--system-files-prefix",
        export.system_files_prefix,
        "--system-files-private-prefix",
        export.system_files_private_prefix,
        "--private-sweep-bucket",
        export.private_sweep_bucket,
        "--private-sweep-prefix",
        export.private_sweep_prefix,
    ]

    if export.insecure_skip_tls_verify or skip_tls_verify:
        command.append("--insecure-skip-tls-verify")
    if export.include_private_prefix_sweep:
        command.append("--include-private-prefix-sweep")
    if export.include_node_page_sources:
        command.append("--include-node-page-sources")
    if execute:
        command.extend(["--download-dir", str(download_dir), "--execute"])
    return command


def summarize_inventory(inventory_csv: Path) -> InventorySummary:
    rows = []
    with inventory_csv.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            rows.append(row)

    statuses = Counter(row.get("status", "") for row in rows)
    roles = Counter(row.get("role", "") for row in rows)
    nodes = {row.get("node_id", "") for row in rows if row.get("node_id", "")}
    failed = sum(1 for row in rows if row.get("status", "").endswith("failed"))
    return InventorySummary(
        total_rows=len(rows),
        node_count=len(nodes),
        status_counts=statuses,
        role_counts=roles,
        failed_rows=failed,
    )


def count_node_requests(nodes_csv: Path) -> int:
    return len(read_node_requests(nodes_csv))


def format_operator_report(
    summary: InventorySummary,
    mode: str,
    exporter_exit_code: int,
    nodes_requested: int,
    input_source: str,
    google_sheet_checked: bool,
    compass_checked: bool,
    aws_checked: bool,
    downloads_enabled: bool,
    inventory_csv: Path,
    inventory_json: Path,
    log_file: Path,
    download_dir: Path,
) -> str:
    has_warnings = exporter_exit_code != 0
    title = f"Compass export {mode} {'completed with warnings' if has_warnings else 'complete'}"
    mode_description = "inventory only; no files downloaded" if not downloads_enabled else "inventory plus downloads"
    lines = [
        title,
        f"Mode: {mode} ({mode_description})",
        f"Exporter exit code: {exporter_exit_code}",
        "",
        "What happened:",
        f"- Input: {input_source}",
        f"- Google Sheet: {_google_sheet_check_text(google_sheet_checked)}",
        f"- Compass: {_compass_check_text(compass_checked)}",
        f"- AWS S3: {_aws_check_text(aws_checked)}",
        "",
        "Inventory:",
        f"- Nodes requested: {nodes_requested}",
        f"- Nodes with S3 matches: {summary.node_count}",
        f"- Inventory rows: {summary.total_rows}",
        f"- Statuses: {_format_counter(summary.status_counts)}",
        f"- Roles: {_format_counter(summary.role_counts)}",
        f"- Failed rows: {summary.failed_rows}",
    ]

    note = _inventory_note(summary)
    if note:
        lines.extend(["", f"Review note: {note}"])
    if has_warnings:
        lines.extend(
            [
                "",
                "Warning: Some discovery steps failed; review the log before executing downloads.",
            ]
        )

    lines.extend(
        [
            "",
            "Output files:",
            f"- Inventory CSV: {inventory_csv}",
            f"- Inventory JSON: {inventory_json}",
            f"- Log: {log_file}",
            f"- Downloads: {download_dir if downloads_enabled else 'not run during dry-run'}",
        ]
    )
    return "\n".join(lines)


def should_create_tarball(execute: bool, tarball_requested: bool, download_dir_exists: bool) -> bool:
    return execute and tarball_requested and download_dir_exists


def main(argv: Optional[Sequence[str]] = None) -> int:
    default_exporter_script = Path(__file__).with_name("exporter.py")
    parser = argparse.ArgumentParser(description="Run Compass S3 export jobs from a configured Google Sheet.")
    parser.add_argument("--config", type=Path, default=Path("config.toml"))
    parser.add_argument("--nodes-csv", type=Path, default=None, help="Use a local CSV instead of fetching Google Sheets.")
    parser.add_argument("--exporter-script", type=Path, default=default_exporter_script)
    parser.add_argument("--output-root", type=Path, default=None)
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--run-name", default=None)
    parser.add_argument("--log-file", type=Path, default=None)
    parser.add_argument("--dry-run", action="store_true", help="Inventory only. This is the default unless --execute is set.")
    parser.add_argument("--execute", action="store_true", help="Download files after inventorying them.")
    parser.add_argument("--create-tarball", action="store_true", help="Create a tarball after a successful execute run.")
    parser.add_argument(
        "--insecure-skip-tls-verify",
        action="store_true",
        help="Skip TLS certificate verification for Google Sheet and Compass fetches. Use only for controlled exports.",
    )
    parser.add_argument("--aws-access-key-id", default=None)
    parser.add_argument("--aws-secret-access-key", default=None)
    parser.add_argument("--aws-region", default=None)
    args = parser.parse_args(argv)

    if args.dry_run and args.execute:
        parser.error("Use either --dry-run or --execute, not both")

    config = load_config(args.config if args.config.exists() else None)
    execute = bool(args.execute)
    run_name = args.run_name or build_run_name(config.output.run_name_template)
    output_root = args.output_root or config.output.root_dir
    output_root.mkdir(parents=True, exist_ok=True)

    inventory_csv = render_output_path(output_root, config.output.inventory_csv, run_name)
    inventory_json = render_output_path(output_root, config.output.inventory_json, run_name)
    download_dir = render_output_path(output_root, config.output.download_dir, run_name)
    log_file = args.log_file or render_output_path(output_root, config.output.log_file, run_name)
    nodes_csv = args.nodes_csv or (output_root / f"{run_name}-nodes.csv")

    log_file.parent.mkdir(parents=True, exist_ok=True)
    with log_file.open("w", encoding="utf-8") as log:
        log.write(f"run_name={run_name}\n")
        log.write(f"mode={'execute' if execute else 'dry-run'}\n")
        if args.nodes_csv is None:
            log.write("fetching_google_sheet=true\n")
            try:
                fetch_sheet_csv(
                    config.google_sheet,
                    nodes_csv,
                    timeout=config.export.timeout_seconds,
                    skip_tls_verify=args.insecure_skip_tls_verify or None,
                )
            except Exception as error:
                log.write(f"sheet_fetch_error={error}\n")
                print(f"ERROR: {error}", file=sys.stderr)
                return 1
        else:
            log.write(f"nodes_csv={nodes_csv}\n")

        command = build_exporter_command(
            config,
            args.exporter_script,
            nodes_csv,
            inventory_csv,
            inventory_json,
            download_dir,
            execute,
            skip_tls_verify=args.insecure_skip_tls_verify,
        )
        log.write("command=" + _redacted_command(command) + "\n")
        base_env = load_env_file(args.env_file)
        env = resolve_aws_environment(
            args.aws_access_key_id,
            args.aws_secret_access_key,
            args.aws_region or config.aws.region,
            base_env=base_env,
        )
        result = subprocess.run(command, env=env, text=True, capture_output=True, check=False)
        log.write("stdout:\n" + result.stdout + "\n")
        log.write("stderr:\n" + result.stderr + "\n")
        log.write(f"exit_code={result.returncode}\n")

        if inventory_csv.exists():
            summary = summarize_inventory(inventory_csv)
            nodes_requested = count_node_requests(nodes_csv)
            operator_report = format_operator_report(
                summary,
                mode="execute" if execute else "dry-run",
                exporter_exit_code=result.returncode,
                nodes_requested=nodes_requested,
                input_source=(
                    "Google Sheet CSV fetched and validated"
                    if args.nodes_csv is None
                    else f"Local CSV: {nodes_csv}"
                ),
                google_sheet_checked=args.nodes_csv is None,
                compass_checked=True,
                aws_checked=execute or config.export.include_private_prefix_sweep,
                downloads_enabled=execute,
                inventory_csv=inventory_csv,
                inventory_json=inventory_json,
                log_file=log_file,
                download_dir=download_dir,
            )
            log.write(_format_summary(summary) + "\n")
            log.write(operator_report + "\n")
            print(operator_report)

        tarball_requested = bool(args.create_tarball or config.tarball.enabled)
        if should_create_tarball(execute, tarball_requested, download_dir.exists()):
            tarball_path = render_output_path(output_root, config.tarball.name_template, run_name)
            extra_files = []
            if config.tarball.include_inventory:
                extra_files.extend([inventory_csv, inventory_json])
            if config.tarball.include_logs:
                extra_files.append(log_file)
            create_tarball(tarball_path, download_dir, extra_files=extra_files)
            log.write(f"tarball={tarball_path}\n")
            print(f"tarball={tarball_path}")
        elif execute and tarball_requested:
            log.write("tarball=skipped (downloads directory not found)\n")

    return result.returncode


def _format_summary(summary: InventorySummary) -> str:
    return (
        f"inventory_rows={summary.total_rows} nodes={summary.node_count} "
        f"statuses={dict(sorted(summary.status_counts.items()))} "
        f"roles={dict(sorted(summary.role_counts.items()))} failed_rows={summary.failed_rows}"
    )


def _google_sheet_check_text(checked: bool) -> str:
    if checked:
        return "yes - CSV fetched and required headers validated"
    return "no - local CSV input was used"


def _compass_check_text(checked: bool) -> str:
    if checked:
        return "yes - manifest/page discovery attempted; review warnings for failed nodes"
    return "no"


def _aws_check_text(checked: bool) -> str:
    if checked:
        return "yes - listed/checked objects for private sweeps and /system/files resolution"
    return "no - S3 was not queried in this run"


def _format_counter(counter: Counter) -> str:
    if not counter:
        return "none"
    return ", ".join(f"{key}={value}" for key, value in sorted(counter.items()))


def _inventory_note(summary: InventorySummary) -> str:
    if summary.total_rows == 0:
        return "No S3-backed files were found. Check node visibility, sheet values, and Compass access."
    if set(summary.role_counts) == {"text_sidecar"}:
        return "Only text sidecars were found; no master images, PDFs, or image derivatives were inventoried."
    if not any(role in summary.role_counts for role in ("master_image", "pdf")):
        return "No master images or PDFs were inventoried. Review the role counts before executing downloads."
    return ""


def _redacted_command(command: Sequence[str]) -> str:
    return " ".join(command)


if __name__ == "__main__":
    raise SystemExit(main())