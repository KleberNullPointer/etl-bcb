FROM apache/airflow:3.4.1

# Ambiente separado para o pipeline, para as versões do projeto
# (pandas, requests, psycopg) não conflitarem com as do Airflow.
COPY requirements.txt /tmp/requirements.txt
RUN python -m venv /home/airflow/etl-venv \
    && PIP_USER=false /home/airflow/etl-venv/bin/pip install --no-cache-dir -r /tmp/requirements.txt
