"""SQLite access layer (stdlib sqlite3, parameterised queries only)."""
import json
import sqlite3
from pathlib import Path

from flask import current_app, g

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    title         TEXT NOT NULL,
    description   TEXT NOT NULL,
    analysis_json TEXT,
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS candidates (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    original_filename   TEXT NOT NULL,
    file_type           TEXT NOT NULL,
    resume_text         TEXT NOT NULL,
    text_hash           TEXT NOT NULL UNIQUE,
    name                TEXT,
    email               TEXT,
    phone               TEXT,
    education_json      TEXT NOT NULL DEFAULT '[]',
    skills_json         TEXT NOT NULL DEFAULT '[]',
    experience_json     TEXT NOT NULL DEFAULT '[]',
    projects_json       TEXT NOT NULL DEFAULT '[]',
    certifications_json TEXT NOT NULL DEFAULT '[]',
    profile_source      TEXT NOT NULL DEFAULT 'local',
    uploaded_at         TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS screening_results (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id              INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    candidate_id        INTEGER NOT NULL REFERENCES candidates(id) ON DELETE CASCADE,
    tfidf_cosine        REAL,
    skill_coverage      REAL,
    ml_score            REAL,
    ml_explanation      TEXT,
    matched_skills_json TEXT NOT NULL DEFAULT '[]',
    missing_skills_json TEXT NOT NULL DEFAULT '[]',
    claude_status       TEXT NOT NULL DEFAULT 'not_run',
    claude_score        INTEGER,
    claude_json         TEXT,
    claude_error        TEXT,
    claude_model        TEXT,
    decision            TEXT NOT NULL DEFAULT 'pending',
    decision_note       TEXT,
    decided_at          TEXT,
    screened_at         TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (job_id, candidate_id)
);

CREATE INDEX IF NOT EXISTS idx_results_job ON screening_results(job_id);
"""


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        conn = sqlite3.connect(current_app.config["DATABASE"])
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        g.db = conn
    return g.db


def close_db(_exc=None) -> None:
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def init_db(app) -> None:
    Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(app.config["DATABASE"])
    try:
        conn.executescript(SCHEMA)
        conn.commit()
    finally:
        conn.close()
    app.teardown_appcontext(close_db)


def loads(value, default):
    if not value:
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default
