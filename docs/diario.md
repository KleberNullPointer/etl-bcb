# Diário do projeto etl-bcb

Registro das minhas impressões, dificuldades e decisões a cada fase.

## Fase 0: ambiente e repositório

**O que foi feito:** estrutura de pastas, Postgres no Docker Compose, primeiro commit.

**Problemas que apareceram e como resolvi:**
- O `Copy-Item` não encontrava o `.env.example`. O arquivo não estava com o nome exato (suspeito de extensão escondida, tipo `.txt`) (confirme). Depois de corrigir o nome, o comando funcionou.
- O `docker compose up` falhou com erro de conexão ao `dockerDesktopLinuxEngine`: o motor do Docker Desktop não estava rodando. Abri o Docker Desktop, esperei o motor iniciar (confirme) e o container do Postgres subiu.
- O `git push` deu "Repository not found" porque o repositório ainda não existia no GitHub. Criei o repositório vazio, sem README, e refiz o push (confirme).

**O que aprendi:**
- No Windows, o Docker só funciona com o Docker Desktop aberto e o motor rodando, e a mensagem de erro não deixa isso óbvio.
- O `.env` fica só na minha máquina; o `.env.example` é o molde que vai para o GitHub. Conferir o `git status` antes do commit evita subir senha por engano.

## Fase 1: extração da API SGS do Banco Central

### 1.1 Exploração da API (no navegador e no curl)

| Teste | Status | O que veio |
|---|---|---|
| Série 1 (dólar), 01/12 a 11/12/2026 | 200 | 9 registros, só dias úteis |
| Série 432 (Selic meta), 01/10 a 11/12/2026 | 200 | 1 registro por dia, inclusive fim de semana, valor repetido (13.75) |
| Série 433 (IPCA), 01/01 a 11/12/2026 | 200 | 11 registros mensais, dia 1 de cada mês |
| Série 1 sem datas | 406 | JSON de erro: janela máxima de 10 anos em série diária, `dataInicial` obrigatória |
| Série 1, janela de 01/01/2010 a 11/12/2026 | 406 | Mesmo erro da janela de 10 anos |
| `/ultimos/5` | 200 | 5 registros |
| `/ultimos/25` | 400 | "A quantidade máxima de valores deve ser 20" |

**Observações sobre os dados:**
- As datas vêm como `dd/mm/aaaa` e os valores vêm como **texto**.
- Dólar: só dias úteis. Selic: todos os dias. IPCA: mensal.
- IPCA: a data é o mês de referência e o valor é a variação mensal em %, não um índice (houve um valor negativo, `-0.32`, em agosto).
- Os erros da API têm dois formatos de JSON diferentes (`error` e `erro`).
- O cabeçalho `Date` da resposta vem em UTC, então o "hoje" da API pode estar um dia à frente do meu.
- A resposta tem `cache-control: public, max-age=900` e `etag`, ou seja, há cache na frente da API.

### 1.2 Experimento com requests e pandas

- O `requests` codifica as barras das datas como `%2F` na URL, e a API aceitou normalmente.
- Janela maior que 10 anos: status 406 e o corpo vem como `dict` (um erro), não como lista.
- O `raise_for_status()` só diz "406 Client Error: Not Acceptable" e a URL. A mensagem explicativa do BCB não aparece, então preciso montar a exceção por conta própria, incluindo o texto da resposta.
- A conversão funciona: `pd.to_datetime(..., format="%d/%m/%Y")` e `pd.to_numeric` geram `datetime64` e `float64`.
- Num primeiro experimento as colunas apareciam como `object`; depois, como `str`. O VS Code estava usando o Python global em vez do `.venv`. Selecionei o interpretador do `.venv` (confirme) e o comportamento passou a ser o do pandas do ambiente.

### 1.3 Versões e ambiente

- Versões em uso (`pip show`): pandas 3.1.2 e requests 2.34.2.
- **Decisão:** fixar versões exatas no `requirements.txt` (`pandas==3.1.2` e `requests==2.34.2`). Motivo: reprodutibilidade. Quem clonar o repositório, ou rodar em outra máquina daqui a meses, terá o mesmo comportamento que eu vi. Em troca, atualizo as versões manualmente.
- Fixei só as bibliotecas que uso diretamente; as indiretas o `pip` resolve.
- Pendente: o `python-dateutil` agora é importado diretamente no código, então preciso decidir se entra no `requirements.txt` com versão fixa (confirme a decisão).

