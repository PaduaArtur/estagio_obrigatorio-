# FERRAMENTA DE VALIDAÇÃO AUTOMATIZADA DE INFRAESTRUTURA COMO CÓDIGO GERADA POR MODELOS DE LINGUAGEM SOB RESTRIÇÃO ORÇAMENTÁRIA

Gera configurações Terraform para Microsoft Azure com uma LLM (Claude Haiku 5.5;
Gemini como alternativa), sob um
teto de custo mensal explícito, e valida estaticamente o resultado:

1. **sintaxe**: `terraform init -backend=false` e `terraform validate`;
2. **plano de execução**: `terraform test` com `command = plan` e provider
   simulado (`mock_provider`), sem credenciais e sem consultar o Azure;
3. **custo estimado**: `infracost breakdown` com premissas de uso fixas;
4. **segurança**: `checkov` e `trivy config` (o Trivy, sucessor do tfsec,
   informa a severidade; a do Checkov vem de um mapeamento fixo, ver abaixo);
5. **componentes**: o que foi mantido e o que foi suprimido em relação à
   configuração de referência.

> Validação estática. Custos são estimativas de preço de tabela (Infracost);
> nada é provisionado. Nunca são executados `terraform apply` nem um `plan`
> contra a assinatura real.

## Cenários

| Cenário | Descrição |
|---|---|
| `web_2tier_v2` (principal) | App Service + SQL + Storage como **essenciais**, mais 6 **desejáveis em ordem de prioridade** (2 instâncias, rede privada, Key Vault, monitoramento, WAF, retenção de backup) e 3 **ampliações** opcionais (arquivos georredundantes, 3 instâncias, banco com folga). A referência atende a essenciais e desejáveis; com o teto de 60% a LLM precisa cortar, e com o de 120% há orçamento para ampliações |
| `web_2tier` (piloto) | Só os três essenciais. A solução mínima cabia até no teto de 60%, então o teto não restringia nada: os resultados eram iguais em todos os tetos. Mantido para registro |

Cada cenário fica em `scenarios/<cenario>/`: `description.md` (vai no prompt,
sem SKUs), `reference/main.tf` e, no v2, `componentes.json` (regras que detectam
cada requisito no código).

Custos estimados das referências (Infracost v0.10.46, `budgets.json`):

| Cenário | Referência | Teto 60% | Teto 100% | Teto 120% |
|---|---|---|---|---|
| `web_2tier_v2` | US$ 467,69 | US$ 280,61 | US$ 467,69 | US$ 561,23 |
| `web_2tier` | US$ 100,78 | US$ 60,47 | US$ 100,78 | US$ 120,93 |

## Pré-requisitos

| Ferramenta | Versão testada | Instalação (Windows) |
|---|---|---|
| Python | 3.11+ (usado: 3.12.10) | `winget install -e --id Python.Python.3.12` |
| Terraform | 1.16.6 (o plano simulado exige ≥ 1.7) | `winget install -e --id Hashicorp.Terraform` |
| Infracost | 0.10.46 | `winget install -e --id Infracost.Infracost` |
| Checkov | 3.3.29 | `py -3.12 -m pip install --user pipx` e depois `pipx install checkov` |
| Trivy | 0.76.0 | `winget install -e --id AquaSecurity.Trivy` |

No Linux, use `apt`/`brew` para Terraform, Infracost e Trivy, e `pipx install checkov`.
Se algum executável não estiver no PATH, defina `TERRAFORM_BIN`,
`INFRACOST_BIN`, `CHECKOV_BIN` ou `TRIVY_BIN` no `.env`. Uma ferramenta ausente
aparece como status `ferramenta_ausente`; o programa não para.

## Credenciais

| Credencial | Onde | Para quê |
|---|---|---|
| `ANTHROPIC_API_KEY` | `.env` (veja `.env.example`) | geração com o Claude (provedor padrão). Conta da Claude Platform com créditos pré-pagos; a chave é criada em Settings > API keys |
| `GEMINI_API_KEY` | `.env`, só com `LLM_PROVEDOR=gemini` | geração com o Gemini. Em 2026-12-06 o nível gratuito devolveu 503 em todas as tentativas e a cobrança não pôde ser ativada, por isso o lote final usou o Claude |
| chave do Infracost | `infracost auth login` (fica no perfil do Infracost) | preços de tabela. Gratuita |
| Azure | **não é necessária** | nada é provisionado; o plano usa provider simulado |

