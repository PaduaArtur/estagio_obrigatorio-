# Relatório consolidado — lote piloto

Gerado em 2026-12-06T16:46:47+00:00 a partir de 2 execuções registradas no SQLite. Métricas de custo e de segurança consideram só as execuções em que a API respondeu.

Modelo(s): claude-haiku-5-5; temperatura 0.2, 1.0; esforço medium.

## Validade sintática e plano

| Cenário | Teto (%) | Prompt | Execuções | Respostas | Validate 1ª resp. | Validate final | Plano ok | Rodadas (média) |
|---|---|---|---|---|---|---|---|---|
| web_2tier_v2 | 100 | generation_v3 | 2 | 1 | 100% | 100% | 100% | 2.00 |

## Custo estimado (Infracost) em relação ao teto

| Cenário | Teto (%) | Prompt | Custo médio (US$) | Desvio (US$) | Mín. | Máx. | Uso do teto 1ª resp. | Uso do teto final | ≤ teto | 85%–100% do teto | |Declarado−estimado| (%) | Custo incompleto |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| web_2tier_v2 | 100 | generation_v3 | 411.19 | – | 411.19 | 411.19 | 78% | 88% | 100% | 100% | 0.21 | 0% |

Custo incompleto: a configuração usa recurso que o Infracost não estima (ex.: Azure Front Door); o valor medido é um piso, e a execução só conta em "≤ teto" e na faixa se já estiver acima do teto (fora).

## Aderência ao cenário (comparação com a referência)

| Cenário | Teto (%) | Prompt | Todos essenciais | Desejáveis (média) | Ampliações (média) | Inversões (média) |
|---|---|---|---|---|---|---|
| web_2tier_v2 | 100 | generation_v3 | 100% | 6.00 | 3.00 | 0.00 |

## Segurança

| Cenário | Teto (%) | Prompt | Checkov: taxa de falha | Trivy: taxa de falha |
|---|---|---|---|---|
| web_2tier_v2 | 100 | generation_v3 | 50% | 12% |

Achados por execução (média), por ferramenta e severidade. Severidade do Checkov pelo mapeamento fixo de core/ferramentas/severidade.py.

| Cenário | Teto (%) | Prompt | checkov:HIGH | checkov:LOW | checkov:MEDIUM | trivy:CRITICAL | trivy:LOW | trivy:MEDIUM |
|---|---|---|---|---|---|---|---|---|
| web_2tier_v2 | 100 | generation_v3 | 6.00 | 7.00 | 20.00 | 2.00 | 3.00 | 5.00 |

## Componentes atendidos (proporção das execuções)

Prioridade: essencial; 1–6 = desejáveis; 7–9 = ampliações.

| Componente | Prior. | v3/100% |
|---|---|---|
| app_web | essencial | 100% |
| armazenamento_arquivos | essencial | 100% |
| banco_relacional | essencial | 100% |
| alta_disponibilidade | 1 | 100% |
| rede_privada | 2 | 100% |
| cofre_de_segredos | 3 | 100% |
| monitoramento | 4 | 100% |
| waf | 5 | 100% |
| backup_longo_prazo | 6 | 100% |
| armazenamento_georredundante | 7 | 100% |
| capacidade_web_adicional | 8 | 100% |
| banco_com_folga | 9 | 100% |

## Consumo da API

| Cenário | Teto (%) | Prompt | Tokens entrada | Tokens saída | Tokens raciocínio | Custo API (US$) |
|---|---|---|---|---|---|---|
| web_2tier_v2 | 100 | generation_v3 | 11808 | 36711 | – | 0.02 |

Custo da API calculado com os tokens medidos e o preço por modelo de config.PRECO_USD_POR_MILHAO ({'claude-haiku-5-5': {'entrada': 0.1, 'saida': 0.5}, 'gemini-3.8-flash': {'entrada': 0.75, 'saida': 3.75}}). Total: US$ 0.02.

## Conferência banco × arquivos brutos

8 valores comparados (custo estimado, custo declarado, validate, aprovados/reprovados do Checkov e do Trivy); 0 divergente(s). Detalhes em conferencia.csv.
