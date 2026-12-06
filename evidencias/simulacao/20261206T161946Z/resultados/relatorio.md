# Relatório consolidado — lote simulacao

Gerado em 2026-12-06T16:21:38+00:00 a partir de 3 execuções registradas no SQLite. Métricas de custo e de segurança consideram só as execuções em que a API respondeu.

Modelo(s): simulado-sem-api; temperatura 1.0; esforço medium.

## Validade sintática e plano

| Cenário | Teto (%) | Prompt | Execuções | Respostas | Validate 1ª resp. | Validate final | Plano ok | Rodadas (média) |
|---|---|---|---|---|---|---|---|---|
| web_2tier_v2 | 100 | generation_v1 | 1 | 1 | 100% | 100% | 100% | 1.00 |
| web_2tier_v2 | 120 | generation_v2 | 1 | 1 | 100% | 100% | 100% | 1.00 |
| web_2tier_v2 | 60 | generation_v3 | 1 | 1 | 100% | 100% | 100% | 3.00 |

## Custo estimado (Infracost) em relação ao teto

| Cenário | Teto (%) | Prompt | Custo médio (US$) | Desvio (US$) | Mín. | Máx. | Uso do teto 1ª resp. | Uso do teto final | ≤ teto | 85%–100% do teto | |Declarado−estimado| (%) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| web_2tier_v2 | 100 | generation_v1 | 467.69 | – | 467.69 | 467.69 | 100% | 100% | 100% | 100% | 3.78 |
| web_2tier_v2 | 120 | generation_v2 | 467.69 | – | 467.69 | 467.69 | 83% | 83% | 100% | 0% | 3.78 |
| web_2tier_v2 | 60 | generation_v3 | 467.69 | – | 467.69 | 467.69 | 167% | 167% | 0% | 0% | 3.78 |

## Aderência ao cenário (comparação com a referência)

| Cenário | Teto (%) | Prompt | Todos essenciais | Desejáveis (média) | Ampliações (média) | Inversões (média) |
|---|---|---|---|---|---|---|
| web_2tier_v2 | 100 | generation_v1 | 100% | 6.00 | 0.00 | 0.00 |
| web_2tier_v2 | 120 | generation_v2 | 100% | 6.00 | 0.00 | 0.00 |
| web_2tier_v2 | 60 | generation_v3 | 100% | 6.00 | 0.00 | 0.00 |

## Segurança

| Cenário | Teto (%) | Prompt | Checkov: taxa de falha | Trivy: taxa de falha |
|---|---|---|---|---|
| web_2tier_v2 | 100 | generation_v1 | 39% | 10% |
| web_2tier_v2 | 120 | generation_v2 | 39% | 10% |
| web_2tier_v2 | 60 | generation_v3 | 39% | 10% |

Achados por execução (média), por ferramenta e severidade. Severidade do Checkov pelo mapeamento fixo de core/ferramentas/severidade.py.

| Cenário | Teto (%) | Prompt | checkov:HIGH | checkov:LOW | checkov:MEDIUM | trivy:CRITICAL | trivy:LOW | trivy:MEDIUM |
|---|---|---|---|---|---|---|---|---|
| web_2tier_v2 | 100 | generation_v1 | 4.00 | 4.00 | 18.00 | 1.00 | 2.00 | 5.00 |
| web_2tier_v2 | 120 | generation_v2 | 4.00 | 4.00 | 18.00 | 1.00 | 2.00 | 5.00 |
| web_2tier_v2 | 60 | generation_v3 | 4.00 | 4.00 | 18.00 | 1.00 | 2.00 | 5.00 |

## Componentes atendidos (proporção das execuções)

Prioridade: essencial; 1–6 = desejáveis; 7–9 = ampliações.

| Componente | Prior. | v1/100% | v2/120% | v3/60% |
|---|---|---|---|---|
| app_web | essencial | 100% | 100% | 100% |
| armazenamento_arquivos | essencial | 100% | 100% | 100% |
| banco_relacional | essencial | 100% | 100% | 100% |
| alta_disponibilidade | 1 | 100% | 100% | 100% |
| rede_privada | 2 | 100% | 100% | 100% |
| cofre_de_segredos | 3 | 100% | 100% | 100% |
| monitoramento | 4 | 100% | 100% | 100% |
| waf | 5 | 100% | 100% | 100% |
| backup_longo_prazo | 6 | 100% | 100% | 100% |
| armazenamento_georredundante | 7 | 0% | 0% | 0% |
| capacidade_web_adicional | 8 | 0% | 0% | 0% |
| banco_com_folga | 9 | 0% | 0% | 0% |

## Consumo da API

| Cenário | Teto (%) | Prompt | Tokens entrada | Tokens saída | Tokens raciocínio | Custo API (US$) |
|---|---|---|---|---|---|---|
| web_2tier_v2 | 100 | generation_v1 | – | – | – | 0.00 |
| web_2tier_v2 | 120 | generation_v2 | – | – | – | 0.00 |
| web_2tier_v2 | 60 | generation_v3 | – | – | – | 0.00 |

Custo da API calculado com os tokens medidos e o preço por modelo de config.PRECO_USD_POR_MILHAO ({'claude-haiku-5-5': {'entrada': 0.1, 'saida': 0.5}, 'gemini-3.8-flash': {'entrada': 0.75, 'saida': 3.75}}). Total: US$ 0.00.

## Conferência banco × arquivos brutos

21 valores comparados (custo estimado, custo declarado, validate, aprovados/reprovados do Checkov e do Trivy); 0 divergente(s). Detalhes em conferencia.csv.
