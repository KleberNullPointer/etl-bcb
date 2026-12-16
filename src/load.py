"""Carga: DataFrame transformado -> tabelas da camada silver no Postgres."""
import logging
import os
from pathlib import Path

import pandas as pd
import psycopg
from dotenv import load_dotenv

try:  # permite rodar como script (python src\load.py) ou importar como módulo
    from transform import PASTA_RAW_PADRAO, transformar_serie
except ImportError:  # pragma: no cover
    from src.transform import PASTA_RAW_PADRAO, transformar_serie

log = logging.getLogger(__name__)

SQL_UPSERT = """
    INSERT INTO silver.observacao
        (fonte, cod_fonte, metrica, data, valor, primeira_carga_id, ultima_carga_id)
    VALUES (%s, %s, %s, %s, %s::numeric, %s, %s)
    ON CONFLICT (fonte, cod_fonte, metrica, data) DO UPDATE
    SET valor = EXCLUDED.valor,
        ultima_carga_id = EXCLUDED.ultima_carga_id
    WHERE silver.observacao.valor IS DISTINCT FROM EXCLUDED.valor
"""


class ErroCarga(Exception):
    """Configuração ausente ou falha ao carregar no banco."""


def conectar() -> psycopg.Connection:
    """Abre a conexão a partir de variáveis de ambiente (ou do arquivo .env).

    Obrigatórias: POSTGRES_USER, POSTGRES_PASSWORD, POSTGRES_DB.
    Opcionais: POSTGRES_HOST (padrão localhost) e POSTGRES_PORT (padrão 5432).
    Dentro de um container do Compose, o host é o nome do serviço: `postgres`.
    """
    load_dotenv()  # sem efeito se não houver .env; não sobrescreve variáveis já definidas
    faltando = [v for v in ("POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB") if not os.environ.get(v)]
    if faltando:
        raise ErroCarga(f"Variáveis de ambiente ausentes: {', '.join(faltando)}")
    return psycopg.connect(
        host=os.environ.get("POSTGRES_HOST", "localhost"),
        port=int(os.environ.get("POSTGRES_PORT", "5432")),
        user=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
        dbname=os.environ["POSTGRES_DB"],
    )


def iniciar_carga(conn: psycopg.Connection) -> int:
    """Registra uma carga 'em_andamento' e confirma na hora (commit próprio).

    O commit separado garante que o registro da carga sobreviva mesmo que os
    dados sejam desfeitos depois por causa de um erro.
    """
    with conn.cursor() as cur:
        cur.execute("INSERT INTO silver.carga DEFAULT VALUES RETURNING id")
        carga_id = cur.fetchone()[0]
    conn.commit()
    return carga_id


def finalizar_carga(conn: psycopg.Connection, carga_id: int, status: str) -> None:
    """Marca a carga como 'sucesso' ou 'falha' e registra o horário de término."""
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE silver.carga SET status = %s, finalizada_em = now() WHERE id = %s",
            (status, carga_id),
        )
    conn.commit()


def carregar_observacoes(conn: psycopg.Connection, df: pd.DataFrame, carga_id: int) -> int:
    """Upsert das linhas do DataFrame em silver.observacao. Não faz commit.

    - Linha nova: `primeira_carga_id` e `ultima_carga_id` recebem esta carga.
    - Linha existente com o mesmo valor: não é tocada.
    - Linha existente com valor diferente: atualiza o valor e `ultima_carga_id`;
      `primeira_carga_id` nunca muda.
    Devolve quantas linhas o DataFrame tinha.
    """
    linhas = [
        (r.fonte, r.cod_fonte, r.metrica, r.data, r.valor, carga_id, carga_id)
        for r in df.itertuples(index=False)
    ]
    with conn.cursor() as cur:
        cur.executemany(SQL_UPSERT, linhas)
    return len(linhas)


def resumo_carga(conn: psycopg.Connection, carga_id: int) -> dict:
    """Conta, pela linhagem, o que esta carga inseriu e o que ela alterou."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT count(*) FILTER (WHERE primeira_carga_id = %(c)s),
                   count(*) FILTER (WHERE ultima_carga_id = %(c)s AND primeira_carga_id <> %(c)s)
            FROM silver.observacao
            """,
            {"c": carga_id},
        )
        inseridas, atualizadas = cur.fetchone()
    conn.rollback()  # só leitura: encerra a transação aberta pelo SELECT
    return {"inseridas": inseridas, "atualizadas": atualizadas}


def executar_carga(codigos: list[int], pasta_raw: Path = PASTA_RAW_PADRAO) -> dict:
    """Uma carga por execução: transforma e carrega todas as séries, tudo ou nada.

    Se qualquer série falhar, os dados desta execução são desfeitos, a carga fica
    registrada como 'falha' e a exceção sobe para quem chamou.
    """
    with conectar() as conn:
        carga_id = iniciar_carga(conn)
        log.info("carga %s iniciada", carga_id)
        try:
            with conn.transaction():
                for codigo in codigos:
                    df = transformar_serie(codigo, pasta_raw)
                    n = carregar_observacoes(conn, df, carga_id)
                    log.info("série %s: %d linhas processadas", codigo, n)
        except Exception:
            finalizar_carga(conn, carga_id, "falha")
            log.error("carga %s falhou; dados desta execução desfeitos", carga_id)
            raise
        finalizar_carga(conn, carga_id, "sucesso")
        resumo = {"carga_id": carga_id, **resumo_carga(conn, carga_id)}
        log.info("carga %s concluída: %s", carga_id, resumo)
        return resumo


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    print(executar_carga([1, 432, 433]))