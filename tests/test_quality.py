from datetime import date

import pandas as pd
import pytest

from quality import ErroQualidade, validar


def serie(codigo, *linhas):
    return pd.DataFrame(
        [("BCB", codigo, "valor", d, v) for d, v in linhas],
        columns=["fonte", "cod_fonte", "metrica", "data", "valor"],
    )


def test_serie_boa_nao_gera_problemas():
    df = serie("1", (date(2026, 1, 5), "5.00"), (date(2026, 1, 6), "5.01"))
    assert validar(df, hoje=date(2026, 1, 7), series=[("BCB", "1")]) == []


def test_salto_do_dolar_gera_aviso():
    df = serie("1", (date(2026, 1, 5), "5.00"), (date(2026, 1, 6), "5.50"))
    problemas = validar(df, hoje=date(2026, 1, 7), series=[("BCB", "1")])
    assert [p.regra for p in problemas] == ["salto_diario"]


@pytest.mark.parametrize(
    "codigo, datas, regra",
    [
        ("432", [date(2026, 1, 1), date(2026, 1, 3)], "serie_continua"),
        ("433", [date(2026, 1, 1), date(2026, 3, 1)], "serie_mensal"),
    ],
)
def test_lacuna_bloqueia_a_carga(codigo, datas, regra):
    df = serie(codigo, *[(d, "1.00") for d in datas])
    with pytest.raises(ErroQualidade) as erro:
        validar(df, hoje=date(2026, 3, 2), series=[("BCB", codigo)])
    assert regra in [p.regra for p in erro.value.problemas]