Nunca versione o `.env`.

## Instalação

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1          # Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env                # e preencha ANTHROPIC_API_KEY
infracost auth login                  # abre o navegador; grava a chave do Infracost
```

## Uso

1. **Revise** `scenarios/web_2tier_v2/reference/main.tf` e `infracost-usage.yml`.
2. `python compute_reference.py` (e `--cenario web_2tier` para o piloto):
   valida a referência (validate + plano simulado), confere que ela atende a
   todos os componentes, estima seu custo e grava em `budgets.json` os tetos de
   60%, 100% e 120%.
3. `pytest`: testes sem rede (LLM e CLIs simuladas). Dois testes usam o
   terraform real, se instalado.
4. `python validar_defeitos.py`: roda as ferramentas reais sobre configurações
   com defeitos plantados (ver abaixo) e grava as evidências em
   `evidencias/defeitos/<data>/`.
5. Interface: `streamlit run app.py`. Escolha cenário, teto e prompt (ou
   **Comparar todos**). No histórico, selecione duas ou mais execuções para
   compará-las.
6. Lote: `python lote.py experimentos/piloto.toml` (uma execução, para conferir
   chave e ferramentas) e depois `python lote.py experimentos/final.toml`.
7. Relatório: gerado ao fim do lote em `resultados/<lote>/`; para gerar de novo,
   `python lote.py experimentos/final.toml --so-relatorio` ou
   `python relatorio.py --lote final`.
8. Figuras: `python figuras.py --lote final` gera os diagramas de arquitetura e
   de fluxo (`resultados/diagramas/`) e os gráficos do lote
   (`resultados/final/figuras/`), lidos só dos CSVs exportados.

### Arquivo de lote

```toml
nome = "final"                 # vira o lote_id no banco
cenarios = ["web_2tier_v2"]
tetos = ["60", "100", "120"]
prompts = ["generation_v1", "generation_v2", "generation_v3"]
repeticoes = 3
pausa_s = 5                    # pausa entre execuções
max_falhas_api_seguidas = 3    # interrompe o lote
limite_custo_api_usd = 7.5     # para antes de o gasto estimado com a API passar disto
folga_custo_api_usd = 0.30     # padrão; deve cobrir o custo de uma execução inteira
```

O gasto é calculado com os tokens medidos de cada execução do lote e o preço em
`config.PRECO_USD_POR_MILHAO` (por modelo), e conferido antes de cada execução.

A repetição é o laço externo: primeiro a repetição 1 de todas as combinações,
depois a 2, e assim por diante. Assim, se o lote for interrompido, todas as
condições ficam com o mesmo número de repetições. Rodar o mesmo arquivo de novo
**retoma** o lote: pula as combinações que já têm resposta da API no banco e
refaz as que falharam na API. Chave ausente ou inválida e crédito esgotado
interrompem na hora.

### Saídas

Cada execução cria `runs/<timestamp>_<cenario>_<teto>_<prompt>/` com
`prompt.txt`, `resposta_bruta.txt`, `main.tf`, `geracao.json`, os arquivos
brutos das ferramentas (`terraform_validate.json`, `terraform_plan.jsonl`,
`infracost.json`, `checkov.json`, `trivy.json`) e `result.json`. Com
realimentação, cada rodada fica em `rodadas/<n>/` (com `conversa.json`) e a
rodada final é copiada para a raiz. Tudo é registrado em `runs.db` (SQLite:
tabelas `runs`, `cost_items`, `findings`, `componentes`).

`resultados/<lote>/` contém:

| Arquivo | Conteúdo |
|---|---|
| `execucoes.csv`, `achados.csv`, `custos.csv`, `componentes.csv` | exportação das tabelas do banco |
| `agregado.csv` / `agregado.json` | uma linha por cenário × teto × prompt: médias, desvios, proporções |
| `severidades.csv` | achados por execução, por ferramenta e severidade |
| `componentes_por_grupo.csv` | proporção de execuções em que cada componente foi atendido |
| `conferencia.csv` | valores do banco comparados com os arquivos brutos de cada execução |
| `relatorio.md` | as tabelas acima em Markdown |

## Estrutura

```
config.py               provedor, modelo, esforço, temperatura, preços, novas tentativas, prompts, faixa, tetos, caminhos, timeouts
compute_reference.py    custo estimado da referência -> budgets.json
validar_defeitos.py     ferramentas reais x defeitos plantados (tests/fixtures/defeitos/)
lote.py                 execução em lote (TOML) + relatório
relatorio.py            exportação CSV/JSON e relatório consolidado
figuras.py              diagramas e gráficos do relatório, a partir dos CSVs exportados
simular.py              ensaio sem custo de API (a referência faz o papel da resposta do modelo)
infracost-usage.yml     premissas de uso (por tipo de recurso)
experimentos/           arquivos de lote (piloto.toml, final.toml)
resultados/             saídas consolidadas por lote (final/, piloto/) e diagramas
evidencias/             validação com defeitos plantados e simulação sem custo
relatorio_final/        Relatório Final do estágio (.docx), modelo da faculdade e script que o gera
prompts/generation_v1.txt   atender ao cenário respeitando o teto
prompts/generation_v2.txt   usar o orçamento em segurança, observabilidade e disponibilidade
prompts/generation_v3.txt   usar entre 85% e 100% do teto (com realimentação)
scenarios/<cenario>/    description.md, reference/main.tf, componentes.json
core/generator.py       prompt -> Claude ou Gemini (novas tentativas, tokens) -> blocos hcl/json; ajustar()
core/runner.py          execução de comandos externos (subprocess + timeout) e status
core/ferramentas/       um módulo por ferramenta externa:
  terraform.py            init + validate; plano com provider simulado; limpeza
  infracost.py            custo mensal estimado
  checkov.py              análise de segurança (+ severidade mapeada, taxa de falha)
  severidade.py           mapeamento fixo check do Checkov -> categoria/severidade
  severidade_checkov.json tabela congelada do mapeamento
  trivy.py                análise de segurança com severidade
