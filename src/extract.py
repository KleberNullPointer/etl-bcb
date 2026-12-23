"""Extração das séries do SGS/BCB para JSON bruto."""
import json
import logging
from datetime import date, timedelta
from pathlib import Path

import requests
from dateutil.relativedelta import relativedelta

log = logging.getLogger(__name__)

BASE_URL = "https://api.bcb.gov.br/dados/serie/bcdata.sgs.{codigo}/dados"
FORMATO_DATA_API = "%d/%m/%Y"
TIMEOUT_SEGUNDOS = 30
ANOS_JANELA_MAX = 10

# Resolvido a partir deste arquivo, para não depender de onde o terminal está.
PASTA_RAW_PADRAO = Path(__file__).resolve().parent.parent / "data" / "raw"


class ErroSGS(Exception):
    """Erro devolvido pela API do SGS, falha de rede ou resposta inesperada."""

    def __init__(self, mensagem: str, status: int | None = None):
        super().__init__(mensagem)
        self.status = status  # None quando nem houve resposta (rede)

    @property
    def definitivo(self) -> bool:
        """4xx não passa tentando de novo (exceto timeout e excesso de requisições)."""
        return (
            self.status is not None
            and 400 <= self.status < 500
            and self.status not in (408, 429)
        )


def _mensagem_da_api(corpo, texto_bruto: str) -> str:
    """Extrai a explicação do BCB. A API usa dois formatos de erro diferentes."""
    if isinstance(corpo, dict):
        if isinstance(corpo.get("error"), str):
            return corpo["error"]
        erro = corpo.get("erro")
        if isinstance(erro, dict) and "detail" in erro:
            return str(erro["detail"])
    return texto_bruto[:300]


def gerar_janelas(
    inicio: date, fim: date, anos_max: int = ANOS_JANELA_MAX
) -> list[tuple[date, date]]:
    """Divide [inicio, fim] em janelas sem sobreposição e sem lacunas.

    Cada janela tem no máximo `anos_max` anos (inicio + N anos - 1 dia).
    """
    if anos_max < 1:
        raise ValueError("anos_max deve ser pelo menos 1")
    if inicio > fim:
        raise ValueError(f"inicio ({inicio}) é depois de fim ({fim})")

    janelas = []
    atual = inicio
    while atual <= fim:
        fim_janela = min(atual + relativedelta(years=anos_max) - timedelta(days=1), fim)
        janelas.append((atual, fim_janela))
        atual = fim_janela + timedelta(days=1)
    return janelas


def extrair_janela(codigo: int, inicio: date, fim: date) -> list[dict]:
    """Chama a API para uma janela e devolve a lista de registros.

    Levanta ErroSGS em falha de rede, status não-2xx ou corpo que não é lista.
    Não faz retry: isso fica a cargo de quem chama (o Airflow, na Fase 4).
    """
    url = BASE_URL.format(codigo=codigo)
    params = {
        "formato": "json",
        "dataInicial": inicio.strftime(FORMATO_DATA_API),
        "dataFinal": fim.strftime(FORMATO_DATA_API),
    }
    contexto = f"série {codigo}, {inicio} a {fim}"

    try:
        resp = requests.get(url, params=params, timeout=TIMEOUT_SEGUNDOS)
    except requests.RequestException as e:
        raise ErroSGS(f"Falha de rede ({contexto}): {e}") from e

    try:
        corpo = resp.json()
    except ValueError:
        corpo = None

    if not resp.ok:
        raise ErroSGS(
            f"HTTP {resp.status_code} ({contexto}): "
            f"{_mensagem_da_api(corpo, resp.text)}",
            status=resp.status_code,
        )
    if not isinstance(corpo, list):
        raise ErroSGS(
            f"Resposta inesperada com status {resp.status_code} ({contexto}): "
            f"{_mensagem_da_api(corpo, resp.text)}"
        )
    return corpo


def extrair_serie(
    codigo: int, inicio: date, fim: date, pasta_saida: Path = PASTA_RAW_PADRAO
) -> list[Path]:
    """Percorre as janelas, salva cada JSON bruto e devolve os caminhos.

    Arquivos: <pasta_saida>/<codigo>/<inicio>.json. Rodar de novo, mesmo em
    outro dia, sobrescreve os mesmos arquivos (idempotente). Se uma janela falhar, as
    anteriores já estão salvas e a exceção sobe para quem chamou.
    """
    pasta = pasta_saida / str(codigo)
    pasta.mkdir(parents=True, exist_ok=True)

    caminhos = []
    for ini, f in gerar_janelas(inicio, fim):
        dados = extrair_janela(codigo, ini, f)
        destino = pasta / f"{ini.isoformat()}.json"
        # Escreve num arquivo temporário e renomeia: nunca fica JSON pela metade.
        temporario = destino.with_suffix(".json.tmp")
        temporario.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")
        temporario.replace(destino)
        log.info("série %s: %d registros em %s", codigo, len(dados), destino.name)
        caminhos.append(destino)
    return caminhos


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    # Teste manual: dólar (1), Selic meta (432) e IPCA (433).
    # Começar em 2016 faz o período passar de 10 anos e dividir em 2 janelas.
    for serie in (1, 432, 433):
        arquivos = extrair_serie(serie, date(2016, 1, 1), date.today())
        print(f"série {serie}: {len(arquivos)} arquivo(s)")