# etl-bcb

Pipeline de dados (ETL) que extrai séries econômicas da **API SGS do Banco Central do Brasil** (dólar, Selic meta e IPCA), valida a qualidade, e carrega tudo em um **PostgreSQL** com arquitetura em camadas (bronze, silver e gold).

O projeto é um estudo de engenharia de dados: a ênfase está nas decisões de projeto (modelagem, idempotência, rastreabilidade, qualidade) e em registrá-las. O raciocínio de cada fase está em [`docs/diario.md`](docs/diario.md).

## Status

| Fase | Entrega | Camada | Status |
|---|---|---|---|
| 0. Fundação | Repositório, pastas, Postgres no Docker | (ambiente) | Feita |
| 1. Extração | `src/extract.py`: busca as séries e salva o JSON bruto | Bronze | Feita |
| 2. Transformação e carga | Modelagem, `sql/01-schema.sql`, `src/transform.py`, `src/load.py` | Silver | Feita |
| 3. Qualidade | Regras de qualidade em `src/quality.py` | Silver validada | Em andamento |
| 4. Orquestração | Airflow no Docker Compose, DAG com retry | (automação) | Planejada |
| 5. Gold e consumo | Visões analíticas (variação do dólar, média móvel, Selic × dólar) | Gold | Planejada |
| 6. Engenharia de software | Testes (pytest), lint (ruff), GitHub Actions | (qualidade do projeto) | Planejada |
| 7. yfinance | Segunda fonte de dados | Todas | Planejada (opcional) |

## Arquitetura

```mermaid
flowchart LR
    A[API SGS do BCB] -->|extract.py| B[(Bronze: JSON em data/raw)]
    B -->|transform.py| C[DataFrame padronizado]
    C -->|quality.py| D{Regras de qualidade}
    D -->|sem ERRO| E[(Silver: PostgreSQL)]
    D -->|com ERRO| F[Execução abortada e carga registrada como falha]
    E -.-> G[Gold: visões analíticas]
```

- **Bronze:** o JSON exatamente como a API devolveu, em `data/raw/<série>/<início>_<fim>.json`.
- **Silver:** dados tipados e padronizados no Postgres (schema `silver`).
- **Gold (planejada):** visões prontas para análise.

## Séries coletadas

| Código SGS | Série | Frequência | Observação |
|---|---|---|---|
| 1 | Dólar | Diária, só dias úteis | Valor com 4 casas decimais |
| 432 | Selic meta | Diária, todos os dias | Valor repetido nos fins de semana |
| 433 | IPCA | Mensal | Variação mensal em %, não um índice acumulado; pode ser negativa |

Particularidades da API que moldaram o código:

- Séries diárias aceitam janelas de no máximo 10 anos, então a extração divide o período em janelas sem sobreposição e sem lacunas.
- Datas vêm como `dd/mm/aaaa` e valores vêm como texto.
- Os erros da API têm dois formatos de JSON diferentes; a extração reconhece ambos e inclui a mensagem do BCB na exceção.
- Há cache na frente da API, e uma resposta `304` com corpo vazio já apareceu uma vez durante a extração.

## Fonte dos dados

