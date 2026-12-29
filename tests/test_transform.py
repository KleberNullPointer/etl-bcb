from datetime import date

import pandas as pd
import pytest

from transform import ErroTransformacao, transformar


def bruto(*linhas):
    return pd.DataFrame(linhas, columns=["data", "valor"])


def test_converte_data_e_mantem_valor_como_texto():
    saida = transformar(bruto(("01/02/2026", "0.90")), 433)
    assert saida.loc[0, "data"] == date(2026, 2, 1)
    assert saida.loc[0, "valor"] == "0.90"
    assert saida.loc[0, "cod_fonte"] == "433"


def test_duplicata_com_mesmo_valor_vira_uma_linha():
    saida = transformar(bruto(("05/01/2026", "5.0"), ("05/01/2026", "5.0")), 1)
    assert len(saida) == 1


def test_mesma_data_com_valores_diferentes_falha():
    with pytest.raises(ErroTransformacao):
        transformar(bruto(("05/01/2026", "5.0"), ("05/01/2026", "5.1")), 1)


@pytest.mark.parametrize("valor", ["", "abc", "inf"])
def test_valor_invalido_falha(valor):
    with pytest.raises(ErroTransformacao):
        transformar(bruto(("05/01/2026", valor)), 1)
