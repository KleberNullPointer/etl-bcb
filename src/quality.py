"""Regras de qualidade de dados (Fase 3).

As regras rodam ANTES da carga, sobre o DataFrame transformado
(colunas: fonte, cod_fonte, metrica, data, valor). Os limiares saíram do
histórico já carregado na silver (2016-01 a 2026-12), e não de chute; a
justificativa de cada número está no diário do projeto (Fase 3).

Severidades:
    ERRO  -> bloqueia a execução inteira (a carga é registrada como `falha`)
    AVISO -> registra no log e deixa a carga seguir

Uso:
    problemas = validar(df)   # levanta ErroQualidade se houver algum ERRO
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

import pandas as pd

logger = logging.getLogger(__name__)

ERRO = "ERRO"
AVISO = "AVISO"

# --------------------------------------------------------------------------
# Configuração
# --------------------------------------------------------------------------

# Severidade de cada regra.
SEVERIDADES = {
    "serie_nao_vazia": ERRO,    # 1: a série veio com pelo menos 1 linha
    "chave_unica": ERRO,        # 2: sem (fonte, cod_fonte, metrica, data) repetido
    "sem_data_futura": ERRO,    # 3: nenhuma data depois de hoje (+ folga)
    "serie_continua": ERRO,     # 4: Selic, todos os dias corridos
    "serie_mensal": ERRO,       # 5: IPCA, dia 1 e sem meses faltando
    "dias_uteis": AVISO,        # 6: dólar, sem fim de semana e intervalo máximo
    "faixa_plausivel": AVISO,   # 7: valor dentro de [min, max]
    "salto_diario": AVISO,      # 8: variação de um dia para o outro
    "frescor": AVISO,           # 9: última data não muito antiga
}

# Folga da regra 3: o cabeçalho Date da API vem em UTC e pode estar um dia
# à frente do horário local.
TOLERANCIA_DATA_FUTURA_DIAS = 1

# Configuração por série, chaveada por (fonte, cod_fonte). Chave ausente
# significa que a regra não se aplica à série.
CONFIG_QUALIDADE = {
    # Dólar, diário, só dias úteis.
    # Histórico: 3.0510 a 6.2086; maior intervalo entre datas: 5 dias;
    # salto diário: p99,9 = 4,52%, máximo = 9,19% (26/10/2026, sequência coerente).
    ("BCB", "1"): {
        "nome": "Dólar",
        "min": Decimal("2.0"),
        "max": Decimal("10.0"),
        "salto_diario_max": Decimal("0.05"),  # 5% (fração, não percentual)
        "apenas_dias_uteis": True,
        "intervalo_max_dias": 5,
        "frescor_max_dias": 7,
    },
    # Selic meta, diária, todos os dias corridos.
    # Histórico: 2.00 a 15.00; maior intervalo: 1 dia.
    ("BCB", "432"): {
        "nome": "Selic meta",
        "min": Decimal("0.5"),
        "max": Decimal("30.0"),
        "serie_continua": True,
        "frescor_max_dias": 7,
    },
    # IPCA, variação mensal em %, dia 1 do mês de referência.
    # Histórico: -0.68 a 1.62 (13 meses negativos são deflação legítima);
    # maior intervalo: 31 dias. O valor sai por volta do dia 10 do mês
    # seguinte, então o atraso normal vai de ~40 a ~70 dias.
    ("BCB", "433"): {
        "nome": "IPCA",
        "min": Decimal("-2.0"),
        "max": Decimal("4.0"),
        "serie_mensal": True,
        "frescor_max_dias": 80,
    },
}

CHAVE = ["fonte", "cod_fonte", "metrica", "data"]
MAX_EXEMPLOS = 5


def obter_config(fonte: str, cod_fonte: str) -> dict:
    """Devolve a configuração da série ou falha com uma mensagem clara."""
    try:
        return CONFIG_QUALIDADE[(fonte, str(cod_fonte))]
    except KeyError:
        raise KeyError(
            f"Série ({fonte}, {cod_fonte}) sem configuração de qualidade em "
            "CONFIG_QUALIDADE. Adicione a série antes de carregá-la."
        ) from None


# --------------------------------------------------------------------------
# Tipos
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Problema:
    serie: str
    regra: str
    severidade: str
    detalhe: str

    def __str__(self) -> str:
        return f"[{self.severidade}] {self.serie} / {self.regra}: {self.detalhe}"


class ErroQualidade(Exception):
    """Há pelo menos um problema de severidade ERRO; a carga deve ser abortada."""

    def __init__(self, problemas: list[Problema]):
        self.problemas = problemas
        erros = [p for p in problemas if p.severidade == ERRO]
        resumo = "; ".join(f"{p.serie}/{p.regra}" for p in erros)
        super().__init__(f"{len(erros)} problema(s) de severidade ERRO: {resumo}")


# --------------------------------------------------------------------------
# Auxiliares
# --------------------------------------------------------------------------


def _problema(cfg: dict, regra: str, detalhe: str) -> Problema:
    return Problema(cfg["nome"], regra, SEVERIDADES[regra], detalhe)


def _exemplos(itens) -> str:
    itens = list(itens)
    texto = ", ".join(str(i) for i in itens[:MAX_EXEMPLOS])
    resto = len(itens) - MAX_EXEMPLOS
    return texto + (f" (e mais {resto})" if resto > 0 else "")


def _como_date(d) -> date:
    return d.date() if hasattr(d, "date") else d


def _pares_decimais(df: pd.DataFrame):
    """(data, Decimal) ordenados por data, mais as linhas não numéricas."""
    pares, invalidos = [], []
    for d, v in zip(df["data"], df["valor"]):
        try:
            pares.append((d, Decimal(str(v))))
        except InvalidOperation:
            invalidos.append((d, v))
    pares.sort(key=lambda p: p[0])
    return pares, invalidos


# --------------------------------------------------------------------------
# Regras: cada uma recebe (df_da_serie, cfg, hoje) e devolve lista de Problema
# --------------------------------------------------------------------------


def regra_serie_nao_vazia(df, cfg, hoje):
    if df.empty:
        return [_problema(cfg, "serie_nao_vazia", "a série não tem nenhuma linha")]
    return []


def regra_chave_unica(df, cfg, hoje):
    dup = df[df.duplicated(CHAVE, keep=False)]
    if dup.empty:
        return []
    datas = sorted(set(dup["data"]))
    return [_problema(cfg, "chave_unica",
                      f"{len(dup)} linhas com chave repetida; datas: {_exemplos(datas)}")]


def regra_sem_data_futura(df, cfg, hoje):
    limite = hoje + timedelta(days=TOLERANCIA_DATA_FUTURA_DIAS)
    futuras = sorted(d for d in set(df["data"]) if d > limite)
    if not futuras:
        return []
    return [_problema(cfg, "sem_data_futura",
                      f"datas depois de {limite}: {_exemplos(futuras)}")]


def regra_serie_continua(df, cfg, hoje):
    if not cfg.get("serie_continua"):
        return []
    datas = sorted(set(df["data"]))
    lacunas = [f"{a} -> {b}" for a, b in zip(datas, datas[1:]) if (b - a).days != 1]
    if not lacunas:
        return []
    return [_problema(cfg, "serie_continua",
                      f"{len(lacunas)} lacuna(s) na série diária: {_exemplos(lacunas)}")]


def regra_serie_mensal(df, cfg, hoje):
    if not cfg.get("serie_mensal"):
        return []
    datas = sorted(set(df["data"]))
    problemas = []
    fora_do_dia_1 = [d for d in datas if d.day != 1]
    if fora_do_dia_1:
        problemas.append(_problema(cfg, "serie_mensal",
                                   f"datas que não são dia 1: {_exemplos(fora_do_dia_1)}"))
    meses = [d.year * 12 + d.month for d in datas]
    saltos = [f"{a} -> {b}" for a, b, ma, mb in zip(datas, datas[1:], meses, meses[1:])
              if mb - ma != 1]
    if saltos:
        problemas.append(_problema(cfg, "serie_mensal",
                                   f"meses faltando ou repetidos: {_exemplos(saltos)}"))
    return problemas


def regra_dias_uteis(df, cfg, hoje):
    datas = sorted(set(df["data"]))
    problemas = []
    if cfg.get("apenas_dias_uteis"):
        fim_de_semana = [d for d in datas if d.weekday() >= 5]
        if fim_de_semana:
            problemas.append(_problema(cfg, "dias_uteis",
                                       f"datas em fim de semana: {_exemplos(fim_de_semana)}"))
    limite = cfg.get("intervalo_max_dias")
    if limite:
        longos = [f"{a} -> {b} ({(b - a).days} dias)"
                  for a, b in zip(datas, datas[1:]) if (b - a).days > limite]
        if longos:
            problemas.append(_problema(cfg, "dias_uteis",
                                       f"intervalos maiores que {limite} dias: {_exemplos(longos)}"))
    return problemas


def regra_faixa_plausivel(df, cfg, hoje):
    pares, invalidos = _pares_decimais(df)
    problemas = []
    if invalidos:
        problemas.append(_problema(cfg, "faixa_plausivel",
                                   f"valores não numéricos: {_exemplos(invalidos)}"))
    fora = [f"{d}: {v}" for d, v in pares if v < cfg["min"] or v > cfg["max"]]
    if fora:
        problemas.append(_problema(
            cfg, "faixa_plausivel",
            f"{len(fora)} valor(es) fora de [{cfg['min']}, {cfg['max']}]: {_exemplos(fora)}"))
    return problemas


def regra_salto_diario(df, cfg, hoje):
    limite = cfg.get("salto_diario_max")
    if limite is None:
        return []
    pares, _ = _pares_decimais(df)
    saltos = []
    for (_, anterior), (d, atual) in zip(pares, pares[1:]):
        if anterior == 0:
            continue  # valor zerado já é pego pela faixa plausível
        variacao = atual / anterior - 1
        if abs(variacao) > limite:
            saltos.append(f"{d}: {format(variacao, '+.2%')}")
    if not saltos:
        return []
    return [_problema(cfg, "salto_diario",
                      f"{len(saltos)} variação(ões) acima de {format(limite, '.0%')}: "
                      f"{_exemplos(saltos)}")]


def regra_frescor(df, cfg, hoje):
    atraso = (hoje - max(df["data"])).days
    if atraso > cfg["frescor_max_dias"]:
        return [_problema(cfg, "frescor",
                          f"última data {max(df['data'])} tem {atraso} dias de atraso "
                          f"(máximo {cfg['frescor_max_dias']})")]
    return []


REGRAS = [
    regra_chave_unica,
    regra_sem_data_futura,
    regra_serie_continua,
    regra_serie_mensal,
    regra_dias_uteis,
    regra_faixa_plausivel,
    regra_salto_diario,
    regra_frescor,
]


# --------------------------------------------------------------------------
# Execução
# --------------------------------------------------------------------------


def validar(df: pd.DataFrame, hoje: date | None = None, series=None) -> list[Problema]:
    """Roda todas as regras e devolve a lista de problemas encontrados.

    `series` é a lista de (fonte, cod_fonte) esperadas; por padrão, todas as de
    CONFIG_QUALIDADE (uma série esperada que não veio é um ERRO). Levanta
    ErroQualidade se houver algum problema de severidade ERRO, e KeyError se o
    DataFrame trouxer uma série sem configuração.
    """
    hoje = hoje or date.today()
    df = df.assign(data=df["data"].map(_como_date),
                   cod_fonte=df["cod_fonte"].astype(str))

    for fonte, cod in set(zip(df["fonte"], df["cod_fonte"])):
        obter_config(fonte, cod)  # falha se a série não está configurada

    esperadas = list(series) if series is not None else list(CONFIG_QUALIDADE)
    problemas: list[Problema] = []

    for fonte, cod in esperadas:
        cfg = obter_config(fonte, cod)
        sub = df[(df["fonte"] == fonte) & (df["cod_fonte"] == str(cod))]
        achados = regra_serie_nao_vazia(sub, cfg, hoje)
        if not achados:
            for regra in REGRAS:
                achados.extend(regra(sub, cfg, hoje))
        if not achados:
            logger.info("[%s] %d linhas, sem problemas", cfg["nome"], len(sub))
        problemas.extend(achados)

    for p in problemas:
        if p.severidade == ERRO:
            logger.error("%s", p)
        else:
            logger.warning("%s", p)

    if any(p.severidade == ERRO for p in problemas):
        raise ErroQualidade(problemas)
    return problemas