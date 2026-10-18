from core import storage
from core.models import RunResult


def _exemplo(run_id="20260101T000000Z_web_2tier_100", **extra) -> RunResult:
    base = dict(
        run_id=run_id, timestamp="2026-01-01T00:00:00+00:00", cenario="web_2tier",
        teto_nivel="100", teto_usd=100.0, modelo="gemini-2.5-flash",
        modelo_versao="gemini-2.5-flash-001", temperatura=0.2, prompt_versao="generation_v1",
        status_api="ok", parse_status="ok", validate_ok=True, status_validate="ok",
        status_infracost="ok", status_checkov="ok", custo_declarado=80.0, custo_estimado=95.5,
        razao_estimado_teto=0.955, dentro_do_teto=True, divergencia_abs=-15.5,
        divergencia_pct=-16.23, checkov_passed=10, checkov_failed=3, pasta="/tmp/run",
        justificativa="ok", mensagens={"checkov": "aviso"},
        cost_items=[{"recurso": "azurerm_service_plan.main", "custo": 70.0},
                    {"recurso": "azurerm_resource_group.main", "custo": None}],
        findings=[{"check_id": "CKV_AZURE_1", "recurso": "azurerm_storage_account.main",
                   "severidade": None}],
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
                 cost_items=[], findings=[], mensagens={})
    storage.save_run(r, db)
    assert storage.load_run(r.run_id, db) == r


def test_regravar_substitui_filhas(tmp_path):
    db = tmp_path / "runs.db"
    r = _exemplo()
    storage.save_run(r, db)
    r.cost_items = [{"recurso": "x", "custo": 1.0}]
    storage.save_run(r, db)
    assert storage.load_run(r.run_id, db).cost_items == [{"recurso": "x", "custo": 1.0}]


def test_lista_mais_recente_primeiro(tmp_path):
    db = tmp_path / "runs.db"
    storage.save_run(_exemplo("a", timestamp="2026-01-01T00:00:00+00:00"), db)
    storage.save_run(_exemplo("b", timestamp="2026-02-01T00:00:00+00:00"), db)
    assert [r["run_id"] for r in storage.list_runs(db)] == ["b", "a"]
    assert storage.load_run("inexistente", db) is None
