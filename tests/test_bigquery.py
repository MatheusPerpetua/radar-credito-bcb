from datetime import date

import pandas as pd

from radar_bcb.load.bigquery import SGS_SERIES, TAXAS_JUROS, build_merge_sql


def test_merge_troca_so_o_intervalo_carregado():
    df = pd.DataFrame({"inicio_periodo": [date(2026, 11, 3), date(2026, 11, 5)]})

    sql, params = build_merge_sql("proj.raw_bcb.taxas_juros", "proj.raw_bcb.tmp", TAXAS_JUROS, df)

    assert sql == (
        "MERGE `proj.raw_bcb.taxas_juros` USING `proj.raw_bcb.tmp` ON FALSE "
        "WHEN NOT MATCHED BY TARGET THEN INSERT ROW "
        "WHEN NOT MATCHED BY SOURCE AND inicio_periodo BETWEEN @data_min AND @data_max "
        "THEN DELETE"
    )
    valores = {p.name: p.value for p in params}
    assert valores == {"data_min": date(2026, 11, 3), "data_max": date(2026, 11, 5)}


def test_merge_de_serie_sgs_restringe_ao_codigo_carregado():
    df = pd.DataFrame(
        {
            "codigo_serie": pd.array([433, 433], dtype="Int64"),
            "data": [date(2026, 9, 1), date(2026, 10, 1)],
        }
    )

    sql, params = build_merge_sql("proj.raw_bcb.sgs_series", "proj.raw_bcb.tmp", SGS_SERIES, df)

    assert "codigo_serie IN UNNEST(@codigo_serie)" in sql
    codigos = next(p for p in params if p.name == "codigo_serie")
    assert codigos.values == [433]
