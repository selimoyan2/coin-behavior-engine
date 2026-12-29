# CBE Sprint 68 — Encrypted Off-Host Governance Backup Architecture

- **Current Status:** `OFFHOST_BACKUP_PREPARATION_COMPLETE_EXTERNAL_CONFIGURATION_REQUIRED` (`CBE_GOV_BACKUP_DEST=False`, `CBE_GOV_BACKUP_KEY_ID=False`).
- **Recommended Storage Class:** S3-compatible object storage with verified **S3 Object Lock (WORM)** & versioning (e.g., Amazon S3 with Object Lock Governance/Compliance mode or Backblaze B2 with Object Lock; Cloudflare R2 Object Lock semantics must be independently verified before purchase).
- **Client-Side Authenticated Encryption:** `age` (X25519 + ChaCha20-Poly1305) or GPG/AES-256-GCM with keys stored strictly off-host (never in Git, never in chat, never alongside encrypted objects).
- **Strict Backup Allowlist:** Canonical model hashes, locked protocol files, economic evidence manifests, `DRAFT_V2`/approved protocol, SQLite Online Backup snapshots, and independent terminal hash checkpoints. Excludes `.env`, private keys, exchange credentials, and unrelated user files.
