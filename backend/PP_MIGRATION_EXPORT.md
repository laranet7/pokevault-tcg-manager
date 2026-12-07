# PokeVault → Personal Platform (v1)

Local database operator tool only; no HTTP endpoint, login credentials or API tokens exported. Use only for collections you own or are explicitly authorized to migrate. The source database transaction is repeatable-read/read-only. Avoid modifying images during export because files and database do not share a transaction.

With PokeVault database running, from repository root (PowerShell):

```powershell
git checkout feature/pp-migration-export
docker compose build backend
docker compose run --rm --no-deps -v "${PWD}:/export" backend python -m app.export_personal_platform --username "YOUR_POKEVAULT_USERNAME" --output /export/pokevault-export.zip
```

Use `--include-unowned 12 34` only for explicitly authorized ownerless collection IDs. Existing output is never overwritten. A failed export removes its temporary file. Keep the ZIP private. Ensure sufficient free disk space for the temporary ZIP and the destination PP storage. Do not commit the ZIP to Git.

## Format

ZIP v1 contains manifest.json (format: pokevault-personal-platform, version: 1) and images/{card_id}/{large|small}.bin. Monetary decimals are strings, dates ISO 8601, IDs refer to source records. Both local image sizes are included when present, with byte count and SHA-256; no downloads from providers. Missing referenced images are reported. Package includes owned collections, distinct cards, inventory rows, historical price snapshots, and counts/roles of memberships, not identities or credentials. Raw provider payloads are excluded; source sale_status is exported as legacy data but PP does not implement its workflow.

Limits: 1 GiB compressed, 1 GiB expanded, 32 MiB manifest, 5 MiB per image, 500 collections, 20,000 cards/items each, 200,000 snapshots. If exceeded, fail without truncation. Use PP's preview to inspect before import; actual import, normalization of historical amounts, and round-trip checks are a subsequent step.

Status: implementation only; no production data accessed, no database export or automated tests run in this chat.
