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

_(escreva aqui, do seu jeito: o que te surpreendeu? O que foi mais difícil? O que achou de ver o erro 304 no meio da extração? Algo te lembrou o curso?)_

### Decisões ainda em aberto

- **Rastreabilidade:** o JSON bruto guarda só os dados, não quando foram extraídos. Onde registrar a data da extração (nome do arquivo, dentro do JSON, arquivo ao lado)?
- **Falha parcial:** hoje, se uma janela falha, as anteriores ficam salvas. Prefiro assim ou tudo-ou-nada?
- **Série mensal:** para o IPCA, dividir em janelas de 10 anos é desnecessário. Vale uma regra especial por tipo de série?

### Dúvidas abertas

- Como juntar séries com frequências diferentes (dólar só em dias úteis, Selic todos os dias, IPCA mensal)?
- Como tratar o IPCA, que é variação mensal e não um índice acumulado (compor, não somar)?
- As versões do meu ambiente (pandas 3.1.2) e as do container do Airflow vão coincidir na Fase 4?

## Próximo passo

Fase 2: transformação com pandas e carga no Postgres (camada silver).