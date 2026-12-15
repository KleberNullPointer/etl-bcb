# Diário do projeto etl-bcb

Registro das minhas impressões, dificuldades e decisões a cada fase.

## Fase 0: ambiente e repositório

**O que foi feito:** estrutura de pastas, Postgres no Docker Compose, primeiro commit.

**Problemas que apareceram e como resolvi:**
- O `Copy-Item` não encontrava o `.env.example`. O arquivo não estava com o nome exato (suspeito de extensão escondida, tipo `.txt`) (confirme). Depois de corrigir o nome, o comando funcionou.
- O `docker compose up` falhou com erro de conexão ao `dockerDesktopLinuxEngine`. O motor do Docker Desktop não estava rodando. Abri o Docker Desktop, esperei o motor iniciar e tentei de novo (confirme), e aí a imagem do Postgres foi baixada e o container subiu.
- O `git push` deu "Repository not found" porque o repositório ainda não existia no GitHub. Criei o repositório vazio, sem README, e refiz o push (confirme que funcionou).

**O que aprendi:**
- No Windows, o Docker só funciona com o Docker Desktop aberto e o motor rodando, e a mensagem de erro não deixa isso óbvio.
- O `.env` fica só na minha máquina e o `.env.example` é o molde que vai para o GitHub. Conferir o `git status` antes do commit evita subir senha por engano.
- Um erro de "repositório não encontrado" pode ser simplesmente o repositório não existir ainda.

## Fase 1: exploração da API SGS do Banco Central

### Testes realizados

| Teste | Status | O que veio |
|---|---|---|
| Série 1 (dólar), 01/12 a 11/12/2026 | 200 | 9 registros, só dias úteis |
| Série 432 (Selic meta), 01/10 a 11/12/2026 | 200 | 1 registro por dia, inclusive fim de semana, valor repetido (13.75) |
| Série 433 (IPCA), 01/01 a 11/12/2026 | 200 | 11 registros mensais, dia 1 de cada mês |
| Série 1 sem datas | 406 | JSON de erro: janela máxima de 10 anos em série diária, `dataInicial` obrigatória |
| Série 1, janela de 01/01/2010 a 11/12/2026 | a confirmar | Mesmo erro da janela de 10 anos |
| `/ultimos/5` | 200 | 5 registros |
| `/ultimos/25` | 400 | "A quantidade máxima de valores deve ser 20" |

### O que observei nos dados

- As datas vêm como `dd/mm/aaaa` e os valores vêm como **texto** (com aspas).
- O dólar só tem dias úteis; a Selic tem todos os dias; o IPCA é mensal.
- IPCA: a data é o mês de referência, e o valor é a variação mensal em %, não um índice (houve um valor negativo, `-0.32`, em agosto).
- Os erros da API têm dois formatos de JSON diferentes (`error` e `erro`).
- O cabeçalho `Date` da resposta vem em UTC, então o "hoje" da API pode estar um dia à frente do meu.

### Minhas impressões

Testar a API no navegador antes de escrever qualquer código mostrou coisas que eu não ia adivinhar: valor numérico vindo como texto, limite de janela de 10 anos e um erro que volta em formatos diferentes. Se eu tivesse ido direto para o código, teria descoberto isso só quando o script quebrasse. Também me chamou atenção que as três séries têm "ritmos" diferentes, e isso conecta direto com o que vi no curso sobre modelagem de dados e Data Quality: a qualidade começa na hora de entender de onde o dado vem, não só em validar depois. (Troque por como você realmente se sentiu.)

### Dúvidas abertas

- Como juntar séries com frequências diferentes (diária só em dias úteis, diária em todos os dias e mensal)?
- Qual tamanho de janela de datas usar na extração: o máximo permitido ou um valor mais conservador?
- Como tratar o IPCA, que é variação mensal e não um índice acumulado?
- As versões do meu ambiente (pandas 3.1.2) e as do container do Airflow vão coincidir na Fase 4? A imagem do Airflow traz suas próprias bibliotecas, e pode haver conflito ou comportamento diferente.

## Fase 1: ambiente Python e experimento com requests

### Resultados do experimento
- O `requests` codifica as barras das datas como `%2F` na URL, e a API aceitou normalmente (status 200).
- Janela maior que 10 anos: status 406 e o corpo vem como `dict` (um erro), não como lista.
- O `raise_for_status()` só diz "406 Client Error: Not Acceptable" e a URL. A mensagem explicativa do BCB não aparece, então preciso montar a exceção por conta própria, incluindo o texto do corpo da resposta.
- A conversão funciona: `pd.to_datetime(..., format="%d/%m/%Y")` e `pd.to_numeric` transformam as colunas em `datetime64` e `float64`.

### Versões e ambiente
- Versões em uso, conferidas com `pip show`: pandas 3.1.2 e requests 2.34.2.
- Num primeiro experimento, as colunas apareciam como `object`; depois, como `str`. Minha hipótese (não verificada) é que isso aconteceu por eu ter trocado o Python global pelo ambiente virtual, com versões diferentes do pandas.
- **Decisão:** fixar versões exatas no `requirements.txt` (`pandas==3.1.2` e `requests==2.34.2`). Motivo: reprodutibilidade. Quem clonar o repositório, ou rodar em outra máquina daqui a meses, terá o mesmo comportamento que eu vi, sem surpresas de atualização de biblioteca. Em troca, vou ter que atualizar as versões manualmente.
- Fixei só as duas bibliotecas que uso diretamente. As dependências indiretas (numpy etc.) o `pip` resolve sozinho.