Todos os dados vêm do **SGS (Sistema Gerenciador de Séries Temporais)** do Banco Central do Brasil, um serviço público e gratuito, **sem chave de API**. As séries são publicadas como dados abertos no [Portal de Dados Abertos do BCB](https://dadosabertos.bcb.gov.br), sob a licença Open Data Commons Open Database License (ODbL).

### Como a API é consultada

Endereço padrão, em que `{codigo}` é o código numérico da série:

```text
https://api.bcb.gov.br/dados/serie/bcdata.sgs.{codigo}/dados?formato=json&dataInicial=dd/mm/aaaa&dataFinal=dd/mm/aaaa
```

Para ver só os últimos valores (máximo de 20):

```text
https://api.bcb.gov.br/dados/serie/bcdata.sgs.{codigo}/dados/ultimos/{N}?formato=json
```

Limites documentados pelo BCB: consultas por período aceitam no máximo 10 anos de diferença entre `dataInicial` e `dataFinal`, e é obrigatório usar filtros. Por isso a extração trabalha em janelas.

**Documentação da API:** o BCB não publica um manual único; a descrição do serviço fica no recurso `json_serie-sgs-<código>` (o item "JSON") de cada série no Portal de Dados Abertos. Um exemplo com os parâmetros e os limites: [recurso JSON da série 27803](https://dadosabertos.bcb.gov.br/dataset/27803-sgs/resource/226d3f10-7d05-445d-a2a6-df62b7d48fd5).

Exemplos com as séries deste projeto (abra no navegador para ver o JSON):

| Série | Últimos 5 valores |
|---|---|
| 1 (dólar) | <https://api.bcb.gov.br/dados/serie/bcdata.sgs.1/dados/ultimos/5?formato=json> |
| 432 (Selic meta) | <https://api.bcb.gov.br/dados/serie/bcdata.sgs.432/dados/ultimos/5?formato=json> |
| 433 (IPCA) | <https://api.bcb.gov.br/dados/serie/bcdata.sgs.433/dados/ultimos/5?formato=json> |

### Como encontrar outras séries

1. **Portal de Dados Abertos do BCB** ([dadosabertos.bcb.gov.br](https://dadosabertos.bcb.gov.br)): busque pelo nome do indicador. Cada série tem uma página própria, com o código SGS, a periodicidade e a unidade de medida, e com os recursos de acesso (JSON, CSV, SOAP e o gráfico no SGS). Exemplo de página: [IPCA - Serviços](https://dadosabertos.bcb.gov.br/dataset/10844-indice-de-precos-ao-consumidor-amplo-ipca---servicos), código 10844.
2. **Consulta do SGS** ([www3.bcb.gov.br/sgspub](https://www3.bcb.gov.br/sgspub)): permite pesquisar por nome ou assunto e mostra o código, a periodicidade e a unidade de cada série.
3. **Teste antes de usar:** monte a URL com `/dados/ultimos/5` e confira no navegador se a resposta é uma lista de `{"data": "dd/mm/aaaa", "valor": "..."}`.

Para incluir uma série nova neste projeto, adicione-a ao catálogo (`silver.serie`) e à configuração de qualidade em `src/quality.py`; sem essa configuração, a validação recusa a série.

## Estrutura do repositório

```text
etl-bcb/
├── data/raw/            # JSON bruto (bronze), ignorado pelo git
├── docs/
│   ├── diario.md        # diário do projeto: decisões, problemas e aprendizados
│   └── modelagem.md     # modelo conceitual e lógico, convenção de cardinalidade
├── sql/
│   └── 01-schema.sql    # schema silver (criado sozinho na inicialização do banco)
├── src/
│   ├── extract.py       # extração da API SGS em janelas de até 10 anos
│   ├── transform.py     # JSON bruto para o formato da tabela silver.observacao
│   ├── quality.py       # regras de qualidade e configuração por série
│   └── load.py          # carga idempotente no Postgres, com registro de cargas
├── .env.example         # molde das variáveis de ambiente
├── docker-compose.yml   # PostgreSQL
└── requirements.txt     # dependências com versões fixas
```

## Modelo de dados (silver)

Três tabelas no schema `silver`:

- **`serie`:** catálogo das séries (fonte, código, descrição, periodicidade).
- **`observacao`:** os valores, em **formato longo**, com chave `(fonte, cod_fonte, metrica, data)`.
- **`carga`:** uma linha por execução do pipeline, com horários e status (`sucesso` ou `falha`).

Cada observação guarda `primeira_carga_id` e `ultima_carga_id`, o que permite saber de qual execução a linha veio e quando foi alterada pela última vez. Os diagramas completos e a justificativa estão em [`docs/modelagem.md`](docs/modelagem.md).

## Decisões de projeto

| Decisão | O que escolhi | Por quê |
|---|---|---|
| Formato dos dados | Formato longo (catálogo + observações) em vez de uma tabela por série | Uma fonte nova (como o yfinance) vira linhas novas, sem tabelas novas nem código de carga repetido |
| Tipo do valor | `NUMERIC` sem precisão fixa; o valor trafega como texto até o banco | Evita ponto flutuante e preserva as casas decimais de cada série (por exemplo, `0.90`) |
| Idempotência | Upsert; `ultima_carga_id` só muda quando o valor muda | O pipeline pode rodar todo dia sem duplicar nem reescrever dados idênticos |
| Rastreabilidade | A carga é registrada e confirmada antes dos dados | Se os dados forem desfeitos por um erro, o registro com status `falha` sobrevive |
| Granularidade da carga | Uma carga por execução, com as três séries em tudo ou nada | Estado sempre consistente |
| Dependências | Versões exatas no `requirements.txt` | Reprodutibilidade |
| Retry | No Airflow, não dentro da função de extração | Simplicidade e visibilidade na interface; a granularidade da janela é irrelevante hoje |

## Qualidade de dados

As regras rodam **antes da carga**, sobre o DataFrame transformado. Um problema de severidade `ERRO` aborta a execução inteira; um `AVISO` é registrado no log e a carga segue.

| Regra | Condição | Severidade |
|---|---|---|
| Série não vazia | Toda série esperada traz pelo menos uma linha | ERRO |
| Chave única | Sem `(fonte, cod_fonte, metrica, data)` repetido | ERRO |
| Sem data futura | Nenhuma data depois de hoje (com 1 dia de folga, pois a API usa UTC) | ERRO |
| Série contínua | Selic com todos os dias corridos | ERRO |
| Série mensal | IPCA sempre no dia 1, sem meses faltando | ERRO |
| Dias úteis | Dólar sem fins de semana e com intervalo máximo de 5 dias | AVISO |
| Faixa plausível | Valor dentro de um intervalo por série | AVISO |
| Salto diário | Variação do dólar de um dia para o outro acima de 5% | AVISO |
| Frescor | Última data não muito antiga (7 dias para dólar e Selic, 80 para o IPCA) | AVISO |

Os limiares saíram de consultas ao histórico já carregado (2016 a 2026), e não de chute. Os números e a justificativa estão na Fase 3 do [diário](docs/diario.md). A configuração de cada série fica no topo de [`src/quality.py`](src/quality.py).

## Como executar

Pré-requisitos: Python 3, Docker Desktop (com o motor rodando) e Git. Os comandos abaixo são para PowerShell, no Windows.

```powershell
# 1. Clonar e entrar na pasta
git clone https://github.com/<seu-usuario>/etl-bcb.git
cd etl-bcb

# 2. Ambiente virtual e dependências
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 3. Variáveis de ambiente (edite o .env e troque a senha)
Copy-Item .env.example .env

# 4. Subir o PostgreSQL (o schema é criado na primeira inicialização)
docker compose up -d

# 5. Rodar o pipeline
python src/load.py
```

<!-- CONFIRMAR: ajuste o passo 5 para o comando real que executa extração, transformação, qualidade e carga -->

Notas:

- O `.env` fica só na sua máquina; o `.env.example` é o molde versionado.
- Se a porta 5432 já estiver ocupada (por exemplo, por um PostgreSQL instalado no Windows), defina `POSTGRES_PORT=5433` no `.env`. O Compose e o `load.py` leem a mesma variável.
- O container publica a porta apenas em `127.0.0.1`.
- Para recriar o banco do zero: `docker compose down -v` e depois `docker compose up -d`.

## Stack

Python, pandas, requests, PostgreSQL, Docker Compose e psycopg. Planejados: Airflow, pytest, ruff e GitHub Actions.

## Próximos passos

- Integrar a validação de qualidade ao fluxo de carga e testar com dados ruins de propósito.
- Orquestrar com Airflow, distinguindo erros passageiros (304, 5xx, timeout) de definitivos (400, 406) para o retry.
- Construir a camada gold, resolvendo o alinhamento entre o dólar (só dias úteis) e a Selic (todos os dias).
- Adicionar testes, lint e integração contínua.
- Opcional: incluir o yfinance como segunda fonte.

# 3. Variáveis de ambiente (edite o .env e troque a senha)
Copy-Item .env.example .env

# 4. Subir o PostgreSQL (o schema é criado na primeira inicialização)
docker compose up -d

# 5. Rodar o pipeline
python src/load.py
```

<!-- CONFIRMAR: ajuste o passo 5 para o comando real que executa extração, transformação, qualidade e carga -->

Notas:

- O `.env` fica só na sua máquina; o `.env.example` é o molde versionado.
- Se a porta 5432 já estiver ocupada (por exemplo, por um PostgreSQL instalado no Windows), defina `POSTGRES_PORT=5433` no `.env`. O Compose e o `load.py` leem a mesma variável.
- O container publica a porta apenas em `127.0.0.1`.
- Para recriar o banco do zero: `docker compose down -v` e depois `docker compose up -d`.

## Stack

Python, pandas, requests, PostgreSQL, Docker Compose e psycopg. Planejados: Airflow, pytest, ruff e GitHub Actions.

## Próximos passos

- Integrar a validação de qualidade ao fluxo de carga e testar com dados ruins de propósito.
- Orquestrar com Airflow, distinguindo erros passageiros (304, 5xx, timeout) de definitivos (400, 406) para o retry.
- Construir a camada gold, resolvendo o alinhamento entre o dólar (só dias úteis) e a Selic (todos os dias).
- Adicionar testes, lint e integração contínua.
- Opcional: incluir o yfinance como segunda fonte.
