#!/usr/bin/env bash
# Trava de gastos: orçamento -> Pub/Sub -> Workflow que desliga o faturamento do projeto.
# Desligar o faturamento para tudo no projeto, e o Google pode apagar recursos dele.
# Uso: GCP_PROJECT=seu-projeto ORCAMENTO=billingAccounts/X/budgets/Y bash infra/trava.sh
set -euo pipefail

: "${GCP_PROJECT:?Defina GCP_PROJECT}" "${ORCAMENTO:?Defina ORCAMENTO}"
REGIAO=southamerica-east1
NOME=trava-faturamento
CONTA="${NOME}@${GCP_PROJECT}.iam.gserviceaccount.com"
export CLOUDSDK_CORE_PROJECT="$GCP_PROJECT" CLOUDSDK_CORE_DISABLE_PROMPTS=1

gcloud services enable workflows.googleapis.com workflowexecutions.googleapis.com \
  eventarc.googleapis.com pubsub.googleapis.com cloudbilling.googleapis.com

# Conta separada da do pipeline: só ela pode desligar o faturamento, e só deste projeto.
gcloud iam service-accounts describe "$CONTA" >/dev/null 2>&1 || {
  gcloud iam service-accounts create "$NOME" --display-name="Trava de faturamento"
  sleep 15
}
for papel in roles/billing.projectManager roles/workflows.invoker roles/eventarc.eventReceiver; do
  gcloud projects add-iam-policy-binding "$GCP_PROJECT" --member="serviceAccount:$CONTA" \
    --role="$papel" --condition=None >/dev/null
done

gcloud pubsub topics describe "$NOME" >/dev/null 2>&1 || gcloud pubsub topics create "$NOME"
gcloud pubsub topics add-iam-policy-binding "$NOME" --role=roles/pubsub.publisher \
  --member=serviceAccount:billing-budget-alert@system.gserviceaccount.com >/dev/null

# Na primeira vez, os serviços recém-ativados levam alguns minutos para aceitar pedidos.
for tentativa in 1 2 3 4 5 6 7 8; do
  gcloud workflows deploy "$NOME" --location="$REGIAO" --source=infra/trava.yaml \
    --service-account="$CONTA" --set-env-vars="PROJETO=$GCP_PROJECT" && break
  [ "$tentativa" = 8 ] && exit 1
  sleep 30
done
for _ in 1 2 3 4 5 6 7 8; do
  gcloud eventarc triggers describe "$NOME" --location="$REGIAO" >/dev/null 2>&1 && break
  gcloud eventarc triggers create "$NOME" --location="$REGIAO" --destination-workflow="$NOME" \
    --destination-workflow-location="$REGIAO" --service-account="$CONTA" \
    --event-filters="type=google.cloud.pubsub.topic.v1.messagePublished" \
    --transport-topic="projects/$GCP_PROJECT/topics/$NOME" || sleep 30
done
gcloud eventarc triggers describe "$NOME" --location="$REGIAO" --format="value(name)"

gcloud billing budgets update "$ORCAMENTO" \
  --notifications-rule-pubsub-topic="projects/$GCP_PROJECT/topics/$NOME"
echo "Trava instalada."
