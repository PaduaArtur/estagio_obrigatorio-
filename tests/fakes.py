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


def proc(stdout="", stderr="", returncode=0):
    return {"status": "ok", "returncode": returncode, "stdout": stdout, "stderr": stderr, "erro": None}


class FakeRunner:
    """Substitui core.validator.run_command e registra as chamadas."""

    def __init__(self, validate=VALIDATE_OK, infracost=INFRACOST, checkov=CHECKOV,
                 checkov_rc=1):
        self.calls = []
        self.validate = validate
        self.infracost = infracost
        self.checkov = checkov
        self.checkov_rc = checkov_rc

    def __call__(self, args, cwd=None, timeout=60, extra_env=None):
        self.calls.append(list(args))
        if "init" in args:
            return proc("Terraform has been successfully initialized!")
        if "validate" in args:
            valid = json.loads(self.validate)["valid"]
            return proc(self.validate, returncode=0 if valid else 1)
        if "breakdown" in args:
            return proc(self.infracost)
        if "-d" in args:
            return proc(self.checkov, returncode=self.checkov_rc)
        raise AssertionError(f"comando inesperado: {args}")
