"""Gera o gráfico Dólar x Selic a partir da camada gold."""
from pathlib import Path

import matplotlib.pyplot as plt

from load import conectar

SAIDA = Path(__file__).resolve().parent.parent / "docs" / "dolar_selic.png"


def main() -> None:
    with conectar() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT data, dolar, dolar_media_movel_21, selic_meta "
            "FROM gold.dolar_selic WHERE dolar IS NOT NULL ORDER BY data"
        )
        linhas = cur.fetchall()
    datas, dolar, media, selic = zip(*linhas)

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(11, 7), sharex=True)
    ax1.plot(datas, [float(v) for v in dolar], lw=1, label="Dólar")
    ax1.plot(datas, [float(v) if v is not None else float("nan") for v in media],
             lw=1, label="Média móvel (21 dias úteis)")
    ax1.set_ylabel("R$")
    ax1.legend()
    ax2.step(datas, [float(v) for v in selic], where="post")
    ax2.set_ylabel("Selic meta (% a.a.)")
    ax1.set_title("Dólar e Selic")
    fig.tight_layout()
    SAIDA.parent.mkdir(exist_ok=True)
    fig.savefig(SAIDA, dpi=150)
    print(f"gráfico salvo em {SAIDA}")


if __name__ == "__main__":
    main()
