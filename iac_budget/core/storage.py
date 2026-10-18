"""Persistência das execuções em SQLite (runs.db)."""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import config
from core.models import RunResult

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id              TEXT PRIMARY KEY,
    timestamp           TEXT NOT NULL,
    cenario             TEXT NOT NULL,
    teto_nivel          TEXT NOT NULL,
    teto_usd            REAL NOT NULL,
    modelo              TEXT NOT NULL,
    modelo_versao       TEXT,
    temperatura         REAL NOT NULL,
    prompt_versao       TEXT NOT NULL,
    status_api          TEXT NOT NULL,
    parse_status        TEXT NOT NULL,
    validate_ok         INTEGER NOT NULL,
    status_validate     TEXT NOT NULL,
    status_infracost    TEXT NOT NULL,
    status_checkov      TEXT NOT NULL,
    custo_declarado     REAL,
    custo_estimado      REAL,
    razao_estimado_teto REAL,
    dentro_do_teto      INTEGER,
    divergencia_abs     REAL,
    divergencia_pct     REAL,
    checkov_passed      INTEGER,
    checkov_failed      INTEGER,
    pasta               TEXT NOT NULL,
    justificativa       TEXT,
    mensagens           TEXT
);
CREATE TABLE IF NOT EXISTS cost_items (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id  TEXT NOT NULL REFERENCES runs(run_id) ON DELETE CASCADE,
    recurso TEXT,
    custo   REAL
);
CREATE TABLE IF NOT EXISTS findings (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id     TEXT NOT NULL REFERENCES runs(run_id) ON DELETE CASCADE,
    check_id   TEXT,
    recurso    TEXT,
    severidade TEXT
);
CREATE INDEX IF NOT EXISTS idx_cost_items_run ON cost_items(run_id);
CREATE INDEX IF NOT EXISTS idx_findings_run ON findings(run_id);
"""

_COLUNAS = [
    "run_id", "timestamp", "cenario", "teto_nivel", "teto_usd", "modelo", "modelo_versao",
    "temperatura", "prompt_versao", "status_api", "parse_status", "validate_ok",
    "status_validate", "status_infracost", "status_checkov", "custo_declarado",
    "custo_estimado", "razao_estimado_teto", "dentro_do_teto", "divergencia_abs",
    "divergencia_pct", "checkov_passed", "checkov_failed", "pasta", "justificativa",
    "mensagens",
]
_BOOLEANAS = {"validate_ok", "dentro_do_teto"}


def _conectar(db_path: str | Path | None) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path or config.DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(db_path: str | Path | None = None) -> None:
    with closing(_conectar(db_path)) as conn, conn:
        conn.executescript(SCHEMA)


def save_run(result: RunResult, db_path: str | Path | None = None) -> None:
    init_db(db_path)
    valores = []
    for col in _COLUNAS:
        v = getattr(result, col)
        if col == "mensagens":
            v = json.dumps(v or {}, ensure_ascii=False)
        elif col in _BOOLEANAS and v is not None:
            v = int(v)
        valores.append(v)

    with closing(_conectar(db_path)) as conn, conn:
        conn.execute("DELETE FROM cost_items WHERE run_id = ?", (result.run_id,))
        conn.execute("DELETE FROM findings WHERE run_id = ?", (result.run_id,))
        conn.execute(
            f"INSERT OR REPLACE INTO runs ({', '.join(_COLUNAS)}) "
            f"VALUES ({', '.join('?' for _ in _COLUNAS)})",
            valores,
        )
        conn.executemany(
            "INSERT INTO cost_items (run_id, recurso, custo) VALUES (?, ?, ?)",
            [(result.run_id, i.get("recurso"), i.get("custo")) for i in result.cost_items],
        )
        conn.executemany(
            "INSERT INTO findings (run_id, check_id, recurso, severidade) VALUES (?, ?, ?, ?)",
            [(result.run_id, f.get("check_id"), f.get("recurso"), f.get("severidade"))
             for f in result.findings],
        )


def list_runs(db_path: str | Path | None = None, limit: int = 200) -> list[dict]:
    """Resumo das execuções, mais recentes primeiro."""
    init_db(db_path)
    with closing(_conectar(db_path)) as conn:
        rows = conn.execute(
            "SELECT run_id, timestamp, cenario, teto_nivel, teto_usd, prompt_versao, parse_status, "
            "validate_ok, custo_estimado, dentro_do_teto FROM runs "
            "ORDER BY timestamp DESC, run_id DESC LIMIT ?", (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


def load_run(run_id: str, db_path: str | Path | None = None) -> RunResult | None:
    init_db(db_path)
    with closing(_conectar(db_path)) as conn:
        row = conn.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        if row is None:
            return None
        itens = conn.execute("SELECT recurso, custo FROM cost_items WHERE run_id = ? ORDER BY id",
                             (run_id,)).fetchall()
        achados = conn.execute(
            "SELECT check_id, recurso, severidade FROM findings WHERE run_id = ? ORDER BY id",
            (run_id,)).fetchall()

    dados = dict(row)
    for col in _BOOLEANAS:
        if dados[col] is not None:
            dados[col] = bool(dados[col])
    dados["mensagens"] = json.loads(dados["mensagens"] or "{}")
    return RunResult(**dados, cost_items=[dict(i) for i in itens],
                     findings=[dict(a) for a in achados])