### 1.4 Implementação do `src/extract.py`

Três funções:
- `gerar_janelas`: divide o período em janelas de até 10 anos, sem sobreposição e sem lacunas (início + 10 anos - 1 dia).
- `extrair_janela`: chama a API; levanta `ErroSGS` em falha de rede, status não-2xx ou corpo que não é lista, sempre com a mensagem do BCB. Reconhece os dois formatos de erro.
- `extrair_serie`: percorre as janelas e salva em `data/raw/<série>/<início>_<fim>.json`, escrevendo num arquivo temporário e renomeando, para nunca sobrar JSON pela metade.

**Decisões de projeto:**
- O caminho de saída é calculado a partir do próprio arquivo (`Path(__file__)`), para não depender de onde o terminal está.
- Rodar de novo sobrescreve os mesmos arquivos (idempotente).
- Se uma janela falhar, as anteriores já estão salvas e a exceção sobe.
- A função não faz retry.

**Resultado da primeira execução real:**

| Série | Registros 2016–2025 | Registros 2026 |
|---|---|---|
| 1 (dólar) | 2510 | 238 |
| 432 (Selic meta) | 3653 | 349 |
| 433 (IPCA) | 120 | 11 |

- A janela `2016-01-01` a `2025-12-31` (10 anos menos 1 dia) foi aceita pela API. Não testei a de exatamente 10 anos.
- 3653 registros na Selic = todos os dias corridos de 10 anos. O IPCA tem 120 meses em 10 anos.
- **Episódio do 304:** na primeira execução, a série 433 retornou status **304 (Not Modified)** com corpo vazio, e a extração falhou com `ErroSGS`. Na segunda execução, não se repetiu e as três séries funcionaram. Não sei a causa. Hipótese (não verificada): comportamento do servidor ou da camada de cache. Observação: o `resp.ok` do `requests` é verdadeiro para status abaixo de 400, então foi a checagem "o corpo é lista?" que pegou o problema. Corrigi a mensagem de erro para mostrar `(corpo vazio)` quando o corpo é vazio (confirme que apliquei).

### 1.5 Decisão: onde fazer o retry

| | Airflow | Dentro da função |
|---|---|---|
| Granularidade | Refaz a tarefa inteira | Refaz só a janela que falhou |
| Visibilidade | Alta (interface, logs por tentativa) | Baixa, a menos que eu registre em log |
| Falhas cobertas | Todas (rede, processo, worker) | Só as que a função enxerga |
| Código | Quase nenhum (configuração) | Mais código e decisões |
| Risco | Mascarar problemas com retry demais | Retry duplicado (função × Airflow) |

- **Decisão:** retry no Airflow. Motivo: simplicidade, visibilidade na interface, e granularidade irrelevante hoje (2 janelas por série).
- **O que me faria mudar de ideia:** se o 304 (ou outro erro passageiro) se mostrar frequente, ou se o histórico crescer a ponto de refazer a tarefa inteira ficar caro.
- **Pendência para a Fase 4:** distinguir erros passageiros (304, 5xx, timeout, rede) de definitivos (406, 400), para o Airflow não gastar tentativas com erros que nunca vão passar (`AirflowFailException`).

### Minhas impressões


Gastei um bom tempo configurando ambientes pro desenvolvimento da pipeline etl, descrevendo as versões, foi bem interessante pra entender como deixar meu trabalho mais legivel e facilitar a reprodutibilidade dos métodos aqui envolvidos. Ao explorar os dados achei também interessante que alguns dados deram erro no momento da requisição como os dado de IPCA e a partir disso tive que tomar uma decisão sobre como tratar esse erro. O que eu estou gastando mais tempo é com probelmas de alto nível e documentaçã do que com código em si. Inclusive tenho suado o Claude pra dar suporte no código no que eu achar que é preciso, refatorar meu código, ou fazer análises de possibilidades.

### Decisões ainda em aberto

