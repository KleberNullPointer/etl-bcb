"""ETL das séries do BCB: extrair -> transformar -> validar -> carregar."""
import subprocess
from datetime import timedelta

import pendulum
from airflow.exceptions import AirflowFailException
from airflow.sdk import dag, task

PYTHON_ETL = "/home/airflow/etl-venv/bin/python"
PIPELINE = "/opt/etl/src/pipeline.py"


def rodar(*args: str) -> None:
    r = subprocess.run([PYTHON_ETL, PIPELINE, *args], capture_output=True, text=True)
    print(r.stdout)
    print(r.stderr)
    if r.returncode == 2:
        raise AirflowFailException("erro definitivo: sem nova tentativa (ver log)")
    if r.returncode != 0:
        raise RuntimeError("erro passageiro ou inesperado (ver log)")


@dag(
    schedule="0 20 * * *",  # todo dia às 20h de São Paulo
    start_date=pendulum.datetime(2026, 12, 1, tz="America/Sao_Paulo"),
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 3, "retry_delay": timedelta(minutes=5)},
)
def etl_bcb():
    @task
    def extrair(codigo: int):
        rodar("extrair", str(codigo))

    @task
    def transformar():
        rodar("transformar")

    @task
    def validar():
        rodar("validar")

    @task
    def carregar():
        rodar("carregar")

    extrair.expand(codigo=[1, 432, 433]) >> transformar() >> validar() >> carregar()


etl_bcb()
