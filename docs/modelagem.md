# Modelagem da camada silver

Este documento descreve como os dados do projeto são organizados na camada
**silver** do Postgres: as entidades, os relacionamentos, as decisões de
modelagem e o motivo de cada uma.

## Contexto

O pipeline segue a arquitetura em camadas (bronze, silver e gold):

- **Bronze:** JSON bruto, exatamente como veio da API do Banco Central (`data/raw/`).
- **Silver:** dados limpos, tipados e sem duplicidade, no Postgres. É o que este documento modela.
- **Gold:** agregações prontas para análise (fase posterior).

O modelo foi pensado para receber, além das séries do Banco Central (SGS),
outras fontes no futuro, como cotações de ações via yfinance.

## Entidades

| Entidade | O que representa | Identificador |
|---|---|---|
| **Série** | Uma série de dados de uma fonte (dólar, Selic, IPCA...) | `fonte` + `cod_fonte` |
| **Observação** | O valor de uma métrica de uma série em uma data | série + `métrica` + `data` |
| **Carga** | Uma execução do pipeline que gravou dados | `id` |

Séries iniciais (fonte BCB):

| cod_fonte | Nome | Unidade | Periodicidade |
|---|---|---|---|
| 1 | Dólar americano (venda) | R$ | diária (dias úteis) |
| 432 | Meta Selic | % ao ano | diária |
| 433 | IPCA | % ao mês (variação) | mensal |

## Modelo conceitual

![Modelo conceitual](modelo-conceitual.png)

**Convenção de cardinalidade (brModelo).** O par `(mín, máx)` escrito ao lado
de uma entidade indica quantas ocorrências *dela* se associam a uma
ocorrência da outra entidade. Exemplo: o `(0, n)` ao lado de Observação, na
relação "possui", significa que uma série possui de 0 a n observações.

| Relação | Leitura |
|---|---|
| Série **possui** Observação | Uma série possui de 0 a n observações; cada observação pertence a exatamente 1 série |
| Carga **cria** Observação | Uma carga cria de 0 a n observações; cada observação foi criada por exatamente 1 carga |
| Carga **atualiza** Observação | Uma carga atualiza de 0 a n observações; cada observação foi atualizada, por último, por exatamente 1 carga |

## Modelo lógico

![Modelo lógico gerado pelo brModelo](modelo-logico.png)

O brModelo não representa chave estrangeira composta nem a participação da
chave estrangeira na chave primária. O modelo lógico definitivo é o abaixo:

```mermaid
erDiagram
    SERIE ||--o{ OBSERVACAO : possui
    CARGA ||--o{ OBSERVACAO : cria
    CARGA ||--o{ OBSERVACAO : atualiza
    SERIE {
        text fonte PK
        text cod_fonte PK
        text nome
        text unidade
        text periodicidade
    }
    CARGA {
        int id PK
        timestamptz iniciada_em
        timestamptz finalizada_em
        text status
    }
    OBSERVACAO {
        text fonte PK
        text cod_fonte PK
        text metrica PK
        date data PK
        numeric valor
        int primeira_carga_id FK
        int ultima_carga_id FK
    }
```

`(fonte, cod_fonte)` em OBSERVACAO é, ao mesmo tempo, parte da chave primária e
chave estrangeira composta para SERIE.

## Decisões de modelagem

| Decisão | Escolha | Motivo |
|---|---|---|
| Formato dos dados | Formato longo: uma tabela de séries e uma de observações | Uma fonte nova (yfinance) vira linhas novas na tabela de séries, sem criar tabelas nem duplicar o código de carga |
| Identificação da série | Chave composta `(fonte, cod_fonte)`, com `cod_fonte` em texto | Os códigos do BCB são números e os do yfinance são tickers de texto; a tabela de observações fica legível sem consultar o catálogo. Custo: `fonte` e `cod_fonte` se repetem em cada observação |
| Métrica na chave | `métrica` faz parte da chave da observação | Fontes como o yfinance têm vários valores por data (abertura, fechamento...). As séries do BCB usam a métrica `valor` |
| Tipo do valor | `NUMERIC` sem precisão definida | Armazenamento exato, sem erro de arredondamento de ponto flutuante e sem truncar casas decimais |
| Rastreabilidade | Tabela `carga` separada; a observação guarda a primeira e a última carga | Permite saber quando e por qual execução cada linha entrou e foi atualizada pela última vez. A primeira carga não muda em reprocessamentos |
| Fonte | Valores restritos (`BCB`, `YFINANCE`) | Evita variações de escrita que gerariam fontes diferentes por engano |
| Periodicidade | Atributo descritivo da série | Documenta como a série funciona. A validação de consistência fica para a camada de qualidade |
| Data do IPCA | Mantida como mês de referência (dia 1) | É como a fonte entrega; a periodicidade da série indica o significado da data |

## Sobre a conversão automática

A primeira conversão do brModelo para o modelo lógico saiu com as chaves
estrangeiras nas tabelas erradas. A ferramenta lê o par de cardinalidade no
sentido oposto ao da convenção usada em muitos materiais didáticos, e foi
preciso inverter os pares no conceitual para obter a conversão correta. O
resultado foi conferido contra o modelo lógico projetado à mão.

## Pontos em aberto

- Nome final das tabelas (`serie` ou `catalogo`).
- Valores permitidos para `status` da carga.
- Quais colunas são `NOT NULL`.
- Tipo dos valores durante a transformação (texto ou `Decimal`, em vez de `float`), para preservar a exatidão até a carga.

## Próximos passos

Escrever `sql/01-schema.sql` com este modelo e implementar a transformação e
a carga (Fase 2).