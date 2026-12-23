"""Ponto de entrada usado pelo Airflow.

    python pipeline.py extrair <codigo>
    python pipeline.py transformar
    python pipeline.py validar
    python pipeline.py carregar

Código de saída: 0 sucesso, 1 erro passageiro (vale repetir), 2 erro definitivo.
"""
import logging
import sys
from datetime import date
from pathlib import Path

import pandas as pd

from extract import ErroSGS, extrair_serie
from load import ErroCarga, conectar, executar_carga, finalizar_carga, iniciar_carga
from quality import ErroQualidade, validar
from transform import ErroTransformacao, transformar_serie

SERIES = [1, 432, 433]
INICIO = date(2016, 1, 1)
SAIDA_DEFINITIVO = 2
# Arquivo que passa os dados de uma tarefa para a outra.
STAGING = Path(__file__).resolve().parent.parent / "data" / "staging" / "observacoes.csv"


def transformar_tudo() -> None:
    df = pd.concat([transformar_serie(c) for c in SERIES], ignore_index=True)
    STAGING.parent.mkdir(parents=True, exist_ok=True)
    temporario = STAGING.with_suffix(".tmp")
    df.to_csv(temporario, index=False)
    temporario.replace(STAGING)
    logging.info("%d linhas em %s", len(df), STAGING)


def ler_staging() -> pd.DataFrame:
    # Tudo como texto: o valor chega ao NUMERIC sem passar por float.
    df = pd.read_csv(STAGING, dtype=str)
    df["data"] = pd.to_datetime(df["data"], format="%Y-%m-%d").dt.date
    return df


def registrar_falha() -> None:
    """Deixa rastro em silver.carga quando a execução para antes da carga."""
    with conectar() as conn:
        finalizar_carga(conn, iniciar_carga(conn), "falha")


def main(args: list[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        if args[0] == "extrair":
            extrair_serie(int(args[1]), INICIO, date.today())
        elif args[0] == "transformar":
            transformar_tudo()
        elif args[0] == "validar":
            validar(ler_staging(), series=[("BCB", str(c)) for c in SERIES])
        elif args[0] == "carregar":
            print(executar_carga(ler_staging()))
        else:
            logging.error("comando desconhecido: %s", args[0])
            return SAIDA_DEFINITIVO
    except ErroSGS as e:
        logging.error("%s", e)
        return SAIDA_DEFINITIVO if e.definitivo else 1
    except (ErroTransformacao, ErroQualidade, KeyError) as e:
        logging.error("%s", e)
        registrar_falha()
        return SAIDA_DEFINITIVO
    except ErroCarga as e:
        logging.error("%s", e)
        return SAIDA_DEFINITIVO
    return 0  # qualquer outra exceção sai com código 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
