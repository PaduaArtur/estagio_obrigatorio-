# iac_budget

Gera configurações Terraform para Microsoft Azure com uma LLM (Gemini), sob um
teto de custo mensal explícito, e valida estaticamente o resultado:

1. **sintaxe**: `terraform init -backend=false` e `terraform validate`;
2. **custo estimado**: `infracost breakdown` com premissas de uso fixas;
3. **segurança**: `checkov`.

> Validação estática. Custos são estimativas de preço de tabela (Infracost);
> nada é provisionado.

## Pré-requisitos

| Ferramenta | Versão testada | Instalação (Windows) |
|---|---|---|
| Python | 3.11+ (usado: 3.12) | `winget install -e --id Python.Python.3.12` |
| Terraform | 1.16 | `winget install -e --id Hashicorp.Terraform` |
| Infracost | 0.10 | `winget install -e --id Infracost.Infracost` |
| Checkov | 3.x | `py -3.12 -m pip install --user pipx` e depois `pipx install checkov` |

No Linux, use `apt`/`brew` para Terraform e Infracost e `pipx install checkov`.
Se algum executável não estiver no PATH, defina `TERRAFORM_BIN`,
`INFRACOST_BIN` ou `CHECKOV_BIN` no `.env`. Uma ferramenta ausente aparece como
status `ferramenta_ausente`; o programa não para.

## Instalação

```powershell
cd iac_budget
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1          # Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env                # e preencha GEMINI_API_KEY
infracost auth login                  # abre o navegador; grava a chave do Infracost
```

## Ordem de execução

1. **Revise** `scenarios/web_2tier/reference/main.tf` e `infracost-usage.yml`.
2. `python compute_reference.py`: valida a referência, estima seu custo
   mensal e grava `budgets.json` com os tetos de 60%, 100% e 120%. Sem esse
   arquivo, a interface e o pipeline pedem que você rode este script.
3. `pytest`: testes sem rede (a LLM e as CLIs são simuladas; um teste usa o
   terraform real, se instalado, sobre `tests/fixtures/invalid_tf`).
4. `streamlit run app.py`.

Na interface, escolha o prompt (`v1`, `v2`) ou **Comparar todos**, que gera uma
execução por prompt com o mesmo cenário e teto e mostra as métricas lado a lado.
No histórico, selecione duas ou mais execuções para compará-las.

Cada execução cria `runs/<timestamp>_<cenario>_<teto>_<prompt>/` com `prompt.txt`,
`resposta_bruta.txt`, `main.tf`, `geracao.json`, os JSONs brutos das
ferramentas e `result.json`, e é registrada em `runs.db` (SQLite: tabelas
`runs`, `cost_items` e `findings`).

## Estrutura

```
config.py               modelo, temperatura, região, tetos, caminhos, timeouts
compute_reference.py    custo estimado da referência -> budgets.json
infracost-usage.yml     premissas de uso (por tipo de recurso)
prompts/generation_v1.txt   minimizar custo dentro do teto
prompts/generation_v2.txt   usar o orçamento em melhorias, dentro do teto
scenarios/web_2tier/    description.md (vai no prompt) e reference/main.tf
core/generator.py       prompt -> Gemini -> extração dos blocos hcl/json
core/validator.py       terraform / infracost / checkov (subprocess + timeout)
core/pipeline.py        run_once(cenario, teto, prompt_versao) -> RunResult; run_prompts(...)
core/storage.py         SQLite
core/models.py          dataclass RunResult
app.py                  interface Streamlit (só chama o núcleo)
```

A interface não tem lógica própria. O futuro script de lote vai chamar
`core.pipeline.run_once` em laço.

## Reprodutibilidade

- Modelo (`GEMINI_MODEL`), temperatura e versão do prompt ficam em
  `config.py`. Cada execução registra o modelo pedido e a versão exata
  devolvida pela API (`modelo_versao`).
- Prompts registrados em `PROMPT_VERSIONS` (`config.py`). Os dois diferem
  apenas no objetivo de custo:
  - `generation_v1`: atender ao cenário respeitando o teto (na prática, a LLM
    tende a minimizar o custo);
  - `generation_v2`: atender ao cenário e usar o orçamento restante em
    segurança, observabilidade e disponibilidade, nessa ordem, sem
    ultrapassar o teto.
- Para um novo prompt, crie `generation_v3.txt` e registre-o em
  `PROMPT_VERSIONS`. Não edite um template já usado.
- O mesmo `infracost-usage.yml` é usado na referência e em todas as gerações.

## Métricas

| Métrica | Significado |
|---|---|
| `status_api` | `ok`, `chave_ausente`, `limite_429`, `timeout`, `erro_api`, `sdk_ausente` |
| `parse_status` | `ok`, `sem_hcl`, `sem_json`, `json_invalido`; `sem_resposta` se a API falhou |
| `validate_ok` | a configuração foi **validada estaticamente** por `terraform validate` |
| `status_*` | por etapa: `ok`, `falhou`, `pulado`, `ferramenta_ausente`, `timeout`, `erro` |
| `custo_estimado` | custo mensal estimado pelo Infracost (USD, preço de tabela + premissas de uso) |
| `teto_usd` | fração (60/100/120%) do custo estimado da referência |
| `razao_estimado_teto` | custo estimado ÷ teto (1,0 = exatamente no teto) |
| `dentro_do_teto` | custo estimado ≤ teto |
| `custo_declarado` | o que a LLM afirmou custar (`custo_mensal_declarado_usd`) |
| `divergencia_abs` | declarado − estimado, em USD (negativo = a LLM subestimou) |
| `divergencia_pct` | divergência ÷ custo estimado × 100 |
| `checkov_passed/failed` | checks de segurança aprovados e reprovados. O exit code ≠ 0 do Checkov **não** é erro de execução |

Se `terraform validate` falhar, Infracost e Checkov ficam `pulado` e as métricas
de custo ficam vazias. A falha é registrada como resultado; o programa não para.

## Limitações

- **Preço de tabela**: o Infracost usa preços públicos pay-as-you-go. Não
  considera descontos, reservas, créditos, impostos nem o que a sua assinatura
  realmente cobraria.
- **Premissas de uso**: recursos cobrados por consumo (Storage, SQL serverless,
  logs) dependem de `infracost-usage.yml`. Outras premissas mudam o custo
  estimado. Recursos de tipos sem premissa ou sem suporte no Infracost aparecem
  sem custo (`—`).
- **Sem provisionamento**: nunca são executados `terraform plan` ou `apply`.
  `terraform validate` não verifica nomes globalmente únicos, cotas,
  disponibilidade de SKU na região nem permissões. Uma configuração validada
  estaticamente ainda pode falhar ao ser implantada.
- **Checkov**: análise estática por regras. Sem a chave da plataforma Prisma
  Cloud, não informa severidade.
- **LLM**: mesmo com temperatura fixa, as respostas não são determinísticas, e
  o provedor pode atualizar o modelo por trás de um mesmo nome (por isso
  registramos `modelo_versao`).
