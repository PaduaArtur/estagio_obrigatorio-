Aplicação web em duas camadas, de pequeno porte e em produção.

- Camada web: uma aplicação web em Python, hospedada no Azure App Service em
  Linux, acessível publicamente apenas por HTTPS. Precisa ficar disponível
  continuamente (sem hibernar por inatividade) e atende um tráfego modesto e
  estável, da ordem de algumas centenas de usuários por dia.
- Camada de dados: um banco de dados relacional gerenciado no Azure SQL
  Database, usado pela aplicação para dados transacionais, com algumas dezenas
  de gigabytes de dados. O banco não deve aceitar conexões arbitrárias da
  internet.
- Arquivos: uma Storage Account com um contêiner privado de blobs para os
  arquivos enviados pelos usuários, com cerca de 50 GB armazenados e acesso
  frequente.

Todos os recursos ficam em uma única região e em um único resource group.
Não é necessário alta disponibilidade multirregião.