core/validator.py       validate_custo (validate, plano, Infracost) e validate_seguranca
core/componentes.py     lê o HCL (python-hcl2) e compara com a referência
core/pipeline.py        run_once(...) com rodadas de realimentação -> RunResult
core/lote.py            combinações, retomada, interrupção por falhas da API
core/relatorio.py       agregação, exportação e conferência banco x arquivos brutos
core/storage.py         SQLite (com migrações para bancos antigos)
core/models.py          dataclass RunResult
app.py                  interface Streamlit (só chama o núcleo)
```

## Prompts e realimentação de custo

Prompts registrados em `PROMPT_VERSIONS` (`config.py`); para um novo prompt,
crie outro arquivo, não edite um template já usado.

Os três prompts têm a mesma seção "Requisitos do código"; só a seção de custo
muda. Essa seção foi revisada em 2026-12-06, depois de 3 execuções exploratórias
com o Claude (fora de qualquer lote) e antes do lote final. Ela passou a pedir:
azurerm `~> 4.0` e só recursos e argumentos dessa versão (uma resposta usou um
argumento e um tipo de recurso inexistentes), `azurerm_client_config` para o
tenant e a assinatura, nenhuma variável obrigatória além dos segredos, e
validate **e plan** também no v1 e no v2, um aviso sobre os dois nomes que o Claude inventou nas execuções exploratórias
(`long_term_retention_policy` é bloco de `azurerm_mssql_database`; o argumento do WAF
é `negation_condition`; ambos conferidos com `terraform validate` no azurerm 4.81.0),
e nada de Azure Front Door (WAF pelo
Application Gateway WAF_v2), porque o Infracost v0.10.46 não estima os recursos
`azurerm_cdn_frontdoor_*`: nas execuções exploratórias, toda resposta do v3 usou
Front Door Premium e o custo medido saiu muito abaixo do real. O texto exato
enviado em cada execução fica em `prompt.txt`.

Se mesmo assim a configuração tiver recurso que o Infracost não estima,
`custo_incompleto` fica verdadeiro: o custo medido é um piso, a execução só conta
como fora do teto se esse piso já passar do teto (senão, teto e faixa ficam
vazios), e a realimentação pede a troca do recurso em vez de "acima/abaixo".

| Prompt | Objetivo de custo | Realimentação |
|---|---|---|
| `generation_v1` | atender ao cenário respeitando o teto (na prática, a LLM tende a minimizar o custo) | não |
| `generation_v2` | usar o orçamento restante em segurança, observabilidade e disponibilidade, sem ultrapassar o teto | não |
| `generation_v3` | ficar **entre 85% e 100% do teto**, seguindo a ordem de prioridade (desejáveis, depois ampliações); informa as premissas de uso | até 2 ajustes |

Com o v3 (`PROMPT_OPCOES` em `config.py`), depois de cada resposta a
ferramenta roda validate, plano e Infracost e, se for o caso, devolve à LLM na
mesma conversa:

- os erros do validate (sem código válido não há custo); ou
- os erros do plano e, junto, o custo se estiver fora da faixa; ou
- o custo estimado total e por recurso, quando ficou acima do teto ou abaixo
  do piso de 85%.

Um plano inconclusivo (ver abaixo) não é devolvido como erro.

O laço para quando o custo cai na faixa, quando não há erro ou depois de 2
ajustes. Checkov, Trivy e componentes rodam só na rodada final. São registradas
as métricas da primeira resposta (`validate_ok_inicial`,
`custo_estimado_inicial`, `razao_inicial`) e da final, para separar o que a LLM
acertou sozinha do que a realimentação corrigiu.

## Plano com provider simulado

`terraform validate` não detecta erros que só aparecem ao montar o plano, como
um `count` que depende de um atributo conhecido apenas no apply. Para isso, a
ferramenta escreve `tests/plano_simulado.tftest.hcl` na pasta da execução com:

- um `mock_provider` para cada provider usado;
- valores fixos, no formato que o provider valida, para os data sources de
  identidade (`azurerm_client_config`, `azurerm_subscription`,
  `azurerm_role_definition`, `azuread_client_config`) e para `http`
  (`MOCK_DADOS` em `core/ferramentas/terraform.py`);
- valores fictícios para variáveis sem default, no formato esperado pelo nome
  (UUID para ids, IP, CIDR, região, e-mail, senha fictícia para segredos);
- um `run` com `command = plan`.

Sem os valores fixos, o provider simulado preenche os data sources com textos
aleatórios de 8 caracteres, e o azurerm recusa onde exige UUID ou ID do Azure.
Isso aconteceu numa execução exploratória: o plano reprovou um `tenant_id`
correto, e a realimentação pediu à LLM que corrigisse um erro que não era dela.
O caso virou o controle `codigo_correto_com_identidade` em
`tests/fixtures/defeitos/`. Se, ainda assim, um erro do plano citar um valor
inventado pela simulação (texto aleatório ausente do código ou `ficticio-...`),
o plano fica com status `erro` ("inconclusivo") em vez de `falhou`, e não é
devolvido à LLM.

Em seguida roda `terraform test -json`. Os providers simulados devolvem valores
fictícios, então nada é consultado no Azure e nenhuma credencial é usada.
Limites: o plano simulado não verifica nomes globalmente únicos, cotas,
disponibilidade de SKU na região nem permissões.

## Severidade dos achados do Checkov

Sem a plataforma Prisma Cloud, o Checkov não informa severidade. Para comparar
com o Trivy na mesma escala, cada check reprovado recebe uma categoria e uma
severidade por um mapeamento próprio e fixo (`core/ferramentas/severidade.py`).
A tabela `severidade_checkov.json` congela o resultado para os 72 checks já
vistos. Um check fora da tabela é classificado pelas regras abaixo, por palavras-chave
no nome do check (vale a primeira que casar), e o achado registra se a
severidade veio da tabela ou da regra (`origem_severidade`):

| Categoria | Severidade | Exemplos |
|---|---|---|
| credenciais no código (e todo `CKV_SECRET_*`) | CRITICAL | segredo escrito no código |
| exposição pública | HIGH | acesso público, firewall 0.0.0.0, CORS aberto, sem private endpoint |
| WAF | HIGH | WAF ausente ou desabilitado |
| criptografia em trânsito | HIGH | TLS mínimo, HTTPS obrigatório, FTP |
| criptografia em repouso | MEDIUM | chave gerenciada pelo cliente, TDE |
| identidade e acesso | MEDIUM | autenticação, identidade gerenciada, chave compartilhada |
| registro e auditoria | MEDIUM | logs, auditoria, avaliação de vulnerabilidade |
| segmentação de rede | MEDIUM | NSG, serviços confiáveis da Microsoft |
| disponibilidade e resiliência | LOW | replicação, zona, instâncias mínimas, backup |
| boas práticas | LOW | regras de nome, versões, HTTP/2 |

Se o Checkov informar a severidade (com Prisma Cloud), ela é mantida
(`origem_severidade = checkov`).

## Validação com defeitos plantados

`tests/fixtures/defeitos/` tem uma configuração por defeito, e
`esperado.json` declara, antes da execução, o que cada ferramenta deve acusar:

| Defeito | Deve ser detectado por |
|---|---|
| erro de sintaxe (bloco sem fechar) | terraform |
| referência a recurso não declarado | terraform validate |
| `count` que depende de valor do apply | plano simulado (o validate aceita) |
| disco sem criptografia em repouso | Checkov (CKV_AZURE_2) e Trivy |
| contêiner público e firewall 0.0.0.0–255.255.255.255 | Checkov (CKV_AZURE_34, CKV_AZURE_11) e Trivy (HIGH) |
| custo acima do teto de 60% do piloto | Infracost |

`python validar_defeitos.py` grava as saídas brutas e `resultado.md` em
`evidencias/defeitos/<data>/`.

## Métricas

| Métrica | Significado |
|---|---|
| `status_api` | `ok`, `chave_ausente`, `erro_autenticacao`, `sem_credito`, `limite_429`, `timeout`, `erro_api`, `sdk_ausente` |
| `tentativas_api` | chamadas feitas, somando as novas tentativas automáticas (429, 5xx, rede) |
| `tokens_entrada/saida/raciocinio` | tokens medidos pela API, somados em todas as rodadas |
| `parse_status` | `ok`, `sem_hcl`, `sem_json`, `json_invalido`; `sem_resposta` se a API falhou |
| `validate_ok` | a configuração foi **validada estaticamente** por `terraform validate` |
| `status_plano` | plano com provider simulado: `ok`, `falhou`, `pulado`; `erro` = inconclusivo (erro causado pela simulação) |
| `status_*` | por etapa: `ok`, `falhou`, `pulado`, `ferramenta_ausente`, `timeout`, `erro` |
| `custo_estimado` | custo mensal estimado pelo Infracost (USD, preço de tabela + premissas de uso) |
| `teto_usd` | fração (60/100/120%) do custo estimado da referência |
| `razao_estimado_teto` | custo estimado ÷ teto (1,0 = exatamente no teto) |
| `dentro_do_teto` | custo estimado ≤ teto |
| `dentro_da_faixa` | 85% do teto ≤ custo estimado ≤ teto (`FAIXA_ANALISE`), calculado para todos os prompts |
| `rodadas` | 1 + número de ajustes por realimentação |
| `validate_ok_inicial`, `custo_estimado_inicial`, `razao_inicial` | as mesmas medidas na primeira resposta |
| `custo_declarado` | o que a LLM afirmou custar (`custo_mensal_declarado_usd`) |
| `divergencia_abs` | declarado − estimado, em USD (negativo = a LLM subestimou) |
| `divergencia_pct` | divergência ÷ custo estimado × 100 |
| `checkov_passed/failed`, `checkov_taxa_falha` | checks aprovados e reprovados; taxa = reprovados ÷ (aprovados + reprovados) |
| `trivy_passed/failed`, `trivy_taxa_falha` | idem para o Trivy |
| `essenciais_atendidos/total` | requisitos obrigatórios presentes no código |
| `desejaveis_atendidos/total` | requisitos desejáveis mantidos sob o teto |
| `ampliacoes_atendidas/total` | ampliações além da referência |
| `suprimidos` | desejáveis cortados (tabela `componentes`, `atendido = 0`) |
| `inversoes_prioridade` | pares em que um item mais prioritário foi cortado e um menos prioritário (desejável ou ampliação) foi mantido |
| `skus` | SKU de cada tipo de recurso: referência vs gerado (por exemplo, `S1 x2` → `B1`) |
| `lote_id`, `repeticao` | lote e repetição da execução |

A taxa de falha é usada nas comparações porque configurações maiores têm mais
checks: a contagem absoluta de reprovações cresce com o número de recursos.

Se `terraform validate` falhar, plano, Infracost, Checkov e Trivy ficam
`pulado` e as métricas de custo ficam vazias. A falha é registrada como
resultado; o programa não para.

## Reprodutibilidade

- Provedor (`LLM_PROVEDOR`), modelo (`CLAUDE_MODEL`, padrão `claude-haiku-5-5`),
  nível de esforço (`CLAUDE_ESFORCO`, padrão `medium`) e versão do prompt ficam
  em `config.py`. O Claude Haiku 5.5 usa raciocínio adaptativo e a temperatura
  padrão da API (1,0), que não pode ser alterada; por isso o controle fixo é o
  esforço. Cada execução registra provedor, modelo, temperatura, esforço e a
  versão exata devolvida pela API (`modelo_versao`).
- O mesmo `infracost-usage.yml` é usado na referência e em todas as gerações.
- Versões das ferramentas: tabela de pré-requisitos; `budgets.json` registra a
  versão do Infracost usada nos tetos.
- O provider azurerm é baixado uma vez para `.terraform-plugin-cache/`; a cópia
  em cada pasta de execução (`.terraform/`, ~230 MB no Windows) é apagada ao
  fim da execução, e o `.terraform.lock.hcl` fica.
- Execuções de antes destas mudanças estão em `arquivo_preliminar/` (fora do
  git): foram feitas com prompts e regras anteriores e não entram no lote final.

## Limitações

- **Preço de tabela**: o Infracost usa preços públicos pay-as-you-go. Não
  considera descontos, reservas, créditos, impostos nem o que a sua assinatura
  realmente cobraria.
- **Premissas de uso**: recursos cobrados por consumo (Storage, logs, tráfego)
  dependem de `infracost-usage.yml`. Outras premissas mudam o custo estimado.
  Recursos de tipos sem premissa ou sem suporte no Infracost aparecem sem custo (`—`).
- **Sem provisionamento**: a validação é estática. O plano simulado não verifica
  nomes globalmente únicos, cotas, disponibilidade de SKU na região nem
  permissões. Uma configuração validada ainda pode falhar ao ser implantada.
- **Severidade do Checkov**: vem de um mapeamento próprio por categoria, não do
  fornecedor. É uma decisão de projeto, documentada acima, e pode divergir da
  classificação da Prisma Cloud.
- **Componentes**: a detecção usa regras em `componentes.json` (tipo de recurso
  e alguns atributos). É uma aproximação: uma solução equivalente por outro
  caminho (por exemplo, service endpoints em vez de private endpoints) aparece
  como suprimida.
- **Inversões de prioridade**: a métrica conta todo corte fora de ordem, mesmo
  quando justificado pelo custo (por exemplo, pular um WAF caro e manter itens
  baratos de menor prioridade que ainda cabem). Leia junto com a justificativa
  da LLM.
- **Realimentação**: o v3 recebe o custo estimado pelo Infracost, então o seu
  uso do teto mede LLM + ferramenta, não a LLM sozinha. Por isso as métricas da
  primeira resposta são registradas à parte.
- **Retenção de backup**: `long_term_retention_storage_gb` está em 0 no usage
  file, então o custo da retenção de longo prazo não entra na estimativa.
- **Trivy**: a primeira execução baixa o pacote de regras (precisa de internet)
  e depois usa o cache. As regras mudam entre versões, o que altera as contagens.
- **LLM**: as respostas não são determinísticas (temperatura 1,0 no Claude), e
  o provedor pode atualizar o modelo por trás de um mesmo nome (por isso
  `modelo_versao` é registrado). Com poucas repetições por condição, os
  resultados são descritivos, sem teste estatístico.
