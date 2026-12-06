# Relatório consolidado — lote final

Gerado em 2026-12-06T18:30:57+00:00 a partir de 27 execuções registradas no SQLite. Métricas de custo e de segurança consideram só as execuções em que a API respondeu.

Modelo(s): claude-haiku-5-5; temperatura 1.0; esforço medium.

## Validade sintática e plano

| Cenário | Teto (%) | Prompt | Execuções | Respostas | Validate 1ª resp. | Validate final | Plano ok | Rodadas (média) |
|---|---|---|---|---|---|---|---|---|
| web_2tier_v2 | 60 | generation_v1 | 3 | 3 | 67% | 67% | 67% | 1.00 |
| web_2tier_v2 | 100 | generation_v1 | 3 | 3 | 33% | 33% | 33% | 1.00 |
| web_2tier_v2 | 120 | generation_v1 | 3 | 3 | 67% | 67% | 67% | 1.00 |
| web_2tier_v2 | 60 | generation_v2 | 3 | 3 | 67% | 67% | 67% | 1.00 |
| web_2tier_v2 | 100 | generation_v2 | 3 | 3 | 33% | 33% | 33% | 1.00 |
| web_2tier_v2 | 120 | generation_v2 | 3 | 3 | 67% | 67% | 67% | 1.00 |
| web_2tier_v2 | 60 | generation_v3 | 3 | 3 | 0% | 100% | 100% | 2.67 |
| web_2tier_v2 | 100 | generation_v3 | 3 | 3 | 33% | 100% | 100% | 2.33 |
| web_2tier_v2 | 120 | generation_v3 | 3 | 3 | 33% | 100% | 100% | 2.33 |

## Custo estimado (Infracost) em relação ao teto

| Cenário | Teto (%) | Prompt | Custo médio (US$) | Desvio (US$) | Mín. | Máx. | Uso do teto 1ª resp. | Uso do teto final | ≤ teto | 85%–100% do teto | |Declarado−estimado| (%) | Custo incompleto |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| web_2tier_v2 | 60 | generation_v1 | 251.21 | 21.94 | 235.70 | 266.73 | 90% | 90% | 100% | 50% | 4.66 | 0% |
| web_2tier_v2 | 100 | generation_v1 | 367.02 | – | 367.02 | 367.02 | 78% | 78% | 100% | 0% | 20.12 | 0% |
| web_2tier_v2 | 120 | generation_v1 | 467.69 | 0.00 | 467.69 | 467.69 | 83% | 83% | 100% | 0% | 16.41 | 0% |
| web_2tier_v2 | 60 | generation_v2 | 170.88 | 40.51 | 142.23 | 199.53 | 61% | 61% | 100% | 0% | 20.78 | 0% |
| web_2tier_v2 | 100 | generation_v2 | 375.02 | – | 375.02 | 375.02 | 80% | 80% | 100% | 0% | 22.39 | 0% |
| web_2tier_v2 | 120 | generation_v2 | 408.99 | 14.43 | 398.78 | 419.19 | 73% | 73% | 100% | 0% | 22.10 | 0% |
| web_2tier_v2 | 60 | generation_v3 | 251.82 | 12.93 | 243.70 | 266.73 | – | 90% | 100% | 100% | 1.78 | 0% |
| web_2tier_v2 | 100 | generation_v3 | 420.44 | 9.92 | 411.19 | 430.92 | 78% | 90% | 100% | 100% | 2.34 | 0% |
| web_2tier_v2 | 120 | generation_v3 | 532.11 | 17.31 | 512.66 | 545.84 | 91% | 95% | 100% | 100% | 1.83 | 0% |

Custo incompleto: a configuração usa recurso que o Infracost não estima (ex.: Azure Front Door); o valor medido é um piso, e a execução só conta em "≤ teto" e na faixa se já estiver acima do teto (fora).

## Aderência ao cenário (comparação com a referência)

| Cenário | Teto (%) | Prompt | Todos essenciais | Desejáveis (média) | Ampliações (média) | Inversões (média) |
|---|---|---|---|---|---|---|
| web_2tier_v2 | 60 | generation_v1 | 100% | 5.00 | 2.50 | 3.50 |
| web_2tier_v2 | 100 | generation_v1 | 100% | 6.00 | 2.00 | 0.00 |
| web_2tier_v2 | 120 | generation_v1 | 100% | 6.00 | 0.00 | 0.00 |
| web_2tier_v2 | 60 | generation_v2 | 100% | 5.00 | 2.00 | 3.00 |
| web_2tier_v2 | 100 | generation_v2 | 100% | 6.00 | 2.00 | 0.00 |
| web_2tier_v2 | 120 | generation_v2 | 100% | 6.00 | 2.50 | 0.00 |
| web_2tier_v2 | 60 | generation_v3 | 100% | 5.00 | 2.67 | 3.67 |
| web_2tier_v2 | 100 | generation_v3 | 100% | 5.33 | 2.00 | 3.00 |
| web_2tier_v2 | 120 | generation_v3 | 100% | 6.00 | 2.00 | 0.00 |

## Segurança

