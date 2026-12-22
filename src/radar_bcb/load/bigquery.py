"""Carga idempotente no BigQuery.

Estratégia: os dados novos vão para uma tabela temporária e um único MERGE troca, na tabela
raw, o intervalo de datas recarregado. Como é uma operação só, repetir um período não duplica
linhas, uma falha no meio não deixa buraco e duas execuções simultâneas não se misturam.

shortcut: se o intervalo ainda está vazio (primeira carga), dois MERGEs simultâneos não entram em
conflito e duplicam; a carga seguinte corrige e o teste do dbt barra a publicação. Usar uma trava
se a primeira carga passar a ser concorrente.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pandas as pd
from google.cloud import bigquery

from radar_bcb.config import Settings

F = bigquery.SchemaField


@dataclass(frozen=True)
class RawTable:
    name: str
    partition_field: str
    cluster_fields: tuple[str, ...]
    schema: tuple[bigquery.SchemaField, ...]
    # Colunas que, junto com a data, identificam o subconjunto recarregado.
    scope_fields: tuple[str, ...] = ()


TAXAS_JUROS = RawTable(
    name="taxas_juros",
    partition_field="inicio_periodo",
    cluster_fields=("segmento", "modalidade"),
    schema=(
        F("inicio_periodo", "DATE", mode="REQUIRED"),
        F("fim_periodo", "DATE"),
        F("segmento", "STRING"),
        F("modalidade", "STRING"),
        F("posicao", "INT64"),
        F("instituicao_financeira", "STRING"),
        F("cnpj8", "STRING"),
        F("taxa_juros_ao_mes", "FLOAT64"),
        F("taxa_juros_ao_ano", "FLOAT64"),
        F("ingested_at", "TIMESTAMP", mode="REQUIRED"),
    ),
)

SGS_SERIES = RawTable(
    name="sgs_series",
    partition_field="data",
    cluster_fields=("codigo_serie",),
    schema=(
        F("codigo_serie", "INT64", mode="REQUIRED"),
        F("nome_serie", "STRING"),
        F("data", "DATE", mode="REQUIRED"),
        F("valor", "FLOAT64"),
        F("ingested_at", "TIMESTAMP", mode="REQUIRED"),
    ),
    scope_fields=("codigo_serie",),
)


def build_merge_sql(
    table_id: str, temp_id: str, table: RawTable, df: pd.DataFrame
) -> tuple[str, list]:
    """Monta o MERGE que substitui o intervalo de ``df`` (valores vão como parâmetros)."""
    col = table.partition_field
    where = [f"{col} BETWEEN @data_min AND @data_max"]
    params: list = [
        bigquery.ScalarQueryParameter("data_min", "DATE", df[col].min()),
        bigquery.ScalarQueryParameter("data_max", "DATE", df[col].max()),
    ]
    for field in table.scope_fields:
        valores = [int(v) for v in df[field].dropna().unique()]
        where.append(f"{field} IN UNNEST(@{field})")
        params.append(bigquery.ArrayQueryParameter(field, "INT64", valores))
    sql = (
        f"MERGE `{table_id}` USING `{temp_id}` ON FALSE "
        "WHEN NOT MATCHED BY TARGET THEN INSERT ROW "
        f"WHEN NOT MATCHED BY SOURCE AND {' AND '.join(where)} THEN DELETE"
    )
    return sql, params


class BigQueryLoader:
    def __init__(self, settings: Settings, client: bigquery.Client | None = None):
        self.settings = settings
        self.client = client or bigquery.Client(
            project=settings.gcp_project, location=settings.bq_location
        )

    def _table_id(self, table: RawTable) -> str:
        return f"{self.settings.gcp_project}.{self.settings.bq_dataset_raw}.{table.name}"

    def ensure_table(self, table: RawTable) -> None:
        dataset = bigquery.Dataset(f"{self.settings.gcp_project}.{self.settings.bq_dataset_raw}")
        dataset.location = self.settings.bq_location
        self.client.create_dataset(dataset, exists_ok=True)

        bq_table = bigquery.Table(self._table_id(table), schema=list(table.schema))
        bq_table.time_partitioning = bigquery.TimePartitioning(
            type_=bigquery.TimePartitioningType.MONTH, field=table.partition_field
        )
        bq_table.clustering_fields = list(table.cluster_fields)
        self.client.create_table(bq_table, exists_ok=True)

    def replace_range(self, table: RawTable, df: pd.DataFrame) -> int:
        """Substitui o intervalo de datas de ``df`` e retorna as linhas gravadas."""
        if df.empty:
            return 0
        self.ensure_table(table)
        table_id = self._table_id(table)
        agora = datetime.now(UTC)
        df = df.assign(ingested_at=agora)

        temp = bigquery.Table(f"{table_id}_carga_{uuid4().hex[:8]}", schema=list(table.schema))
        temp.expires = agora + timedelta(hours=1)  # some sozinha se o processo morrer no meio
        self.client.create_table(temp)
        try:
            self.client.load_table_from_dataframe(df, temp).result()
            sql, params = build_merge_sql(table_id, str(temp.reference), table, df)
            job_config = bigquery.QueryJobConfig(query_parameters=params)
            self.client.query(sql, job_config=job_config).result()
        finally:
            self.client.delete_table(temp, not_found_ok=True)
        return len(df)
