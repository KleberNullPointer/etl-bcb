-- Schema da camada silver do projeto etl-bcb.
-- Modelo e decisões: docs/modelagem.md
-- O script pode ser executado mais de uma vez sem erro nem duplicação.

-- 1. Schema ------------------------------------------------------------------

CREATE SCHEMA IF NOT EXISTS silver;

-- 2. Séries (catálogo) -------------------------------------------------------
-- Uma linha por série de dados de uma fonte (dólar, Selic, IPCA, ações...).

CREATE TABLE IF NOT EXISTS silver.serie (
    fonte         TEXT NOT NULL CHECK (fonte IN ('BCB', 'YFINANCE')),
    cod_fonte     TEXT NOT NULL,  -- texto: código numérico do BCB ou ticker do yfinance
    nome          TEXT NOT NULL,
    unidade       TEXT NOT NULL,
    periodicidade TEXT NOT NULL,
    PRIMARY KEY (fonte, cod_fonte)
);

-- 3. Cargas ------------------------------------------------------------------
-- Uma linha por execução do pipeline que grava dados.

CREATE TABLE IF NOT EXISTS silver.carga (
    id            INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    iniciada_em   TIMESTAMPTZ NOT NULL DEFAULT now(),
    finalizada_em TIMESTAMPTZ,  -- vazio enquanto a carga roda ou se ela não terminar
    status        TEXT NOT NULL DEFAULT 'em_andamento'
                  CHECK (status IN ('em_andamento', 'sucesso', 'falha')),
    CHECK (finalizada_em IS NULL OR finalizada_em >= iniciada_em)
);

-- 4. Observações -------------------------------------------------------------
-- O valor de uma métrica de uma série em uma data.
-- primeira_carga_id: carga que inseriu a linha (não muda em reprocessamentos).
-- ultima_carga_id:   última carga que inseriu ou atualizou a linha.

CREATE TABLE IF NOT EXISTS silver.observacao (
    fonte             TEXT    NOT NULL,
    cod_fonte         TEXT    NOT NULL,
    metrica           TEXT    NOT NULL,  -- 'valor' nas séries do BCB
    data              DATE    NOT NULL,
    valor             NUMERIC NOT NULL,
    primeira_carga_id INTEGER NOT NULL REFERENCES silver.carga (id),
    ultima_carga_id   INTEGER NOT NULL REFERENCES silver.carga (id),
    PRIMARY KEY (fonte, cod_fonte, metrica, data),
    FOREIGN KEY (fonte, cod_fonte) REFERENCES silver.serie (fonte, cod_fonte)
);

-- 5. Séries iniciais do BCB --------------------------------------------------

INSERT INTO silver.serie (fonte, cod_fonte, nome, unidade, periodicidade) VALUES
    ('BCB', '1',   'Dólar americano (venda)', 'R$',       'diária (dias úteis)'),
    ('BCB', '432', 'Meta Selic',              '% ao ano', 'diária'),
    ('BCB', '433', 'IPCA (variação mensal)',  '% ao mês', 'mensal')
ON CONFLICT (fonte, cod_fonte) DO NOTHING;