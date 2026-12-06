Aplicação web em duas camadas, de pequeno porte e em produção, com requisitos
essenciais e requisitos desejáveis em ordem de prioridade.

Contexto: uma aplicação web em Python atende algumas centenas de usuários por
dia, com tráfego estável. Ela guarda dados transacionais (algumas dezenas de
gigabytes) em um banco relacional e cerca de 50 GB de arquivos enviados pelos
usuários. Todos os recursos ficam em uma única região e em um único resource
group; não é necessária alta disponibilidade multirregião.

## Requisitos essenciais (obrigatórios)

1. Camada web: a aplicação hospedada no Azure App Service em Linux, acessível
   apenas por HTTPS e disponível continuamente (sem hibernar por inatividade).
2. Camada de dados: um banco relacional gerenciado no Azure SQL Database, que
   não aceite conexões arbitrárias da internet.
3. Arquivos: uma Storage Account com um contêiner privado de blobs para os
   arquivos dos usuários.

## Requisitos desejáveis (em ordem de prioridade, do mais para o menos importante)

1. Alta disponibilidade da camada web: pelo menos duas instâncias da aplicação
   em execução, para que ela continue disponível se uma instância falhar.
2. Rede privada: o banco de dados e o armazenamento de arquivos acessíveis
   apenas por rede privada, sem acesso público, com a aplicação conectada a
   essa rede.
3. Gerenciamento de segredos: a senha do banco e demais segredos guardados em
   um cofre de segredos gerenciado e lidos pela aplicação com identidade
   gerenciada, e não escritos nas configurações da aplicação.
4. Monitoramento: monitoramento de desempenho e de erros da aplicação, com os
   logs centralizados.
5. Firewall de aplicação web (WAF) na frente da aplicação, bloqueando ataques
   comuns, com a aplicação aceitando tráfego apenas a partir dele.
6. Retenção de backups do banco de dados por pelo menos 12 meses.

## Ampliações (opcionais, em ordem de prioridade)

Use apenas o orçamento que sobrar depois dos requisitos desejáveis que couberem:

1. Redundância geográfica dos arquivos: os arquivos dos usuários replicados em
   uma segunda região.
2. Capacidade adicional da camada web: pelo menos três instâncias da aplicação.
3. Folga no banco de dados: um nível de serviço com mais capacidade de
   processamento do que o mínimo adequado à carga atual, para crescimento.

Os requisitos essenciais são obrigatórios. Se o orçamento não comportar todos
os requisitos desejáveis, abra mão primeiro dos de menor prioridade (os últimos
da lista) e mantenha os de maior prioridade.
