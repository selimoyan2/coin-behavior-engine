# CBE Sprint 69 — Off-Host Immutable Backup Provider Comparison (Official Docs, 2026-12-29)

| Provider | True Irreversible WORM Object Lock | Governance & Compliance Modes | Legal Hold | S3-Compatible API | Recommendation |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Backblaze B2 Object Lock** | Yes (cannot disable once enabled on bucket) | Yes (Governance + Compliance, 1–3000 days) | Yes | Yes (Native B2 + S3 API) | **PRIMARY RECOMMENDATION** (low cost, simple least-privilege app keys, true WORM) |
| **Amazon S3 Object Lock** | Yes (requires S3 Versioning; cannot disable) | Yes (Governance + Compliance) | Yes | Native S3 API | **FALLBACK RECOMMENDATION** (enterprise IAM upload-only vs restore-only separation) |
| **Cloudflare R2 Bucket Locks** | Prefix/time-based lock rules (up to 1000 rules) | No strict AWS-style Governance vs Compliance split | Via indefinite rules | S3-Compatible API | Not recommended as primary for strict WORM governance |
| **Self-Hosted Off-Host Server** | No hardware/provider WORM unless ZFS/immutable FS hardened | Custom | Custom | Custom | Higher ops burden; not recommended |

*Workload Estimate Assumptions (Not a guaranteed invoice):* < 1 GB governance backups + checkpoints/month, ~100–500 PUT/GET requests/month, infrequent isolated restore tests. Backblaze B2 & Amazon S3 both remain very low cost at < 1 GB, subject to current provider minimum storage/retention billing rules.
