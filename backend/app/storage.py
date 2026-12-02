from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def data_dir() -> Path:
    configured = os.environ.get("SPECTRA_DATA_DIR")
    if configured:
        return Path(configured).expanduser().resolve()
    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(base) / "SPECTRA" / "data"


@contextmanager
def connect():
    root = data_dir()
    root.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(root / "spectra.sqlite3", timeout=15)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def initialize() -> None:
    with connect() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS investigations (
          id TEXT PRIMARY KEY, name TEXT NOT NULL, target TEXT NOT NULL,
          target_type TEXT NOT NULL, purpose TEXT NOT NULL, scope_confirmed INTEGER NOT NULL,
          created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS jobs (
          id TEXT PRIMARY KEY, investigation_id TEXT NOT NULL REFERENCES investigations(id) ON DELETE CASCADE,
          status TEXT NOT NULL, connector_ids TEXT NOT NULL, started_at TEXT,
          completed_at TEXT, error TEXT
        );
        CREATE TABLE IF NOT EXISTS findings (
          id TEXT PRIMARY KEY, job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
          investigation_id TEXT NOT NULL REFERENCES investigations(id) ON DELETE CASCADE,
          entity_type TEXT NOT NULL, canonical_value TEXT NOT NULL, relation TEXT NOT NULL,
          summary TEXT NOT NULL, source TEXT NOT NULL, collected_at TEXT NOT NULL,
          observed_at TEXT, confidence REAL NOT NULL, verification TEXT NOT NULL,
          source_reliability REAL NOT NULL DEFAULT 0.5, confidence_explanation TEXT NOT NULL DEFAULT '',
          raw_json TEXT NOT NULL, evidence_sha256 TEXT NOT NULL,
          UNIQUE(investigation_id, source, entity_type, canonical_value, relation, evidence_sha256)
        );
        CREATE INDEX IF NOT EXISTS idx_jobs_investigation ON jobs(investigation_id, started_at DESC);
        CREATE INDEX IF NOT EXISTS idx_findings_investigation ON findings(investigation_id, collected_at DESC);
        """)
        columns = {row[1] for row in db.execute("PRAGMA table_info(findings)")}
        if "source_reliability" not in columns:
            db.execute("ALTER TABLE findings ADD COLUMN source_reliability REAL NOT NULL DEFAULT 0.5")
        if "confidence_explanation" not in columns:
            db.execute("ALTER TABLE findings ADD COLUMN confidence_explanation TEXT NOT NULL DEFAULT ''")


def create_investigation(target: str, target_type: str, purpose: str, scope_confirmed: bool) -> dict[str, Any]:
    now, investigation_id = utc_now(), str(uuid.uuid4())
    name = f"{target_type.title()} investigation"
    with connect() as db:
        db.execute("INSERT INTO investigations VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                   (investigation_id, name, target, target_type, purpose, int(scope_confirmed), now, now))
    return get_investigation(investigation_id)  # type: ignore[return-value]


def list_investigations() -> list[dict[str, Any]]:
    with connect() as db:
        rows = db.execute("""
        SELECT i.*, (SELECT COUNT(*) FROM findings f WHERE f.investigation_id=i.id) AS finding_count,
          (SELECT status FROM jobs j WHERE j.investigation_id=i.id ORDER BY j.rowid DESC LIMIT 1) AS latest_status
        FROM investigations i ORDER BY i.created_at DESC
        """).fetchall()
    return [dict(row) for row in rows]


def get_investigation(investigation_id: str) -> dict[str, Any] | None:
    with connect() as db:
        row = db.execute("SELECT * FROM investigations WHERE id=?", (investigation_id,)).fetchone()
    return dict(row) if row else None


def create_job(investigation_id: str, connector_ids: list[str]) -> str:
    job_id = str(uuid.uuid4())
    with connect() as db:
        db.execute("INSERT INTO jobs(id, investigation_id, status, connector_ids) VALUES (?, ?, 'queued', ?)",
                   (job_id, investigation_id, json.dumps(connector_ids)))
    return job_id


def update_job(job_id: str, status: str, *, started_at: str | None = None,
               completed_at: str | None = None, error: str | None = None) -> None:
    with connect() as db:
        db.execute("UPDATE jobs SET status=?, started_at=COALESCE(?, started_at), completed_at=?, error=? WHERE id=?",
                   (status, started_at, completed_at, error, job_id))


def get_job(job_id: str) -> dict[str, Any] | None:
    with connect() as db:
        row = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not row:
            return None
        job = dict(row)
        job["connector_ids"] = json.loads(job["connector_ids"])
        job["findings"] = [dict(item) for item in db.execute(
            "SELECT * FROM findings WHERE job_id=? ORDER BY source, entity_type, canonical_value", (job_id,)).fetchall()]
    return job


def save_findings(job_id: str, investigation_id: str, findings: list[dict[str, Any]]) -> None:
    with connect() as db:
        for finding in findings:
            raw = json.dumps(finding.get("raw", {}), ensure_ascii=False, sort_keys=True)
            digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
            db.execute("""
            INSERT OR IGNORE INTO findings
              (id, job_id, investigation_id, entity_type, canonical_value, relation, summary, source,
               collected_at, observed_at, confidence, verification, source_reliability, confidence_explanation, raw_json, evidence_sha256)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (str(uuid.uuid4()), job_id, investigation_id, finding["entity_type"], finding["canonical_value"],
                  finding.get("relation", "observed"), finding["summary"], finding["source"], finding["collected_at"],
                  finding.get("observed_at"), finding.get("confidence", 0.5), finding.get("verification", "unreviewed"),
                  finding.get("source_reliability", 0.5), finding.get("confidence_explanation", "Provisional rule-based observation confidence; not identity proof."), raw, digest))


def list_findings(investigation_id: str) -> list[dict[str, Any]]:
    with connect() as db:
        rows = db.execute("SELECT * FROM findings WHERE investigation_id=? ORDER BY collected_at DESC", (investigation_id,)).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        item["raw"] = json.loads(item.pop("raw_json"))
        result.append(item)
    return result


def verify_evidence(evidence_id: str) -> dict[str, Any] | None:
    with connect() as db:
        row = db.execute("SELECT id, evidence_sha256, raw_json FROM findings WHERE id=?", (evidence_id,)).fetchone()
    if not row:
        return None
    calculated = hashlib.sha256(row["raw_json"].encode("utf-8")).hexdigest()
    return {"id": row["id"], "stored_sha256": row["evidence_sha256"], "calculated_sha256": calculated,
            "valid": calculated == row["evidence_sha256"]}


def list_jobs(investigation_id: str) -> list[dict[str, Any]]:
    with connect() as db:
        rows = db.execute("SELECT * FROM jobs WHERE investigation_id=? ORDER BY rowid DESC", (investigation_id,)).fetchall()
    return [{**dict(row), "connector_ids": json.loads(row["connector_ids"])} for row in rows]