- **Rastreabilidade:** o JSON bruto guarda só os dados, não quando foram extraídos. Onde registrar a data da extração (nome do arquivo, dentro do JSON, arquivo ao lado)?
- **Falha parcial:** hoje, se uma janela falha, as anteriores ficam salvas. Prefiro assim ou tudo-ou-nada?
- **Série mensal:** para o IPCA, dividir em janelas de 10 anos é desnecessário. Vale uma regra especial por tipo de série?


## Fase 2: transformação e carga (silver)

### 2.1 Modelagem dos dados

**Contexto:** antes de escrever qualquer código de transformação, desenhei como os dados ficam guardados no Postgres (camada silver). A modelagem seguiu as três etapas do curso: conceitual, lógico e (a seguir) físico.

**Decisão principal: formato longo (opção B).** Em vez de uma tabela por série (dólar, Selic, IPCA), escolhi duas tabelas genéricas: uma de séries (o "catálogo") e uma de observações (os valores). Motivo: quero expandir o projeto com o yfinance, e com esse formato uma fonte nova vira linhas novas no catálogo, sem tabelas novas e sem repetir o código de carga. Em troca, a coluna `valor` mistura unidades (R$, % ao ano, % ao mês), então a descrição de cada série precisa estar no catálogo.

**Entidades:** Série, Observação e Carga.

**Outras decisões:**

| Decisão | O que escolhi | Por quê |
|---|---|---|
| Identificar a série | Chave composta `(fonte, cod_fonte)` | O código do BCB é número e o do yfinance é texto; a observação fica legível sem consultar o catálogo. Custo: essas duas colunas se repetem em cada observação |
| Tipo do valor | `NUMERIC` sem restrição | Exatidão, sem erro de arredondamento e sem truncar casas decimais |
| Rastreabilidade | Tabela de cargas separada, com primeira e última carga em cada observação | Saber quando e por qual execução cada linha entrou e foi atualizada pela última vez |
| Periodicidade | Coluna descritiva na série | Documenta como a série funciona (diária, mensal); a validação fica para a Fase 3 |
| Métrica | Faz parte da chave da observação; nas séries do BCB, o nome é `valor` | Ações têm vários valores por data (abertura, fechamento...) e o modelo já deixa espaço para isso |
| Fonte | Valores restritos (`BCB`, `YFINANCE`) | Evita variações de escrita que virariam fontes diferentes |

**Com isso, resolvi duas dúvidas que estavam abertas da Fase 1:** a rastreabilidade (agora vem da tabela de cargas) e onde registrar a origem de cada linha.

### O episódio da conversão no brModelo

Desenhei o modelo conceitual no brModelo e converti automaticamente para o lógico. O resultado saiu errado: as chaves estrangeiras apareceram nas tabelas do lado oposto (a Série apontando para a Observação, e a Carga com duas colunas apontando para a Observação).

Investiguei e vi que o brModelo lê a cardinalidade no sentido contrário ao que eu tinha entendido: o par `(mín, máx)` ao lado de uma entidade diz quantas ocorrências *dela* se associam a uma ocorrência da outra entidade. Invertendo os pares no conceitual, a conversão saiu certa.

Outras limitações que percebi na ferramenta: ela não representa chave estrangeira composta (`(fonte, cod_fonte)` apareceu como uma coluna só, `idSérie`), e todos os tipos saem como `INT`. Por isso o modelo lógico definitivo é o que montei à mão em Mermaid, e os tipos reais vêm do SQL.

**O que aprendi:** ferramenta de modelagem ajuda, mas não substitui conferir o resultado contra o que eu pretendia. Foi comparando o lógico gerado com o conceitual que percebi o erro.

### Documentação

A modelagem completa (diagramas, decisões e convenção de cardinalidade) está em `docs/modelagem.md`.

### Minhas impressões

A parte mais dificil da modelagem foi tentar entender o que seria melhor para adiçao de dados futuros, porque esse é um projeto onde eu queria colocar dados do yfinace para deixar análises mais robustas e tive que entender as vantanges de desvantagens de juntar Dolar,Selic e IPCA tudo em umas mesma tabela  ou uma tabela separada pra cada, é o tipo de levantamento que uma IA não pode fazer e é o tipode de decisão de alto nível de asbtração. Além disso, foi legal testar a ferramenta Brmodelo novamente, eu já tinha usado ela nas minhas aulas de Modelagem de banco de dados na UFABC, universidade onde estudo atualmente, tive alguns problemas com a ferramenta na hora de cinverter o modelo conceitual pro lógico, mas foi rápido e simples de resolver. Acredito que vai ser bem mais tranquilo de escrevr o SQL agora com os modelos bem definidos.

