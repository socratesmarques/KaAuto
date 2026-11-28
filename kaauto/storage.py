from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from .domain import Answer, Question, Result, normalized

MIN_CACHE_CONFIDENCE = 0.85


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=1)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS cache (
                namespace TEXT NOT NULL, key TEXT NOT NULL, answer TEXT NOT NULL,
                confidence REAL NOT NULL, PRIMARY KEY (namespace, key)
            );
            CREATE TABLE IF NOT EXISTS visual_cache (
                namespace TEXT NOT NULL, fingerprint TEXT NOT NULL, question TEXT NOT NULL,
                options TEXT NOT NULL, confidence REAL NOT NULL,
                PRIMARY KEY (namespace, fingerprint)
            );
            CREATE TABLE IF NOT EXISTS history (
                id INTEGER PRIMARY KEY, created TEXT DEFAULT (datetime('now','localtime')),
                question TEXT NOT NULL, answer TEXT, confidence REAL, source TEXT,
                status TEXT NOT NULL, ms REAL NOT NULL
            );
        """)

    def close(self) -> None:
        self.db.close()

    def lookup(self, namespace: str, question: Question) -> Answer | None:
        row = self.db.execute(
            "SELECT answer, confidence FROM cache WHERE namespace = ? AND key = ?",
            (namespace, question.identity),
        ).fetchone()
        options = tuple(map(normalized, question.options))
        if row and row["answer"] in options:
            return Answer(options.index(row["answer"]), row["confidence"], "Cache")
        return None

    def lookup_visual(self, namespace: str, fingerprint: str) -> Question | None:
        row = self.db.execute(
            "SELECT question, options, confidence FROM visual_cache WHERE namespace=? "
            "AND fingerprint=?",
            (namespace, fingerprint),
        ).fetchone()
        if row is None:
            return None
        return Question(row["question"], tuple(json.loads(row["options"])), row["confidence"])

    def save(self, namespace: str, result: Result, fingerprint: str = "") -> None:
        question, answer = result.question, result.answer
        text = (
            question.options[answer.index]
            if answer is not None and answer.index is not None
            else None
        )
        with self.db:
            if text is not None and result.confidence >= MIN_CACHE_CONFIDENCE:
                if answer.source == "API":
                    self.db.execute(
                        """INSERT INTO cache VALUES (?, ?, ?, ?)
                        ON CONFLICT (namespace, key) DO UPDATE SET answer=excluded.answer,
                        confidence=excluded.confidence""",
                        (namespace, question.identity, normalized(text), answer.confidence),
                    )
                if fingerprint:
                    self.db.execute(
                        """INSERT OR IGNORE INTO visual_cache VALUES (?, ?, ?, ?, ?)""",
                        (
                            namespace,
                            fingerprint,
                            question.prompt,
                            json.dumps(question.options, ensure_ascii=False),
                            question.ocr_confidence,
                        ),
                    )
            self.db.execute(
                """INSERT INTO history (question, answer, confidence, source, status, ms)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    question.prompt,
                    text,
                    result.confidence,
                    answer.source if answer else None,
                    result.status,
                    result.timing.total,
                ),
            )

    def history(self, limit: int = 150) -> list[sqlite3.Row]:
        return self.db.execute(
            "SELECT * FROM history ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
