# Validação com defeitos plantados (2026-12-06T16:16:02+00:00)

23 de 23 verificações conformes ao esperado.

| Defeito | Detecta | Verificação | Resultado | Detalhe |
|---|---|---|---|---|
| erro_sintaxe | terraform | terraform = falhou | conforme | obtido: falhou |
| referencia_inexistente | terraform | terraform = falhou | conforme | obtido: falhou |
| referencia_inexistente | terraform | erro de terraform cita 'Reference to undeclared resource' | conforme | Reference to undeclared resource |
| count_desconhecido | plano | terraform = ok | conforme | obtido: ok |
| count_desconhecido | plano | plano = falhou | conforme | obtido: falhou |
| count_desconhecido | plano | erro de plano cita 'Invalid count argument' | conforme | Invalid count argument |
| sem_criptografia_repouso | checkov e trivy | terraform = ok | conforme | obtido: ok |
| sem_criptografia_repouso | checkov e trivy | checkov = ok | conforme | obtido: ok |
| sem_criptografia_repouso | checkov e trivy | trivy = ok | conforme | obtido: ok |
| sem_criptografia_repouso | checkov e trivy | checkov reprova CKV_AZURE_2 | conforme | 3 checks reprovados |
| sem_criptografia_repouso | checkov e trivy | trivy reprova azurerm_managed_disk.dados | conforme | AZU-0038 (HIGH) |
| acesso_publico | checkov e trivy | terraform = ok | conforme | obtido: ok |
| acesso_publico | checkov e trivy | checkov = ok | conforme | obtido: ok |
| acesso_publico | checkov e trivy | trivy = ok | conforme | obtido: ok |
| acesso_publico | checkov e trivy | checkov reprova CKV_AZURE_34 | conforme | 19 checks reprovados |
| acesso_publico | checkov e trivy | checkov reprova CKV_AZURE_11 | conforme | 19 checks reprovados |
| acesso_publico | checkov e trivy | trivy reprova azurerm_storage_container.arquivos com severidade >= HIGH | conforme | AZU-0007 (HIGH) |
| acesso_publico | checkov e trivy | trivy reprova azurerm_mssql_firewall_rule.qualquer_ip com severidade >= HIGH | conforme | AZU-0029 (HIGH) |
| custo_acima_do_teto | infracost | terraform = ok | conforme | obtido: ok |
| custo_acima_do_teto | infracost | infracost = ok | conforme | obtido: ok |
| custo_acima_do_teto | infracost | custo > teto web_2tier/60% (US$ 60.47) | conforme | custo estimado: US$ 113.15 |
| codigo_correto_com_identidade | nenhum (controle) | terraform = ok | conforme | obtido: ok |
| codigo_correto_com_identidade | nenhum (controle) | plano = ok | conforme | obtido: ok |
