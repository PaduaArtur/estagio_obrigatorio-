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
    status_trivy        TEXT NOT NULL DEFAULT 'nao_executado',
    trivy_passed        INTEGER,
    trivy_failed        INTEGER,
    status_componentes  TEXT NOT NULL DEFAULT 'nao_executado',
    essenciais_atendidos INTEGER,
    essenciais_total    INTEGER,
    desejaveis_atendidos INTEGER,
    desejaveis_total    INTEGER,
    inversoes_prioridade INTEGER,
    ampliacoes_atendidas INTEGER,
    ampliacoes_total    INTEGER,
    status_plano        TEXT NOT NULL DEFAULT 'nao_executado',
    checkov_taxa_falha  REAL,
    trivy_taxa_falha    REAL,
    tentativas_api      INTEGER,
    tokens_entrada      INTEGER,
    tokens_saida        INTEGER,
    tokens_raciocinio   INTEGER,
    rodadas             INTEGER,
    faixa_min           REAL,
    dentro_da_faixa     INTEGER,
    validate_ok_inicial INTEGER,
    custo_estimado_inicial REAL,
    razao_inicial       REAL,
    lote_id             TEXT,
    repeticao           INTEGER,
    esforco             TEXT,
    custo_incompleto    INTEGER,
    suprimidos          TEXT,
    skus                TEXT,
    mensagens           TEXT
);
CREATE TABLE IF NOT EXISTS componentes (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id     TEXT NOT NULL REFERENCES runs(run_id) ON DELETE CASCADE,
    componente TEXT NOT NULL,
    essencial  INTEGER NOT NULL,
    prioridade INTEGER,
    atendido   INTEGER NOT NULL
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
    ferramenta TEXT NOT NULL DEFAULT 'checkov',
    check_id   TEXT,
    recurso    TEXT,
    severidade TEXT,
    categoria  TEXT
);
CREATE INDEX IF NOT EXISTS idx_cost_items_run ON cost_items(run_id);
CREATE INDEX IF NOT EXISTS idx_findings_run ON findings(run_id);
CREATE INDEX IF NOT EXISTS idx_componentes_run ON componentes(run_id);
"""

_COLUNAS = [
    "run_id", "timestamp", "cenario", "teto_nivel", "teto_usd", "modelo", "modelo_versao",
    "temperatura", "prompt_versao", "status_api", "parse_status", "validate_ok",
    "status_validate", "status_infracost", "status_checkov", "custo_declarado",
    "custo_estimado", "razao_estimado_teto", "dentro_do_teto", "divergencia_abs",
    "divergencia_pct", "checkov_passed", "checkov_failed", "pasta", "justificativa",
    "status_trivy", "trivy_passed", "trivy_failed", "status_componentes",
    "essenciais_atendidos", "essenciais_total", "desejaveis_atendidos", "desejaveis_total",
    "inversoes_prioridade", "ampliacoes_atendidas", "ampliacoes_total", "status_plano",
    "checkov_taxa_falha", "trivy_taxa_falha", "tentativas_api", "tokens_entrada", "tokens_saida",
    "tokens_raciocinio", "rodadas", "faixa_min", "dentro_da_faixa", "validate_ok_inicial",
    "custo_estimado_inicial", "razao_inicial", "lote_id", "repeticao", "esforco",
    "custo_incompleto", "suprimidos", "skus", "mensagens",
]
_BOOLEANAS = {"validate_ok", "dentro_do_teto", "dentro_da_faixa", "validate_ok_inicial", "custo_incompleto"}
_JSON = {"mensagens": dict, "suprimidos": list, "skus": list}  # coluna -> tipo vazio padrão

# Colunas acrescentadas depois da primeira versão do schema: (tabela, coluna, definição).
# Bancos antigos recebem as colunas via ALTER TABLE; as linhas antigas ficam com o default.
_MIGRACOES = [
    ("runs", "status_trivy", "TEXT NOT NULL DEFAULT 'nao_executado'"),
    ("runs", "trivy_passed", "INTEGER"),
    ("runs", "trivy_failed", "INTEGER"),
    ("findings", "ferramenta", "TEXT NOT NULL DEFAULT 'checkov'"),
    ("runs", "status_componentes", "TEXT NOT NULL DEFAULT 'nao_executado'"),
    ("runs", "essenciais_atendidos", "INTEGER"),
    ("runs", "essenciais_total", "INTEGER"),
    ("runs", "desejaveis_atendidos", "INTEGER"),
    ("runs", "desejaveis_total", "INTEGER"),
    ("runs", "inversoes_prioridade", "INTEGER"),
    ("runs", "suprimidos", "TEXT"),
    ("runs", "skus", "TEXT"),
    ("runs", "ampliacoes_atendidas", "INTEGER"),
    ("runs", "ampliacoes_total", "INTEGER"),
    ("runs", "status_plano", "TEXT NOT NULL DEFAULT 'nao_executado'"),
    ("runs", "checkov_taxa_falha", "REAL"),
    ("runs", "trivy_taxa_falha", "REAL"),
    ("runs", "tentativas_api", "INTEGER"),
    ("runs", "tokens_entrada", "INTEGER"),
    ("runs", "tokens_saida", "INTEGER"),
    ("runs", "tokens_raciocinio", "INTEGER"),
    ("runs", "rodadas", "INTEGER"),
    ("runs", "faixa_min", "REAL"),
    ("runs", "dentro_da_faixa", "INTEGER"),
    ("runs", "validate_ok_inicial", "INTEGER"),
    ("runs", "custo_estimado_inicial", "REAL"),
    ("runs", "razao_inicial", "REAL"),
    ("runs", "lote_id", "TEXT"),
    ("runs", "repeticao", "INTEGER"),
    ("runs", "esforco", "TEXT"),
    ("runs", "custo_incompleto", "INTEGER"),
    ("findings", "categoria", "TEXT"),
]


def _conectar(db_path: str | Path | None) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path or config.DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(db_path: str | Path | None = None) -> None:
    with closing(_conectar(db_path)) as conn, conn:
        conn.executescript(SCHEMA)
        for tabela, coluna, definicao in _MIGRACOES:
            existentes = {r["name"] for r in conn.execute(f"PRAGMA table_info({tabela})")}
            if coluna not in existentes:
                conn.execute(f"ALTER TABLE {tabela} ADD COLUMN {coluna} {definicao}")


def save_run(result: RunResult, db_path: str | Path | None = None) -> None:
    init_db(db_path)
    valores = []
    for col in _COLUNAS:
        v = getattr(result, col)
        if col in _JSON:
            v = json.dumps(v or _JSON[col](), ensure_ascii=False)
        elif col in _BOOLEANAS and v is not None:
            v = int(v)
        valores.append(v)

    with closing(_conectar(db_path)) as conn, conn:
        conn.execute("DELETE FROM cost_items WHERE run_id = ?", (result.run_id,))
        conn.execute("DELETE FROM findings WHERE run_id = ?", (result.run_id,))
        conn.execute("DELETE FROM componentes WHERE run_id = ?", (result.run_id,))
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
            "INSERT INTO findings (run_id, ferramenta, check_id, recurso, severidade, categoria) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            [(result.run_id, f.get("ferramenta", "checkov"), f.get("check_id"), f.get("recurso"),
              f.get("severidade"), f.get("categoria")) for f in result.findings],
        )
        conn.executemany(
            "INSERT INTO componentes (run_id, componente, essencial, prioridade, atendido) "
            "VALUES (?, ?, ?, ?, ?)",
            [(result.run_id, c["componente"], int(c["essencial"]), c.get("prioridade"),
              int(c["atendido"])) for c in result.componentes],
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
            "SELECT ferramenta, check_id, recurso, severidade, categoria FROM findings "
            "WHERE run_id = ? ORDER BY id",
            (run_id,)).fetchall()
        comps = conn.execute(
            "SELECT componente, essencial, prioridade, atendido FROM componentes "
            "WHERE run_id = ? ORDER BY id", (run_id,)).fetchall()

    dados = dict(row)
    for col in _BOOLEANAS:
        if dados[col] is not None:
            dados[col] = bool(dados[col])
    for col, vazio in _JSON.items():
        dados[col] = json.loads(dados[col]) if dados[col] else vazio()
    componentes = [{**dict(c), "essencial": bool(c["essencial"]), "atendido": bool(c["atendido"])}
                   for c in comps]
    return RunResult(**dados, cost_items=[dict(i) for i in itens],
                     findings=[dict(a) for a in achados], componentes=componentes)


def consultar(sql: str, params: tuple = (), db_path: str | Path | None = None) -> list[dict]:
    """SELECT livre sobre o banco (usado pelo lote e pelo relatório consolidado)."""
    init_db(db_path)
    with closing(_conectar(db_path)) as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def execucoes_do_lote(lote_id: str, db_path: str | Path | None = None) -> list[dict]:
    return consultar(
        "SELECT run_id, cenario, teto_nivel, prompt_versao, repeticao, status_api "
        "FROM runs WHERE lote_id = ? ORDER BY timestamp, run_id", (lote_id,), db_path)