### Pendências

- Escrever `sql/01-schema.sql` com o modelo (nome final das tabelas, valores de `status` da carga, colunas `NOT NULL`).
- Explorar os JSONs brutos com pandas antes de escrever a transformação: checar duplicados na fronteira entre janelas, ordem das datas, nulos e quantas casas decimais cada série tem (confirme se já fez).
- Decidir como manter `valor` durante a transformação: texto ou `Decimal`, em vez de `float`, para preservar a exatidão até chegar ao `NUMERIC`.


### 2.2 Schema SQL e testes de restrições

Escrevi `sql/01-schema.sql` e testei no container. Ao recriar o banco (`docker compose down -v` e `up`), o schema é criado sozinho na inicialização.

| Teste | Resultado |
|---|---|
| Fonte inválida (`XYZ`) | Recusado: `serie_fonte_check` |
| Observação de série inexistente | Recusado: chave estrangeira composta `(fonte, cod_fonte)` |
| Observação com carga inexistente | Recusado: chave estrangeira da carga |
| `valor` nulo | Recusado: `not-null` |
| Carga nula | Recusado: `not-null` |
| Status inválido na carga | Recusado: `carga_status_check` |
| Carga finalizada antes de iniciada | Recusado: `carga_check` |
| Observação duplicada | Recusado: chave primária `observacao_pkey` |
| Observação válida | Aceita |

**O que observei:** os ids da tabela de cargas têm lacunas, porque inserções que falham consomem a sequência (vi os ids 2 e 3 nas mensagens de erro). Os horários aparecem em UTC porque o container usa esse fuso; o `TIMESTAMPTZ` guarda o instante exato.

### 2.3 Exploração dos dados brutos

| Série | Registros | Duplicados | Primeira data | Última data | Casas decimais |
|---|---|---|---|---|---|
| 1 (dólar) | 2748 | 0 | 2016-01-04 | 2026-12-15 | 4 |
| 432 (Selic) | 4002 | 0 | 2016-01-01 | 2026-12-15 | 2 |
| 433 (IPCA) | 131 | 0 | 2016-01-01 | 2026-11-01 | 2 |

- Os totais são a soma exata dos arquivos das duas janelas: não há duplicados na fronteira, como esperado de janelas sem sobreposição.
- Dólar: além dos fins de semana (intervalo de 3 dias), há intervalos de 2, 4 e 5 dias, que correspondem a feriados. Isso afeta a junção com a Selic na camada gold.
- Selic: série contínua, todos os intervalos são de 1 dia.
- IPCA: datas sempre no dia 1; o último mês disponível é novembro de 2026. Há 13 meses com variação negativa (deflação), que são valores válidos.
- Casas decimais: 4 no dólar, 2 na Selic e no IPCA. Isso confirma a escolha de `NUMERIC` sem precisão fixa, que preserva cada valor como veio.
### 2.3 Transformação (`src/transform.py`)

**O que fiz:** escrevi a transformação que lê os JSONs brutos de uma série, junta as janelas e devolve um DataFrame no formato da tabela `silver.observacao` (colunas `fonte`, `cod_fonte`, `metrica`, `data`, `valor`).

**Decisões:**

| Decisão | O que escolhi | Por quê |
|---|---|---|
| `valor` | Validado como número, mas mantido como texto | O banco usa `NUMERIC` pela exatidão; passar por `float` reintroduziria ponto flutuante |
| `data` | Objetos `date` do Python | Entram direto na coluna `DATE` na carga |
| Valor vazio, não numérico ou infinito | A transformação falha com erro | Prefiro parar a esconder um dado ruim; na Fase 3 posso refinar |
| Mesma data com valores diferentes | Erro | Não há como saber qual valor está certo |
| Mesma data com o mesmo valor | Mantém uma só | Proteção contra duplicados na fronteira das janelas |
| Valores negativos | Aceitos | O IPCA tem deflação legítima (13 meses negativos) |

