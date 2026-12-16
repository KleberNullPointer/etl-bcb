"""Transformação: JSON bruto (bronze) -> DataFrame no formato de silver.observacao."""
import json
from pathlib import Path

import pandas as pd

FONTE = "BCB"
METRICA = "valor"
FORMATO_DATA_API = "%d/%m/%Y"
COLUNAS_SAIDA = ["fonte", "cod_fonte", "metrica", "data", "valor"]

# Resolvido a partir deste arquivo, para não depender de onde o terminal está.
PASTA_RAW_PADRAO = Path(__file__).resolve().parent.parent / "data" / "raw"


class ErroTransformacao(Exception):
    """Dado bruto ausente ou fora do formato esperado."""


def ler_raw(codigo: int, pasta_raw: Path = PASTA_RAW_PADRAO) -> pd.DataFrame:
    """Lê todos os JSONs de uma série e junta as janelas num único DataFrame."""
    pasta = pasta_raw / str(codigo)
    arquivos = sorted(pasta.glob("*.json"))
    if not arquivos:
        raise ErroTransformacao(f"Nenhum JSON bruto encontrado em {pasta}")

    partes = []
    for arquivo in arquivos:
        dados = json.loads(arquivo.read_text(encoding="utf-8"))
        if not isinstance(dados, list):
            raise ErroTransformacao(f"{arquivo.name}: esperava uma lista de registros")
        if dados:  # janela sem registros é válida, mas não há nada a juntar
            partes.append(pd.DataFrame(dados, columns=["data", "valor"]))
    if not partes:
        raise ErroTransformacao(f"Os JSONs de {pasta} não têm nenhum registro")
    return pd.concat(partes, ignore_index=True)


def transformar(df: pd.DataFrame, codigo: int) -> pd.DataFrame:
    """Converte, valida e deduplica. Devolve as colunas de silver.observacao.

    - `data` vira data de verdade (a API usa dd/mm/aaaa).
    - `valor` é VALIDADO como número, mas mantido como texto, para chegar ao
      NUMERIC do Postgres sem passar por ponto flutuante.
    - Datas repetidas com o mesmo valor são reduzidas a uma; com valores
      diferentes, é erro (não há como saber qual está certo).
    - Valor vazio, não numérico ou infinito é erro.
    """
    if df.empty:
        raise ErroTransformacao(f"Série {codigo}: nenhum registro para transformar")

    try:
        datas = pd.to_datetime(df["data"], format=FORMATO_DATA_API)
    except ValueError as e:
        raise ErroTransformacao(f"Série {codigo}: data fora do formato dd/mm/aaaa ({e})") from e

    texto = df["valor"].astype("string").str.strip()
    numerico = pd.to_numeric(texto, errors="coerce")
    invalido = numerico.isna() | numerico.isin([float("inf"), float("-inf")])
    if invalido.any():
        exemplos = df.loc[invalido, ["data", "valor"]].head(5).to_dict("records")
        raise ErroTransformacao(
            f"Série {codigo}: {int(invalido.sum())} valor(es) vazio(s) ou inválido(s). "
            f"Exemplos: {exemplos}"
        )

    tabela = pd.DataFrame({"data": datas, "valor": texto, "numero": numerico})

    distintos = tabela.groupby("data")["numero"].nunique()
    conflitos = distintos[distintos > 1]
    if not conflitos.empty:
        datas_conflito = [d.strftime("%d/%m/%Y") for d in conflitos.index[:5]]
        raise ErroTransformacao(
            f"Série {codigo}: {len(conflitos)} data(s) com valores diferentes. "
            f"Exemplos: {datas_conflito}"
        )

    tabela = tabela.drop_duplicates(subset="data", keep="first").sort_values("data")

    return pd.DataFrame(
        {
            "fonte": FONTE,
            "cod_fonte": str(codigo),
            "metrica": METRICA,
            "data": tabela["data"].dt.date,
            "valor": tabela["valor"].astype(str),
        }
    ).reset_index(drop=True)[COLUNAS_SAIDA]


def transformar_serie(codigo: int, pasta_raw: Path = PASTA_RAW_PADRAO) -> pd.DataFrame:
    """Atalho: lê o bruto de uma série e devolve o DataFrame transformado."""
    return transformar(ler_raw(codigo, pasta_raw), codigo)


if __name__ == "__main__":
    # Teste manual: dólar (1), Selic meta (432) e IPCA (433).
    for serie in (1, 432, 433):
        resultado = transformar_serie(serie)
        print(f"\nsérie {serie}: {len(resultado)} linhas")
        print(resultado.dtypes.to_string())
        print(resultado.head(3).to_string())
        print(resultado.tail(2).to_string())