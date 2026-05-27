# Compass Export Service

Standalone production wrapper for exporting Compass/Islandora-backed files from the `compass-prod-i2-files` S3 bucket. It is separate from the ArchivesSpace, Preservica, and web-app prototype code.

The service can pull a node list from a Google Sheet CSV export or from a local CSV, build an inventory, optionally download the files, write a run log, and package the result as a tarball.

## Setup

```sh
cd compass-export-service
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
cp .env.example .env
cp config.example.toml config.toml
```

Put AWS credentials in your shell environment or in `.env`. The service reads `.env` from the current directory by default. Do not commit `.env`, logs, downloads, exports, or tarballs.

Required AWS values:

```sh
export AWS_ACCESS_KEY_ID="..."
export AWS_SECRET_ACCESS_KEY="..."
export AWS_REGION="us-east-1"
```

You can also pass credentials as command line flags for one-off use:

```sh
compass-export-service --config config.toml --dry-run \
  --aws-access-key-id "..." \
  --aws-secret-access-key "..."
```

Environment variables are preferred because they are less likely to appear in shell history.

Use a different env file when needed:

```sh
compass-export-service --config config.toml --env-file /secure/path/hampshire.env --dry-run
```

If Python reports `CERTIFICATE_VERIFY_FAILED` while fetching Google Sheets, first reinstall the package so the `certifi` certificate bundle is available:

```sh
python -m pip install -e .
```

For a controlled export where the local certificate store still cannot verify HTTPS, use the explicit TLS override:

```sh
compass-export-service --config config.toml --dry-run --insecure-skip-tls-verify
```

The same behavior can be configured for sheet fetches only:

```toml
[google_sheet]
insecure_skip_tls_verify = true
```

## Google Sheet

The sheet must be readable as CSV. The simplest approach is to use `File > Share > Publish to web` for the specific worksheet, or provide an explicit Google Sheets CSV export URL in `config.toml`.

Configure either:

```toml
[google_sheet]
spreadsheet_id = "1abc..."
worksheet_gid = "0"
```

or:

```toml
[google_sheet]
csv_url = "https://docs.google.com/spreadsheets/d/.../export?format=csv&gid=0"
```

Required columns:

| Column | Purpose |
| --- | --- |
| `Node ID` | Compass/Drupal node ID to export. |
| `Ingest Date` | Ingest month/date used to find private S3 sidecars under month prefixes. Values like `2023-07`, `Jul-23`, `Dec 2023`, and `August 2023` are supported. |

Recommended optional columns:

| Column | Purpose |
| --- | --- |
| `Original Files` | Expected count from the source plan, used for human review against dry-run stats. |
| `Type` | Label copied into inventory rows. |
| `Compass Link` | Human reference back to the Compass object. |
| `Notes` | Operator notes. |
| `source_url` or `source_urls` | Supplemental direct S3, `/system/files`, or IIIF source URLs when a node page or manifest is incomplete. Multiple URLs can be separated by `|`, `;`, comma, or new lines. |

Column names can be changed in `[google_sheet.columns]` in `config.toml`.

## Dry Run

Run dry-run first. It is not just a Google Sheet validation step: it builds a real inventory without downloading files.

```sh
compass-export-service --config config.toml --dry-run
```

Use a local CSV instead of Google Sheets:

```sh
compass-export-service --config config.toml --nodes-csv path/to/nodes.csv --dry-run
```

Dry-run output includes:

- an operator report describing which systems were checked
- inventory CSV
- inventory JSON
- run log
- summary counts by status and role

During dry-run, the service:

- fetches the Google Sheet CSV and validates the required headers, unless `--nodes-csv` is used
- fetches Compass manifests for each node
- fetches Compass node pages when `include_node_page_sources = true`
- queries AWS S3 when `include_private_prefix_sweep = true`, which is the default, to list private sidecar candidates and resolve `/system/files` URLs against public/private prefixes
- does not download file bodies and does not create a tarball

If dry-run returns only `text_sidecar` rows, it means the run found OCR/XML/HTML/text companions but did not inventory master images or PDFs. Review the inventory CSV before executing downloads.

By default, outputs are written under `exports/compass-export-service/` with names based on `[output].run_name_template`.

## Execute

After reviewing the dry-run inventory, run with `--execute` to download the objects.

```sh
compass-export-service --config config.toml --execute
```

To package the downloaded files, inventories, and log:

```sh
compass-export-service --config config.toml --execute --create-tarball
```

Tarball behavior is also configurable:

```toml
[tarball]
enabled = true
name_template = "{run_name}.tar.gz"
include_inventory = true
include_logs = true
```

The direct exporter is also available for lower-level use:

```sh
compass-exporter --nodes nodes.csv --inventory-csv inventory.csv --inventory-json inventory.json --include-node-page-sources --include-private-prefix-sweep
```

## Configuration

Start from `config.example.toml`. Important sections:

- `[google_sheet]`: source spreadsheet or CSV export URL.
- `[google_sheet.columns]`: exact sheet header names.
- `[export]`: Compass URL, S3 bucket/prefix settings, timeout, and source discovery toggles.
- `[output]`: run directory and naming templates.
- `[tarball]`: package creation settings.
- `[aws]`: default AWS region and env variable names.

Run names support `{date}` as `YYYYMMDD` and `{datetime}` as `YYYYMMDDTHHMMSSZ`.

## Logs And Inventory

Each service run writes a log containing the run name, mode, source CSV, redacted exporter command, exporter stdout/stderr, exit code, summary counts, and tarball path when created.

Inventory rows include:

- `node_id`
- `ingest_date`
- `label`
- `manifest_url`
- `bucket`
- `key`
- `role`
- `source_url`
- `status`
- `local_path`
- `sha256`
- `message`

Roles are heuristic: `master_image`, `pdf`, `image_derivative`, `thumbnail`, `text_sidecar`, or `unknown`. Review dry-run output before assuming every inventoried row is a deliverable original.

## Security And Hardening

Before distributing this to other operators, use these controls:

- Create an AWS IAM user or role with read-only access limited to `compass-prod-i2-files` and the needed prefixes. Do not use administrative credentials.
- Prefer short-lived credentials or SSO/session-based credentials when available.
- Never commit `.env`, downloaded files, logs, inventories containing restricted paths, or tarballs.
- Run `--dry-run` first and compare inventory counts to the `Original Files` column before `--execute`.
- Keep generated logs with the package so failures, missing nodes, and download errors are auditable.
- Verify tarballs after creation and keep the inventory JSON/CSV with SHA-256 hashes for fixity review.
- Treat private Google Sheets as sensitive. If public CSV publishing is not acceptable, add service-account based fetching before distributing broadly.
- Confirm recipient storage format and filesystem constraints before export: tarball vs loose files, max path length, disk format, encryption, and delivery chain of custody.
- Ask the receiving institution whether derivatives, text sidecars, and thumbnails should be included or filtered from the final package.

## Tests

```sh
cd compass-export-service
PYTHONPATH=. python3 -m unittest discover -s tests
```
# compass-export-service
