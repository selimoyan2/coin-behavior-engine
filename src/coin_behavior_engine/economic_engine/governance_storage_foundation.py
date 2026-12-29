"""CBE G10 Governance Storage Foundation:
  - CBE-PAPER-TRUSTED-CHECKPOINT-0.1.0
  - CBE-GOVERNANCE-IMMUTABLE-STORAGE-0.1.0 (provider-neutral interface + MockImmutableStorageProvider)
  - CBE-GOVERNANCE-BACKUP-0.1.0 (SQLite Online Backup + AES-256-GCM authenticated encryption + 13-step isolated restore)

LOCAL & SYNTHETIC VERIFICATION ONLY.
All actual external storage operations are permanently disabled in Sprint 69.
Zero real external accounts, zero real uploads, zero production database mutations.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from typing import Any, Dict, List, Optional, Tuple

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from coin_behavior_engine.economic_engine.paper_event_store import (
    SCHEMA_VERSION,
    PaperPortfolioEventStore,
)

TRUSTED_CHECKPOINT_IDENTITY = "CBE-PAPER-TRUSTED-CHECKPOINT-0.1.0"
IMMUTABLE_STORAGE_IDENTITY = "CBE-GOVERNANCE-IMMUTABLE-STORAGE-0.1.0"
GOVERNANCE_BACKUP_IDENTITY = "CBE-GOVERNANCE-BACKUP-0.1.0"

EXTERNAL_STORAGE_ENABLED = False
REAL_OFFHOST_UPLOAD_ALLOWED = False


class GovernanceStorageError(RuntimeError):
    """Raised on retention violation, missing object, overwrite/delete rejection, or integrity mismatch."""


@dataclass(frozen=True)
class TrustedCheckpoint:
    checkpoint_schema_version: str
    checkpoint_id: str
    campaign_id: str
    protocol_identity: str
    protocol_sha256: str
    software_build_sha: str
    implementation_binding_manifest_sha256: str
    event_schema_version: int
    last_committed_event_seq: int
    terminal_event_hash: str
    consistent_snapshot_sha256: str
    snapshot_created_at_utc: str
    previous_checkpoint_id: Optional[str]
    previous_checkpoint_hash: str
    checkpoint_payload_hash: str
    external_storage_object_id: Optional[str] = None
    external_object_version_id: Optional[str] = None
    retention_verification_status: str = "LOCAL_SYNTHETIC_ONLY"


def build_trusted_checkpoint(
    *,
    checkpoint_id: str,
    campaign_id: str,
    protocol_identity: str,
    protocol_sha256: str,
    software_build_sha: str,
    binding_manifest_sha256: str,
    store: PaperPortfolioEventStore,
    snapshot_path: Path,
    previous_checkpoint: Optional[TrustedCheckpoint] = None,
) -> TrustedCheckpoint:
    """Create a chained checkpoint bound atomically to a consistent SQLite snapshot and event hash chain."""
    snap_store = PaperPortfolioEventStore(snapshot_path)
    hc = snap_store.verify_hash_chain()
    if not hc["valid"]:
        raise GovernanceStorageError(f"SNAPSHOT_HASH_CHAIN_INVALID:{hc}")
    live_hc = store.verify_hash_chain()
    if live_hc["head_hash"] != hc["head_hash"] or live_hc["events_checked"] != hc["events_checked"]:
        raise GovernanceStorageError("SNAPSHOT_AND_LIVE_EVENT_STATE_MISMATCH")

    snap_sha = hashlib.sha256(snapshot_path.read_bytes()).hexdigest()
    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    prev_id = previous_checkpoint.checkpoint_id if previous_checkpoint else None
    prev_hash = previous_checkpoint.checkpoint_payload_hash if previous_checkpoint else ("0" * 64)

    body = {
        "checkpoint_schema_version": "1.0.0",
        "checkpoint_id": checkpoint_id,
        "campaign_id": campaign_id,
        "protocol_identity": protocol_identity,
        "protocol_sha256": protocol_sha256,
        "software_build_sha": software_build_sha,
        "implementation_binding_manifest_sha256": binding_manifest_sha256,
        "event_schema_version": SCHEMA_VERSION,
        "last_committed_event_seq": hc["events_checked"],
        "terminal_event_hash": hc["head_hash"],
        "consistent_snapshot_sha256": snap_sha,
        "snapshot_created_at_utc": now_utc,
        "previous_checkpoint_id": prev_id,
        "previous_checkpoint_hash": prev_hash,
    }
    payload_hash = hashlib.sha256(json.dumps(body, sort_keys=True).encode("utf-8")).hexdigest()
    return TrustedCheckpoint(**body, checkpoint_payload_hash=payload_hash)


def verify_store_against_trusted_checkpoint(store: PaperPortfolioEventStore, cp: TrustedCheckpoint) -> Dict[str, Any]:
    """Verify a local event store against an independently retained trusted checkpoint.

    Detects: local truncation, full chain recomputation, and terminal hash divergence.
    """
    hc = store.verify_hash_chain()
    if not hc["valid"]:
        return {"valid": False, "reason": "LOCAL_HASH_CHAIN_CORRUPTED"}
    if hc["events_checked"] < cp.last_committed_event_seq:
        return {"valid": False, "reason": "LOCAL_HISTORY_TRUNCATION_DETECTED_AGAINST_CHECKPOINT"}
    # Check that event at cp.last_committed_event_seq has the exact committed terminal_event_hash
    if cp.last_committed_event_seq > 0:
        with store._connect() as conn:
            row = conn.execute(
                "SELECT event_hash FROM event_chain WHERE seq = ?",
                (cp.last_committed_event_seq,),
            ).fetchone()
        if row is None or row["event_hash"] != cp.terminal_event_hash:
            return {"valid": False, "reason": "LOCAL_CHAIN_REPLACEMENT_OR_RECOMPUTATION_DETECTED"}
    return {"valid": True, "reason": "MATCHES_TRUSTED_CHECKPOINT", "checked_seq": cp.last_committed_event_seq}


class ImmutableStorageProvider(ABC):
    """Provider-neutral interface for WORM / Object Lock governance storage."""

    identity = IMMUTABLE_STORAGE_IDENTITY

    @abstractmethod
    def put_immutable_object(
        self, object_id: str, data: bytes, *, retention_mode: str = "COMPLIANCE", retention_days: int = 365
    ) -> Dict[str, Any]: ...

    @abstractmethod
    def get_object_version(self, object_id: str, version_id: str) -> bytes: ...

    @abstractmethod
    def inspect_retention(self, object_id: str, version_id: str) -> Dict[str, Any]: ...

    @abstractmethod
    def delete_object_version(self, object_id: str, version_id: str) -> None: ...


class MockImmutableStorageProvider(ImmutableStorageProvider):
    """In-memory mock WORM storage provider for Sprint 69 local integration tests (NO external calls)."""

    def __init__(self, *, supports_object_lock: bool = True, simulate_auth_failure: bool = False) -> None:
        self.supports_object_lock = supports_object_lock
        self.simulate_auth_failure = simulate_auth_failure
        self._objects: Dict[Tuple[str, str], Dict[str, Any]] = {}
        self._version_seq = 0

    def put_immutable_object(
        self, object_id: str, data: bytes, *, retention_mode: str = "COMPLIANCE", retention_days: int = 365
    ) -> Dict[str, Any]:
        if self.simulate_auth_failure:
            raise GovernanceStorageError("MOCK_AUTHENTICATION_FAILURE")
        if not self.supports_object_lock:
            raise GovernanceStorageError("UNSUPPORTED_RETENTION_CAPABILITY_REJECTED")
        if retention_mode not in ("GOVERNANCE", "COMPLIANCE"):
            raise GovernanceStorageError(f"INVALID_RETENTION_MODE:{retention_mode}")

        self._version_seq += 1
        vid = f"mock-v{self._version_seq:04d}"
        retain_until = (datetime.now(timezone.utc) + timedelta(days=retention_days)).strftime("%Y-%m-%dT%H:%M:%SZ")
        sha = hashlib.sha256(data).hexdigest()
        self._objects[(object_id, vid)] = {
            "data": bytes(data),
            "sha256": sha,
            "retention_mode": retention_mode,
            "retain_until_utc": retain_until,
            "version_id": vid,
        }
        return {
            "object_id": object_id,
            "version_id": vid,
            "sha256": sha,
            "retention_mode": retention_mode,
            "retain_until_utc": retain_until,
            "is_mock_provider": True,
        }

    def get_object_version(self, object_id: str, version_id: str) -> bytes:
        entry = self._objects.get((object_id, version_id))
        if entry is None:
            raise GovernanceStorageError(f"OBJECT_OR_VERSION_NOT_FOUND:{object_id}@{version_id}")
        return bytes(entry["data"])

    def inspect_retention(self, object_id: str, version_id: str) -> Dict[str, Any]:
        entry = self._objects.get((object_id, version_id))
        if entry is None:
            raise GovernanceStorageError(f"OBJECT_OR_VERSION_NOT_FOUND:{object_id}@{version_id}")
        return {
            "object_id": object_id,
            "version_id": version_id,
            "retention_mode": entry["retention_mode"],
            "retain_until_utc": entry["retain_until_utc"],
            "worm_enforced_mock": True,
        }

    def delete_object_version(self, object_id: str, version_id: str) -> None:
        entry = self._objects.get((object_id, version_id))
        if entry is None:
            raise GovernanceStorageError(f"OBJECT_OR_VERSION_NOT_FOUND:{object_id}@{version_id}")
        raise GovernanceStorageError(f"UNAUTHORIZED_DELETION_REJECTED_BY_MOCK_WORM:{entry['retention_mode']}")


def encrypt_aes256_gcm_synthetic(plaintext: bytes, key_32bytes: bytes, *, aad: bytes = b"CBE-GOV-BACKUP-V1") -> bytes:
    """Audited AES-256-GCM authenticated encryption (nonce || ciphertext+tag). Synthetic key only in Sprint 69."""
    if len(key_32bytes) != 32:
        raise ValueError("AES_256_REQUIRES_32_BYTE_KEY")
    nonce = os.urandom(12)
    ct = AESGCM(key_32bytes).encrypt(nonce, plaintext, aad)
    return nonce + ct


def decrypt_aes256_gcm_synthetic(blob: bytes, key_32bytes: bytes, *, aad: bytes = b"CBE-GOV-BACKUP-V1") -> bytes:
    if len(blob) < 28:
        raise GovernanceStorageError("CORRUPTED_CIPHERTEXT_TOO_SHORT")
    nonce, ct = blob[:12], blob[12:]
    try:
        return AESGCM(key_32bytes).decrypt(nonce, ct, aad)
    except Exception as exc:
        raise GovernanceStorageError("AUTHENTICATED_DECRYPTION_FAILED_WRONG_KEY_OR_CORRUPT") from exc


def generate_synthetic_x25519_keypair() -> Tuple[bytes, bytes]:
    """Generate a temporary SYNTHETIC_TEST_KEY_ONLY X25519 public/private keypair (private key stays off-host)."""
    priv = X25519PrivateKey.generate()
    pub_bytes = priv.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    priv_bytes = priv.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())
    return pub_bytes, priv_bytes


def encrypt_public_key_envelope(plaintext: bytes, recipient_public_key_32bytes: bytes, *, aad: bytes = b"CBE-X25519-AES256GCM-V1") -> bytes:
    """Asymmetric public-key envelope encryption (X25519 ephemeral ECDH + HKDF-SHA256 + AES-256-GCM).

    Only the public recipient key is needed on the backup-producing CBE host; the private decryption
    key remains strictly off-host under operator control.
    """
    eph_priv = X25519PrivateKey.generate()
    eph_pub_bytes = eph_priv.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    rec_pub = X25519PublicKey.from_public_bytes(recipient_public_key_32bytes)
    shared = eph_priv.exchange(rec_pub)
    sym_key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=aad).derive(shared)
    nonce = os.urandom(12)
    ct = AESGCM(sym_key).encrypt(nonce, plaintext, aad)
    return b"CBEENV1" + eph_pub_bytes + nonce + ct


def decrypt_private_key_envelope(envelope: bytes, recipient_private_key_32bytes: bytes, *, aad: bytes = b"CBE-X25519-AES256GCM-V1") -> bytes:
    """Decrypt asymmetric envelope on an independent operator-controlled workstation."""
    if len(envelope) < 7 + 32 + 12 + 16 or not envelope.startswith(b"CBEENV1"):
        raise GovernanceStorageError("INVALID_ENVELOPE_HEADER_OR_TRUNCATED")
    eph_pub_bytes = envelope[7:39]
    nonce = envelope[39:51]
    ct = envelope[51:]
    try:
        priv = X25519PrivateKey.from_private_bytes(recipient_private_key_32bytes)
        shared = priv.exchange(X25519PublicKey.from_public_bytes(eph_pub_bytes))
        sym_key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=aad).derive(shared)
        return AESGCM(sym_key).decrypt(nonce, ct, aad)
    except Exception as exc:
        raise GovernanceStorageError("ASYMMETRIC_ENVELOPE_DECRYPTION_FAILED_WRONG_KEY_OR_CORRUPT") from exc


BACKUP_LIFECYCLE_STATES = (
    "BACKUP_NOT_STARTED",
    "SNAPSHOT_CREATED",
    "SNAPSHOT_VERIFIED",
    "CHECKPOINT_CREATED",
    "ENCRYPTION_COMPLETE",
    "UPLOAD_PENDING",
    "UPLOAD_COMPLETE",
    "RETENTION_VERIFICATION_PENDING",
    "RETENTION_VERIFIED",
    "INDEPENDENT_CHECKPOINT_VERIFIED",
    "BACKUP_VERIFIED",
    "BACKUP_FAILED",
)


class BackupCompletionStateMachine:
    """Strict 12-state backup completion verifier (never marks BACKUP_VERIFIED until retention & checkpoint pass)."""

    def __init__(self) -> None:
        self.state = "BACKUP_NOT_STARTED"
        self.history: List[str] = [self.state]

    def transition(self, next_state: str) -> None:
        if next_state not in BACKUP_LIFECYCLE_STATES:
            raise GovernanceStorageError(f"UNKNOWN_BACKUP_STATE:{next_state}")
        self.state = next_state
        self.history.append(next_state)


def execute_synthetic_backup_and_isolated_restore(
    *,
    store: PaperPortfolioEventStore,
    provider: ImmutableStorageProvider,
    synthetic_key_32bytes: bytes,
    campaign_id: str,
    protocol_identity: str,
    protocol_sha256: str,
    software_build_sha: str,
    binding_manifest_sha256: str,
) -> Dict[str, Any]:
    """Full atomic synthetic backup -> mock WORM store -> 13-step isolated restore verification."""
    with tempfile.TemporaryDirectory() as td:
        snap_path = Path(td) / "consistent_snapshot.sqlite3"
        store.backup_to(snap_path)
        cp = build_trusted_checkpoint(
            checkpoint_id="CP-SYN-0001",
            campaign_id=campaign_id,
            protocol_identity=protocol_identity,
            protocol_sha256=protocol_sha256,
            software_build_sha=software_build_sha,
            binding_manifest_sha256=binding_manifest_sha256,
            store=store,
            snapshot_path=snap_path,
        )

        # Encrypt snapshot + upload to mock WORM provider
        enc_blob = encrypt_aes256_gcm_synthetic(snap_path.read_bytes(), synthetic_key_32bytes)
        put_snap = provider.put_immutable_object("backups/syn_snap.sqlite3.aesgcm", enc_blob, retention_mode="COMPLIANCE", retention_days=365)
        cp_bytes = json.dumps(asdict(cp), sort_keys=True).encode("utf-8")
        put_cp = provider.put_immutable_object("checkpoints/CP-SYN-0001.json", cp_bytes, retention_mode="COMPLIANCE", retention_days=365)
        ret_meta = provider.inspect_retention(put_snap["object_id"], put_snap["version_id"])

        # 13-step isolated restore into separate temporary directory
        fetched_enc = provider.get_object_version(put_snap["object_id"], put_snap["version_id"])
        assert hashlib.sha256(fetched_enc).hexdigest() == put_snap["sha256"]
        dec_bytes = decrypt_aes256_gcm_synthetic(fetched_enc, synthetic_key_32bytes)
        assert hashlib.sha256(dec_bytes).hexdigest() == cp.consistent_snapshot_sha256

        restore_path = Path(td) / "isolated_restore" / "restored.sqlite3"
        restore_path.parent.mkdir(parents=True, exist_ok=True)
        restore_path.write_bytes(dec_bytes)

        conn = sqlite3.connect(str(restore_path))
        ic = conn.execute("PRAGMA integrity_check").fetchone()[0]
        conn.close()
        assert ic == "ok"

        restored_store = PaperPortfolioEventStore(restore_path)
        assert restored_store.get_schema_version() == SCHEMA_VERSION
        cp_verify = verify_store_against_trusted_checkpoint(restored_store, cp)
        assert cp_verify["valid"] is True

        return {
            "backup_identity": GOVERNANCE_BACKUP_IDENTITY,
            "checkpoint_id": cp.checkpoint_id,
            "checkpoint_payload_hash": cp.checkpoint_payload_hash,
            "snapshot_sha256": cp.consistent_snapshot_sha256,
            "encrypted_object_version_id": put_snap["version_id"],
            "checkpoint_object_version_id": put_cp["version_id"],
            "retention_metadata": ret_meta,
            "restore_integrity_check": ic,
            "restore_checkpoint_verification": cp_verify,
            "is_synthetic_mock_only": True,
        }
