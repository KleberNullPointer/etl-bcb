from datetime import date, timedelta

import pytest

from extract import gerar_janelas


def test_periodo_maior_que_10_anos_vira_duas_janelas():
    janelas = gerar_janelas(date(2016, 1, 1), date(2026, 12, 29))
    assert janelas == [
        (date(2016, 1, 1), date(2025, 12, 31)),
        (date(2026, 1, 1), date(2026, 12, 29)),
    ]


def test_janelas_sem_lacunas_nem_sobreposicao():
    janelas = gerar_janelas(date(2000, 3, 15), date(2026, 12, 29))
    for (_, fim), (inicio, _) in zip(janelas, janelas[1:]):
        assert inicio == fim + timedelta(days=1)


def test_inicio_depois_do_fim_falha():
    with pytest.raises(ValueError):
        gerar_janelas(date(2026, 1, 2), date(2026, 1, 1))
