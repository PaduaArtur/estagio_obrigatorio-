import sqlite3
from contextlib import closing

from core import storage
from core.models import RunResult

# Schema da primeira versão (antes do Trivy e da comparação com a referência),
# para testar a migração de bancos antigos.
SCHEMA_V1 = """
CREATE TABLE runs (
    run_id TEXT PRIMARY KEY, timestamp TEXT NOT NULL, cenario TEXT NOT NULL,
    teto_nivel TEXT NOT NULL, teto_usd REAL NOT NULL, modelo TEXT NOT NULL, modelo_versao TEXT,
    temperatura REAL NOT NULL, prompt_versao TEXT NOT NULL, status_api TEXT NOT NULL,
    parse_status TEXT NOT NULL, validate_ok INTEGER NOT NULL, status_validate TEXT NOT NULL,
    status_infracost TEXT NOT NULL, status_checkov TEXT NOT NULL, custo_declarado REAL,
    custo_estimado REAL, razao_estimado_teto REAL, dentro_do_teto INTEGER, divergencia_abs REAL,
    divergencia_pct REAL, checkov_passed INTEGER, checkov_failed INTEGER, pasta TEXT NOT NULL,
    justificativa TEXT, mensagens TEXT
);
CREATE TABLE cost_items (id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL,
    recurso TEXT, custo REAL);
CREATE TABLE findings (id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL,
    check_id TEXT, recurso TEXT, severidade TEXT);
"""


def _exemplo(run_id="20260101T000000Z_web_2tier_100", **extra) -> RunResult:
    base = dict(
        run_id=run_id, timestamp="2026-01-01T00:00:00+00:00", cenario="web_2tier_v2",
        teto_nivel="100", teto_usd=100.0, modelo="gemini-2.5-flash",
        modelo_versao="gemini-2.5-flash-001", temperatura=0.2, prompt_versao="generation_v1",
        status_api="ok", parse_status="ok", validate_ok=True, status_validate="ok",
        status_infracost="ok", status_checkov="ok", custo_declarado=80.0, custo_estimado=95.5,
        razao_estimado_teto=0.955, dentro_do_teto=True, divergencia_abs=-15.5,
        divergencia_pct=-16.23, checkov_passed=10, checkov_failed=3, pasta="/tmp/run",
        justificativa="ok", status_trivy="ok", trivy_passed=20, trivy_failed=1,
        status_componentes="ok", essenciais_atendidos=3, essenciais_total=3,
        desejaveis_atendidos=1, desejaveis_total=2, inversoes_prioridade=1,
        suprimidos=["alta_disponibilidade"],
        skus=[{"tipo": "azurerm_service_plan", "referencia": "S1 x2", "gerado": "B1"}],
        componentes=[
            {"componente": "app_web", "essencial": True, "prioridade": None, "atendido": True},
            {"componente": "alta_disponibilidade", "essencial": False, "prioridade": 1,
             "atendido": False},
            {"componente": "waf", "essencial": False, "prioridade": 2, "atendido": True},
        ],
        mensagens={"checkov": "aviso"},
        cost_items=[{"recurso": "azurerm_service_plan.main", "custo": 70.0},
                    {"recurso": "azurerm_resource_group.main", "custo": None}],
        findings=[
            {"ferramenta": "checkov", "check_id": "CKV_AZURE_1",
             "recurso": "azurerm_storage_account.main", "severidade": None,
             "categoria": "registro_e_auditoria"},
            {"ferramenta": "trivy", "check_id": "AVD-AZU-0012",
             "recurso": "azurerm_storage_account.main", "severidade": "CRITICAL",
             "categoria": None},
        ],
    )
    base.update(extra)
    return RunResult(**base)


def test_grava_e_le(tmp_path):
    db = tmp_path / "runs.db"
    r = _exemplo()
    storage.save_run(r, db)
    assert storage.load_run(r.run_id, db) == r


def test_campos_nulos(tmp_path):
    db = tmp_path / "runs.db"
    r = _exemplo(custo_estimado=None, dentro_do_teto=None, razao_estimado_teto=None,
                 modelo_versao=None, checkov_passed=None, checkov_failed=None,
                 status_trivy="pulado", trivy_passed=None, trivy_failed=None,
                 status_componentes="pulado", essenciais_atendidos=None, essenciais_total=None,
                 desejaveis_atendidos=None, desejaveis_total=None, inversoes_prioridade=None,
                 suprimidos=[], skus=[], componentes=[],
                 cost_items=[], findings=[], mensagens={})
    storage.save_run(r, db)
    assert storage.load_run(r.run_id, db) == r


def test_regravar_substitui_filhas(tmp_path):
    db = tmp_path / "runs.db"
    r = _exemplo()
    storage.save_run(r, db)
    r.cost_items = [{"recurso": "x", "custo": 1.0}]
    r.componentes = r.componentes[:1]
    storage.save_run(r, db)
    lido = storage.load_run(r.run_id, db)
    assert lido.cost_items == [{"recurso": "x", "custo": 1.0}]
    assert len(lido.componentes) == 1


def test_lista_mais_recente_primeiro(tmp_path):
    db = tmp_path / "runs.db"
    storage.save_run(_exemplo("a", timestamp="2026-01-01T00:00:00+00:00"), db)
    storage.save_run(_exemplo("b", timestamp="2026-02-01T00:00:00+00:00"), db)
    assert [r["run_id"] for r in storage.list_runs(db)] == ["b", "a"]
    assert storage.load_run("inexistente", db) is None


def test_migra_banco_da_primeira_versao(tmp_path):
    """Um runs.db da primeira versão ganha as colunas e a tabela novas sem perder dados."""
    db = tmp_path / "runs.db"
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.executescript(SCHEMA_V1)
        conn.execute(
            "INSERT INTO runs VALUES ('antigo', '2026-01-01T00:00:00+00:00', 'web_2tier', '100', "
            "100.0, 'gemini', NULL, 0.2, 'generation_v1', 'ok', 'ok', 1, 'ok', 'ok', 'ok', 80.0, "
            "90.0, 0.9, 1, -10.0, -11.1, 10, 3, '/tmp/a', 'j', '{}')")
        conn.execute("INSERT INTO findings (run_id, check_id, recurso, severidade) "
                     "VALUES ('antigo', 'CKV_AZURE_1', 'x', NULL)")

    lido = storage.load_run("antigo", db)
    assert lido.custo_estimado == 90.0 and lido.dentro_do_teto is True
    assert lido.status_trivy == "nao_executado" and lido.trivy_failed is None
    assert lido.status_componentes == "nao_executado" and lido.componentes == []
    assert lido.suprimidos == [] and lido.skus == []
    assert lido.findings == [{"ferramenta": "checkov", "check_id": "CKV_AZURE_1", "recurso": "x",
                              "severidade": None, "categoria": None}]
    storage.save_run(_exemplo("novo"), db)  # depois da migração, grava normalmente
    assert storage.load_run("novo", db) == _exemplo("novo")