**Resultado:** as três séries transformaram sem erro, com 2748 (dólar), 4002 (Selic) e 131 (IPCA) linhas, iguais à soma dos arquivos brutos. Como o valor é mantido como texto, o IPCA preserva o zero final (`0.90`, em vez de `0.9`).

**Pendências:** carregar essas linhas no Postgres (2.4), incluindo o registro de cargas e o upsert.

### 2.4 Carga no Postgres (`src/load.py`)

**O que fiz:** escrevi a carga que pega o DataFrame transformado e grava em `silver.observacao`, registrando cada execução na tabela `silver.carga`. A conexão vem de variáveis de ambiente (arquivo `.env`), sem senha no código.

**Decisões:**

| Decisão | O que escolhi | Por quê |
|---|---|---|
| Quando a `ultima_carga_id` muda | Só quando o **valor** da linha muda | Combina com o significado da coluna ("última carga que inseriu ou atualizou") e evita reescrever milhares de linhas idênticas a cada execução. Comparação numérica: `0.10` e `0.1` contam como o mesmo valor |
| Registro da carga | A carga é criada e confirmada (commit) **antes** dos dados | Se os dados forem desfeitos por um erro, o registro com status `falha` precisa sobreviver. Sem isso, uma execução que falhou não deixaria rastro |
| Granularidade | Uma carga por execução, com as três séries em **tudo ou nada** | Estado sempre consistente: ou todas as séries entram, ou nenhuma. O resultado é uma linha em `carga` por execução |
| `valor` | Enviado como texto, com conversão para `NUMERIC` no SQL | Não passa por `float`, então a exatidão se mantém até o banco |
| `primeira_carga_id` | Nunca é alterada em reprocessamentos | Permite saber de que carga cada linha veio originalmente |

Dependências novas fixadas no `requirements.txt`: `psycopg` e `psycopg-binary` (versão: 3.3.10 ) e `python-dotenv` (versão: 1.2.4).

**Resultado das execuções:**

| Execução | Carga | Inseridas | Atualizadas | Status |
|---|---|---|---|---|
| 1ª | 1 | 6881 (2748 + 4002 + 131) | 0 | sucesso |
| 2ª (mesmos dados) | 2 | 0 | 0 | sucesso |

- Contagens no banco após a primeira carga: dólar 2748 linhas (2016-01-04 a 2026-12-15), Selic 4002 (2016-01-01 a 2026-12-15) e IPCA 131 (2016-01-01 a 2026-11-01). Batem com os arquivos brutos.
- O IPCA manteve os zeros finais (`0.90`), confirmando que o valor chega ao `NUMERIC` sem passar por `float`.
- A segunda execução não inseriu nem alterou nada, o que mostra que o pipeline pode rodar todo dia sem duplicar dados (idempotência). Confirmei que as contagens continuaram iguais (confirme).
- Os horários da tabela de cargas aparecem em UTC (`02:31` UTC corresponde a 23h31 no horário de Brasília).

**O que aprendi:** separar o registro da carga da transação dos dados parece um detalhe, mas é o que garante que uma falha deixe rastro. E contar "inseridas" e "atualizadas" a partir das colunas de primeira e última carga foi uma forma de usar a própria modelagem como fonte de monitoramento.


### Episódio: conflito na porta 5432

**O problema:** ao rodar o `load.py` pela primeira vez, a conexão falhou com "autenticação do tipo senha falhou para o usuário etl".

**Como investiguei:**
1. Primeira hipótese: troquei a senha no `.env` sem recriar o volume. O Postgres só lê `POSTGRES_PASSWORD` na criação do volume, então refiz tudo com `docker compose down -v` e `up -d`.
2. O `up` falhou com um erro diferente: `bind: An attempt was made to access a socket in a way forbidden by its access permissions` na porta 5432.
3. Verifiquei se a porta estava numa faixa reservada do Windows (`netsh interface ipv4 show excludedportrange protocol=tcp`): não estava.
4. Descobri quem usava a porta (`Get-NetTCPConnection -LocalPort 5432`) e identifiquei o processo (`Get-Process -Id 7220`): era um **PostgreSQL instalado no Windows**.

