"""Exporta os marts do dbt para o JSON estático lido pelo dashboard do site.

Uso: python scripts/exportar_site.py caminho/para/dados.json
"""

import json
import os
import sys
from pathlib import Path

from google.cloud import bigquery

from radar_bcb.config import Settings

SQL_TAXAS = """
select
    f.inicio_periodo, f.segmento, f.modalidade, f.taxa_juros_aa,
    f.mediana_modalidade_aa, f.selic_meta_aa, i.nome_instituicao
from `{marts}.fct_taxas_juros` as f
left join `{marts}.dim_instituicao` as i using (cnpj8)
"""

SQL_INDICADORES = """
select mes, ipca_12m_pct, juro_real_ex_post_aa
from `{marts}.fct_indicadores_mensais`
where ipca_12m_pct is not null
order by mes desc
limit 1
"""


def montar(taxas, indicadores, periodo_fim: str) -> dict:
    """Séries alinhadas por data (uma posição por período) e ranking do último período."""
    datas = sorted(taxas["inicio_periodo"].unique())
    selic = taxas.groupby("inicio_periodo")["selic_meta_aa"].first()
    modalidades = []
    for (segmento, nome), grupo in taxas.groupby(["segmento", "modalidade"]):
        atual = grupo[grupo["inicio_periodo"] == datas[-1]].sort_values("taxa_juros_aa")
        if atual.empty:  # modalidade sem publicação no período mais recente
            continue
        por_data = grupo.groupby("inicio_periodo")
        mediana = por_data["mediana_modalidade_aa"].first().astype(float).to_dict()
        qtd = por_data.size().to_dict()
        modalidades.append(
            {
                "segmento": segmento,
                "nome": nome,
                "mediana": [round(mediana[d], 2) if d in mediana else None for d in datas],
                "qtd": [int(qtd.get(d, 0)) for d in datas],
                "ranking": [
                    [n, round(float(t), 2)]
                    for n, t in zip(atual["nome_instituicao"], atual["taxa_juros_aa"], strict=True)
                ],
            }
        )
    ultimo = indicadores.iloc[0]
    return {
        "periodo_fim": periodo_fim,
        "datas": [str(d) for d in datas],
        "selic": [round(float(selic[d]), 2) for d in datas],
        "ipca": {
            "mes": str(ultimo["mes"])[:7],
            "acumulado_12m": round(float(ultimo["ipca_12m_pct"]), 2),
            "juro_real": round(float(ultimo["juro_real_ex_post_aa"]), 2),
        },
        "modalidades": modalidades,
    }


def main() -> None:
    settings = Settings.from_env()
    marts = f"{settings.gcp_project}.{os.getenv('DBT_DATASET', 'radar_dev')}_marts"
    client = bigquery.Client(project=settings.gcp_project, location=settings.bq_location)

    def consultar(sql: str):
        return client.query(sql.format(marts=marts)).result().to_dataframe()

    fim = consultar("select max(fim_periodo) as fim from `{marts}.fct_taxas_juros`")
    dados = montar(consultar(SQL_TAXAS), consultar(SQL_INDICADORES), str(fim["fim"][0]))
    destino = Path(sys.argv[1])
    destino.write_text(
        json.dumps(dados, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )
    print(f"{destino}: {len(dados['modalidades'])} modalidades, {len(dados['datas'])} datas")


if __name__ == "__main__":
    main()
