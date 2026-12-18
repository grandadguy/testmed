import json
import sqlite3
from datetime import datetime, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    expires_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS cases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lame_number TEXT NOT NULL COLLATE NOCASE UNIQUE,
    patient_reference TEXT NOT NULL DEFAULT '',
    clinical_context TEXT NOT NULL DEFAULT '',
    diagnosis TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS images (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    content_type TEXT NOT NULL,
    data BLOB NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS count_templates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL COLLATE NOCASE UNIQUE,
    fields TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cell_counts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    template_id INTEGER NOT NULL REFERENCES count_templates(id) ON DELETE RESTRICT,
    cell_values TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_images_case_id ON images(case_id);
CREATE INDEX IF NOT EXISTS idx_cell_counts_case_id ON cell_counts(case_id);
CREATE INDEX IF NOT EXISTS idx_sessions_expires_at ON sessions(expires_at);
"""

DEFAULT_COUNT_FIELDS = [
    "Blastes",
    "Neutrophiles",
    "Lymphocytes",
    "Monocytes",
    "Éosinophiles",
    "Basophiles",
    "Autres",
]


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def connect(path):
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def initialize(connection):
    connection.executescript(SCHEMA)
    fields = [
        {"key": f"field_{index}", "label": label}
        for index, label in enumerate(DEFAULT_COUNT_FIELDS, start=1)
    ]
    connection.execute(
        "INSERT OR IGNORE INTO count_templates (name, fields, created_at) VALUES (?, ?, ?)",
        (
            "Formule leucocytaire",
            json.dumps(fields, ensure_ascii=False),
            utc_now(),
        ),
    )
    connection.commit()