**A causa:** esse Postgres local ocupava a 5432, e o `load.py` estava conectando nele, não no container. Por isso o erro de senha: o usuário `etl` não existe lá. O erro de autenticação apontava para o lugar errado, porque quem respondia não era o banco do projeto.

**A solução:** publicar o container do projeto em outra porta (`POSTGRES_PORT=5433` no `.env`). O Compose e o `load.py` leem a mesma variável, então não precisei mudar código. Também restringi a publicação da porta a `127.0.0.1`, para o banco aceitar só conexões da própria máquina. O `.env.example` continua com 5432, que é o padrão.

**O que aprendi:** um erro de autenticação nem sempre significa senha errada: pode significar que estou falando com outro servidor. Descobrir quem escuta uma porta antes de mexer na senha teria poupado uma volta.

### Pendências

- Fase 3: regras de qualidade de dados (completude da Selic, saltos no dólar, meses do IPCA).
- Fase 4: orquestração com Airflow e retry (distinguir erros passageiros de definitivos).
- Gold: alinhar o dólar (só dias úteis) com a Selic (todos os dias).
### Dúvidas abertas (atualizadas)

- Como juntar séries com frequências diferentes (dólar só em dias úteis, Selic todos os dias, IPCA mensal)? Fica para a camada gold.
- Como tratar o IPCA, que é variação mensal e não um índice acumulado (compor, não somar)?
- As versões do meu ambiente e as do container do Airflow vão coincidir na Fase 4?
- Falha parcial na extração: manter as janelas já salvas ou tudo-ou-nada? (ainda em aberto)
- Série mensal: vale uma regra especial para não dividir o IPCA em janelas de 10 anos? (ainda em aberto)
-O dólar tem buracos em feriados e fins de semana, e a Selic é diária. Como alinhar as duas séries na gold (repetir o último valor do dólar nos dias sem cotação, ou comparar só nos dias úteis)?

## Fase 3: qualidade de dados

### 3.1 Exploração e definição dos limiares

Para não definir os limiares no chute, consultei em SQL os máximos e mínimos de cada série no histórico carregado na silver (2016 a 2026).

| Série | Mínimo | Máximo | Faixa aceita | Frescor máximo |
|---|---|---|---|---|
| Dólar | 3.0510 | 6.2086 | 2.0 a 10.0 | 7 dias |
| Selic meta | 2.00 | 15.00 | 0.5 a 30.0 | 7 dias |
| IPCA | -0.68 | 1.62 | -2.0 a 4.0 | 80 dias |

A faixa aceita tem folga em relação ao histórico. Os valores negativos do IPCA são deflação e são válidos.

Também defini os outros parâmetros:
- **Salto diário do dólar:** 5%. O percentil 99,9 é 4,52% e o máximo observado foi 9,19%.
- **Intervalo máximo do dólar:** 5 dias, o maior já observado.
- **Data futura:** 1 dia de folga, porque a API usa UTC.
- **Frescor do IPCA:** 80 dias, porque o atraso normal vai de cerca de 40 a 70 dias.

### 3.2 Implementação (`src/quality.py`)

As regras rodam antes da carga. Um ERRO aborta a execução inteira; um AVISO só é registrado no log. A lista completa está em `docs/qualidade.md`.

### Pendências
- Como o salto é avaliado no histórico inteiro, avisos antigos vão se repetir.
- Regras pós-carga (10 e 11) adiadas.

## Fase 4: orquestração com Airflow

- Airflow 3.4.1 no Docker, em modo `standalone`, com as bibliotecas do projeto em um ambiente virtual separado.
- DAG `etl_bcb`: extrair (uma tarefa por série) → transformar → validar → carregar, todo dia às 20h.
- Separei as etapas para ver no grafo onde uma execução falha. Em troca, passei a gravar um CSV intermediário.
- Retry: 3 novas tentativas com 5 minutos de intervalo, só para erros passageiros.

**Episódio do timeout:** na primeira execução completa, a extração do dólar falhou porque a API não respondeu em 30 segundos. A nova tentativa passou sem intervenção, e as outras séries não precisaram ser refeitas.