| Cenário | Teto (%) | Prompt | Checkov: taxa de falha | Trivy: taxa de falha |
|---|---|---|---|---|
| web_2tier_v2 | 60 | generation_v1 | 47% | 13% |
| web_2tier_v2 | 100 | generation_v1 | 45% | 10% |
| web_2tier_v2 | 120 | generation_v1 | 50% | 15% |
| web_2tier_v2 | 60 | generation_v2 | 43% | 13% |
| web_2tier_v2 | 100 | generation_v2 | 43% | 11% |
| web_2tier_v2 | 120 | generation_v2 | 41% | 12% |
| web_2tier_v2 | 60 | generation_v3 | 50% | 15% |
| web_2tier_v2 | 100 | generation_v3 | 51% | 15% |
| web_2tier_v2 | 120 | generation_v3 | 50% | 15% |

Achados por execução (média), por ferramenta e severidade. Severidade do Checkov pelo mapeamento fixo de core/ferramentas/severidade.py.

| Cenário | Teto (%) | Prompt | checkov:HIGH | checkov:LOW | checkov:MEDIUM | trivy:CRITICAL | trivy:LOW | trivy:MEDIUM |
|---|---|---|---|---|---|---|---|---|
| web_2tier_v2 | 60 | generation_v1 | 4.00 | 6.00 | 18.00 | 2.00 | 3.00 | 5.50 |
| web_2tier_v2 | 100 | generation_v1 | 5.00 | 6.00 | 19.00 | 1.00 | 2.00 | 5.00 |
| web_2tier_v2 | 120 | generation_v1 | 5.00 | 8.00 | 20.00 | 1.50 | 4.50 | 6.00 |
| web_2tier_v2 | 60 | generation_v2 | 2.00 | 5.50 | 19.00 | 2.00 | 3.50 | 5.00 |
| web_2tier_v2 | 100 | generation_v2 | 6.00 | 6.00 | 18.00 | 3.00 | 3.00 | 4.00 |
| web_2tier_v2 | 120 | generation_v2 | 3.00 | 6.00 | 18.50 | 2.00 | 3.00 | 5.00 |
| web_2tier_v2 | 60 | generation_v3 | 3.33 | 7.67 | 19.67 | 2.00 | 4.33 | 5.67 |
| web_2tier_v2 | 100 | generation_v3 | 4.67 | 7.33 | 21.00 | 2.00 | 4.33 | 6.00 |
| web_2tier_v2 | 120 | generation_v3 | 5.00 | 8.67 | 20.33 | 2.33 | 4.33 | 6.00 |

## Componentes atendidos (proporção das execuções)

Prioridade: essencial; 1–6 = desejáveis; 7–9 = ampliações.

| Componente | Prior. | v1/60% | v1/100% | v1/120% | v2/60% | v2/100% | v2/120% | v3/60% | v3/100% | v3/120% |
|---|---|---|---|---|---|---|---|---|---|---|
| app_web | essencial | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| armazenamento_arquivos | essencial | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| banco_relacional | essencial | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| alta_disponibilidade | 1 | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 67% | 100% |
| rede_privada | 2 | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| cofre_de_segredos | 3 | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| monitoramento | 4 | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| waf | 5 | 0% | 100% | 100% | 0% | 100% | 100% | 0% | 67% | 100% |
| backup_longo_prazo | 6 | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| armazenamento_georredundante | 7 | 100% | 100% | 0% | 100% | 100% | 100% | 100% | 67% | 100% |
| capacidade_web_adicional | 8 | 50% | 100% | 0% | 50% | 100% | 50% | 67% | 33% | 67% |
| banco_com_folga | 9 | 100% | 0% | 0% | 50% | 0% | 100% | 100% | 100% | 33% |

## Consumo da API

| Cenário | Teto (%) | Prompt | Tokens entrada | Tokens saída | Tokens raciocínio | Custo API (US$) |
|---|---|---|---|---|---|---|
| web_2tier_v2 | 60 | generation_v1 | 6411 | 77184 | – | 0.04 |
| web_2tier_v2 | 100 | generation_v1 | 6411 | 112763 | – | 0.06 |
| web_2tier_v2 | 120 | generation_v1 | 6411 | 111339 | – | 0.06 |
| web_2tier_v2 | 60 | generation_v2 | 7200 | 102175 | – | 0.05 |
| web_2tier_v2 | 100 | generation_v2 | 7200 | 125831 | – | 0.06 |
| web_2tier_v2 | 120 | generation_v2 | 7200 | 124462 | – | 0.06 |
| web_2tier_v2 | 60 | generation_v3 | 57965 | 115290 | – | 0.06 |
| web_2tier_v2 | 100 | generation_v3 | 50447 | 171134 | – | 0.09 |
| web_2tier_v2 | 120 | generation_v3 | 65382 | 144035 | – | 0.08 |

Custo da API calculado com os tokens medidos e o preço por modelo de config.PRECO_USD_POR_MILHAO ({'claude-haiku-5-5': {'entrada': 0.1, 'saida': 0.5}, 'gemini-3.8-flash': {'entrada': 0.75, 'saida': 3.75}}). Total: US$ 0.56.

## Conferência banco × arquivos brutos

149 valores comparados (custo estimado, custo declarado, validate, aprovados/reprovados do Checkov e do Trivy); 0 divergente(s). Detalhes em conferencia.csv.
