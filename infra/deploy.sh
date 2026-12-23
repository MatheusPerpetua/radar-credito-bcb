#!/usr/bin/env bash
# Publica o pipeline como Cloud Run Job com agendamento diário. Pode rodar de novo sem duplicar nada.
# Uso: GCP_PROJECT=seu-projeto bash infra/deploy.sh   (na raiz do repositório, com o ambiente Python ativo)
set -euo pipefail

: "${GCP_PROJECT:?Defina GCP_PROJECT}"
REGIAO=southamerica-east1
REGIAO_BUCKET=us-east1 # a faixa gratuita do Cloud Storage não vale em São Paulo
JOB=radar-credito
BUCKET="${GCP_PROJECT}-dashboard"
CONTA="${JOB}@${GCP_PROJECT}.iam.gserviceaccount.com"
IMAGEM="${REGIAO}-docker.pkg.dev/${GCP_PROJECT}/${JOB}/pipeline"
export CLOUDSDK_CORE_PROJECT="$GCP_PROJECT" CLOUDSDK_CORE_DISABLE_PROMPTS=1

gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com \
  cloudscheduler.googleapis.com storage.googleapis.com iam.googleapis.com

# Conta de serviço do job: BigQuery deste projeto e escrita no bucket do dashboard, nada mais.
gcloud iam service-accounts describe "$CONTA" >/dev/null 2>&1 || {
  gcloud iam service-accounts create "$JOB" --display-name="Pipeline Radar de Credito"
  sleep 15 # a conta nova demora alguns segundos para poder receber permissões
}
for papel in roles/bigquery.jobUser roles/bigquery.dataEditor roles/bigquery.readSessionUser; do
  gcloud projects add-iam-policy-binding "$GCP_PROJECT" --member="serviceAccount:$CONTA" \
    --role="$papel" --condition=None --quiet >/dev/null
done

# Bucket público só de leitura: guarda apenas o JSON do dashboard, feito de dados abertos.
gcloud storage buckets describe "gs://$BUCKET" >/dev/null 2>&1 ||
  gcloud storage buckets create "gs://$BUCKET" --location="$REGIAO_BUCKET" --uniform-bucket-level-access
gcloud storage buckets update "gs://$BUCKET" --cors-file=infra/cors.yaml
gcloud storage buckets add-iam-policy-binding "gs://$BUCKET" --member=allUsers \
  --role=roles/storage.objectViewer >/dev/null
gcloud storage buckets add-iam-policy-binding "gs://$BUCKET" --member="serviceAccount:$CONTA" \
  --role=roles/storage.objectUser >/dev/null

# Imagem: mantém só a versão mais recente, porque duas passam dos 0,5 GiB gratuitos.
gcloud artifacts repositories describe "$JOB" --location="$REGIAO" >/dev/null 2>&1 ||
  gcloud artifacts repositories create "$JOB" --location="$REGIAO" --repository-format=docker
gcloud artifacts repositories set-cleanup-policies "$JOB" --location="$REGIAO" \
  --policy=infra/limpeza-imagens.json --no-dry-run >/dev/null
gcloud builds submit --tag "$IMAGEM" .

gcloud run jobs deploy "$JOB" --image="$IMAGEM" --region="$REGIAO" --service-account="$CONTA" \
  --cpu=1 --memory=2Gi --task-timeout=30m --max-retries=1 \
  --set-env-vars="GCP_PROJECT=$GCP_PROJECT,DBT_DATASET=radar,DASHBOARD_BUCKET=$BUCKET"

# Apaga já as versões anteriores; a regra de limpeza do repositório só roda uma vez por dia.
gcloud artifacts docker images list "$IMAGEM" --include-tags --filter="-tags:latest" \
  --format="value(version)" | tr -d '\r' | while read -r versao; do
  gcloud artifacts docker images delete "$IMAGEM@$versao" --quiet </dev/null
done
TOKEN="$(gcloud auth print-access-token)" python infra/limpar_imagens.py \
  "$GCP_PROJECT" "$REGIAO" "$JOB" pipeline

# Agendamento: 7h de Brasília, todo dia.
gcloud run jobs add-iam-policy-binding "$JOB" --region="$REGIAO" \
  --member="serviceAccount:$CONTA" --role=roles/run.invoker >/dev/null
if gcloud scheduler jobs describe "$JOB" --location="$REGIAO" >/dev/null 2>&1; then acao=update; else acao=create; fi
gcloud scheduler jobs "$acao" http "$JOB" --location="$REGIAO" \
  --schedule="0 7 * * *" --time-zone="America/Sao_Paulo" --http-method=POST \
  --uri="https://run.googleapis.com/v2/projects/${GCP_PROJECT}/locations/${REGIAO}/jobs/${JOB}:run" \
  --oauth-service-account-email="$CONTA"

echo "Pronto. Para executar agora: gcloud run jobs execute $JOB --region=$REGIAO --wait"
