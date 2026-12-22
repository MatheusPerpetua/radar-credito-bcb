from datetime import date

import pandas as pd

from scripts.exportar_site import montar

D1, D2 = date(2026, 11, 30), date(2026, 12, 1)


def test_alinha_series_por_data_e_ordena_o_ranking():
    taxas = pd.DataFrame(
        [
            (D1, "PF", "Consignado", 20.0, 20.0, 14.0, "A"),
            (D2, "PF", "Consignado", 30.0, 25.0, 13.75, "A"),
            (D2, "PF", "Consignado", 20.0, 25.0, 13.75, "B"),
            (D2, "PJ", "Vendor", 9.0, 9.0, 13.75, "C"),
            (D1, "PF", "Descontinuada", 50.0, 50.0, 14.0, "A"),
        ],
        columns=[
            "inicio_periodo",
            "segmento",
            "modalidade",
            "taxa_juros_aa",
            "mediana_modalidade_aa",
            "selic_meta_aa",
            "nome_instituicao",
        ],
    )
    indicadores = pd.DataFrame(
        [{"mes": date(2026, 11, 1), "ipca_12m_pct": 4.816, "juro_real_ex_post_aa": 8.523}]
    )

    dados = montar(taxas, indicadores, "2026-12-07")

    assert dados["datas"] == ["2026-11-30", "2026-12-01"]
    assert dados["selic"] == [14.0, 13.75]
    assert dados["ipca"] == {"mes": "2026-11", "acumulado_12m": 4.82, "juro_real": 8.52}
    consignado, vendor = dados["modalidades"]  # "Descontinuada" fica de fora
    assert consignado["mediana"] == [20.0, 25.0]
    assert consignado["ranking"] == [["B", 20.0], ["A", 30.0]]
    assert vendor["mediana"] == [None, 9.0]
    assert vendor["qtd"] == [0, 1]
