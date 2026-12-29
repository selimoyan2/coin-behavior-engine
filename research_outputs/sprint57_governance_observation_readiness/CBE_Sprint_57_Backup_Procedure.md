# COIN BEHAVIOR ENGINE — GOVERNANCE BACKUP PROCEDURE (SPRINT 57)

> **Status:** `PROCEDURE_READY_PENDING_OPERATOR_AUTHORIZATION` (`REAL_BACKUP_CREATED = FALSE`)

## 1. Authorized Execution Steps (Only After Separate Operator Authorization)
1. Verify `git rev-parse research/sprint53-1-formal-protocol-lock` == `169fadc62a692293b3f7fa0adca56ac0bfceaf1f` and both lock checksums (`155f116d4f5e8dfc00491b655c94d9705aa435b935888f826da704ddb4cd6af2`, `754f970dd6c1b39a8b78dcb28985f431eafd3971d763f1941150089191653678`).
2. Create an offline encrypted Git bundle containing `research/sprint53-1-formal-protocol-lock` and its ancestor protocol/model commits (excluding secrets and protected OHLCV), or push `research/sprint53-1-formal-protocol-lock` to an access-controlled private backup remote (NEVER merge into `main`, NEVER trigger Coolify).
3. Restore into a clean temporary clone, verify commit SHA, verify all SHA-256 lock manifests, and confirm `CBE-NG-0.2.0-RESEARCH-CANDIDATE` (`242432c292eb48a3a6d1fb7f80428685ee2186fb0d5dd7a2cf74df99731044fa`) and `NG-FEAT-1.0.0` (`074e942c10627c011fc48c28cc6e2dc2df349f8f17ee4671bbe3f65fb1b51073`) are intact.
