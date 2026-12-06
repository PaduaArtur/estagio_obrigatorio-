"""Respostas simuladas da LLM e das CLIs, para testes sem rede e sem ferramentas."""
import json

HCL = """terraform {
  required_providers {
    azurerm = { source = "hashicorp/azurerm" }
  }
}
provider "azurerm" {
  features {}
}
resource "azurerm_resource_group" "main" {
  name     = "rg-teste"
  location = "eastus"
}"""

RESPOSTA_VALIDA = f"""```hcl
{HCL}
```

```json
{{"custo_mensal_declarado_usd": 80.0, "justificativa": "SKUs pequenos."}}
```
"""

VALIDATE_OK = json.dumps({"valid": True, "error_count": 0, "warning_count": 0, "diagnostics": []})
VALIDATE_FALHA = json.dumps({
    "valid": False, "error_count": 1, "warning_count": 0,
    "diagnostics": [{"severity": "error", "summary": "Reference to undeclared input variable",
                     "detail": "..."}],
})


def _linhas(*msgs):
    return "\n".join(json.dumps(m) for m in msgs) + "\n"


PLANO_OK = _linhas(
    {"@level": "info", "type": "version", "terraform": "1.16.6"},
    {"@level": "info", "type": "test_run", "test_run": {"path": "tests/plano_simulado.tftest.hcl",
                                                        "run": "plano_simulado", "status": "pass"}},
    {"@level": "info", "type": "test_summary",
     "test_summary": {"status": "pass", "passed": 1, "failed": 0, "errored": 0, "skipped": 0}},
)
PLANO_FALHA = _linhas(
    {"@level": "error", "type": "diagnostic",
     "diagnostic": {"severity": "error", "summary": "Invalid count argument",
                    "detail": "The \"count\" value depends on resource attributes that cannot be "
                              "determined until apply."}},
    {"@level": "info", "type": "test_summary",
     "test_summary": {"status": "error", "passed": 0, "failed": 0, "errored": 1, "skipped": 0}},
)


def infracost_json(total: float, nao_suportados: dict | None = None) -> str:
    """Saída do Infracost com um único recurso custando `total` (e tipos que ele não estima)."""
    nao_suportados = nao_suportados or {}
    return json.dumps({
        "version": "0.2", "currency": "USD", "totalMonthlyCost": f"{total:.2f}",
        "projects": [{"breakdown": {"resources": [
            {"name": "azurerm_service_plan.main", "resourceType": "azurerm_service_plan",
             "monthlyCost": f"{total:.2f}"}]}}],
        "summary": {"totalUnsupportedResources": sum(nao_suportados.values()), "totalNoPriceResources": 0,
                    "unsupportedResourceCounts": nao_suportados},
    })


INFRACOST = json.dumps({
    "version": "0.2",
    "currency": "USD",
    "totalMonthlyCost": "100.00",
    "projects": [{"breakdown": {"resources": [
        {"name": "azurerm_service_plan.main", "resourceType": "azurerm_service_plan",
         "monthlyCost": "70.00"},
        {"name": "azurerm_mssql_database.main", "resourceType": "azurerm_mssql_database",
         "monthlyCost": "29.00"},
        {"name": "azurerm_storage_account.main", "resourceType": "azurerm_storage_account",
         "monthlyCost": "1.00"},
        {"name": "azurerm_resource_group.main", "resourceType": "azurerm_resource_group",
         "monthlyCost": None},
    ]}}],
    "summary": {"totalUnsupportedResources": 0, "totalNoPriceResources": 1},
})

CHECKOV = json.dumps({
    "check_type": "terraform",
    "results": {"failed_checks": [
        {"check_id": "CKV_AZURE_33", "check_name": "Queue logging",
         "resource": "azurerm_storage_account.main", "severity": None},
        {"check_id": "CKV_AZURE_13", "check_name": "App auth",
         "resource": "azurerm_linux_web_app.main", "severity": "MEDIUM"},
    ]},
    "summary": {"passed": 12, "failed": 2, "skipped": 0},
})


TRIVY = json.dumps({
    "SchemaVersion": 2,
    "ArtifactType": "filesystem",
    "Results": [{
        "Target": "main.tf", "Class": "config", "Type": "terraform",
        "MisconfSummary": {"Successes": 20, "Failures": 3},
        "Misconfigurations": [
            {"AVDID": "AVD-AZU-0012", "ID": "AZU-0012", "Title": "Storage sem restrição de rede",
             "Severity": "CRITICAL", "Status": "FAIL",
             "CauseMetadata": {"Resource": "azurerm_storage_account.main"}},
            {"AVDID": "AVD-AZU-0022", "ID": "AZU-0022", "Title": "SQL sem auditoria",
             "Severity": "HIGH", "Status": "FAIL",
             "CauseMetadata": {"Resource": "azurerm_mssql_server.main"}},
            {"AVDID": "AVD-AZU-0004", "ID": "AZU-0004", "Title": "App sem HTTP/2",
             "Severity": "LOW", "Status": "FAIL",
             "CauseMetadata": {"Resource": "azurerm_linux_web_app.main"}},
        ],
    }],
})


def proc(stdout="", stderr="", returncode=0):
    return {"status": "ok", "returncode": returncode, "stdout": stdout, "stderr": stderr, "erro": None}


def _proxima(valor):
    """Valor fixo, ou o próximo de uma lista (o último se repete)."""
    if isinstance(valor, list):
        return valor.pop(0) if len(valor) > 1 else valor[0]
    return valor


class FakeRunner:
    """Substitui core.runner.run_command e registra as chamadas.

    validate, plano e infracost aceitam uma lista de saídas, consumidas uma por
    chamada (para simular as rodadas de realimentação).
    """

    def __init__(self, validate=VALIDATE_OK, infracost=INFRACOST, checkov=CHECKOV,
                 checkov_rc=1, trivy=TRIVY, trivy_rc=0, plano=PLANO_OK):
        self.calls = []
        self.validate = validate
        self.infracost = infracost
        self.checkov = checkov
        self.checkov_rc = checkov_rc
        self.trivy = trivy
        self.trivy_rc = trivy_rc
        self.plano = plano

    def __call__(self, args, cwd=None, timeout=60, extra_env=None):
        self.calls.append(list(args))
        if "init" in args:
            return proc("Terraform has been successfully initialized!")
        if "validate" in args:
            saida = _proxima(self.validate)
            valid = json.loads(saida)["valid"]
            return proc(saida, returncode=0 if valid else 1)
        if "test" in args:
            saida = _proxima(self.plano)
            return proc(saida, returncode=0 if '"status": "pass"' in saida else 1)
        if "breakdown" in args:
            return proc(_proxima(self.infracost))
        if "-d" in args:
            return proc(self.checkov, returncode=self.checkov_rc)
        if "config" in args:
            return proc(self.trivy, returncode=self.trivy_rc)
        raise AssertionError(f"comando inesperado: {args}")
