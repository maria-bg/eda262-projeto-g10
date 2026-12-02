#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/lib.sh"

uso() {
  cat <<'TXT'
uso: AWS_PROFILE=<perfil> ./parte-2/executar-tudo-e-coletar-evidencias.sh [opções]

Sobe tudo do zero, roda o pipeline, prova idempotência e backfill, roda o verifica.sh,
destrói e grava cada saída em evidencias/aws/.

opções:
  --manter              não destrói no fim (para demo ao vivo); destrua depois com --somente-destroy
  --manter-bootstrap    destrói a stack da Parte 2 mas mantém o bucket de state e a tabela de lock
  --somente-destroy     só destrói (stack, depois bootstrap) e roda o verifica.sh --pos-destroy
variáveis:
  AWS_PROFILE           perfil da conta (padrão: o do ambiente)
  AWS_REGION            região (padrão us-east-1)
  WORKSPACE             workspace do Terraform (padrão prod; dev acrescenta -dev aos nomes)
  BUCKET_SUFIXO         auto (padrão): sufixo só se o nome global do bucket já for de outra conta;
                        "" força os nomes exatos do guia; -abc123 força esse sufixo
  LF_GARANTIR_ADMIN     1 (padrão) adiciona o chamador aos administradores do Lake Formation
TXT
  exit 2
}

MANTER=0
MANTER_BOOTSTRAP=0
SOMENTE_DESTROY=0
for arg in "$@"; do
  case "$arg" in
    --manter) MANTER=1 ;;
    --manter-bootstrap) MANTER_BOOTSTRAP=1 ;;
    --somente-destroy) SOMENTE_DESTROY=1 ;;
    *) uso ;;
  esac
done

WORKSPACE="${WORKSPACE:-prod}"
BUCKET_SUFIXO="${BUCKET_SUFIXO-auto}"
EVID="$RAIZ/evidencias/aws"
BOOTDIR="$RAIZ/bootstrap"
mkdir -p "$EVID"
export EVIDENCIAS_DIR="$EVID"
export RUN_IDS_ARQUIVO="$EVID/glue-job-runs.txt"
ETAPA="início"

trap 'echo; echo "!! falhou na etapa: $ETAPA. Saídas em $EVID. Para limpar a conta: $0 --somente-destroy" >&2' ERR

etapa() {
  ETAPA="$1"
  printf '\n######## %s  %s\n' "$(date +%H:%M:%S)" "$1"
}

registrar() {
  local nome="$1"
  shift
  "$@" 2>&1 | tee "$EVID/$nome.txt"
}

CONTA="$(aws sts get-caller-identity --query Account --output text)"
BOOT_WS="conta-$CONTA"

sufixo_ambiente() { [[ "$WORKSPACE" == prod ]] && echo "" || echo "-$WORKSPACE"; }

estado_bucket() {
  local saida
  if saida="$(aws s3api head-bucket --bucket "$1" 2>&1)"; then
    echo nosso
  elif echo "$saida" | grep -qE '403|Forbidden'; then
    echo outro
  else
    echo livre
  fi
}

escolher_sufixo() {
  if [[ "$BUCKET_SUFIXO" != auto ]]; then
    echo "$BUCKET_SUFIXO"
    return
  fi
  local amb n
  amb="$(sufixo_ambiente)"
  for n in "eda262-g10-terraform-state" "eda262-g10-lake-raw$amb" "eda262-g10-lake-trusted$amb" \
    "eda262-g10-lake-refined$amb" "eda262-g10-artefatos$amb" "eda262-g10-athena-results$amb"; do
    if [[ "$(estado_bucket "$n")" == outro ]]; then
      echo "-${CONTA:6}"
      return
    fi
  done
  echo ""
}

bootstrap_init() {
  terraform -chdir="$BOOTDIR" init -input=false >/dev/null
  terraform -chdir="$BOOTDIR" workspace select -or-create "$BOOT_WS" >/dev/null
}

stack_init() {
  terraform -chdir="$TFDIR" init -input=false -reconfigure -backend-config=backend.hcl >/dev/null
  terraform -chdir="$TFDIR" workspace select -or-create "$WORKSPACE"
}

destruir() {
  etapa "destroy da stack da Parte 2 (workspace $WORKSPACE)"
  if [[ -f "$TFDIR/backend.hcl" ]]; then
    stack_init
    registrar 09-terraform-destroy terraform -chdir="$TFDIR" destroy -auto-approve -input=false -no-color
  fi
  registrar 09-verifica-pos-destroy "$RAIZ/verificacao/verifica.sh" --pos-destroy

  if [[ "$MANTER_BOOTSTRAP" == 0 ]]; then
    etapa "destroy do bootstrap (state e lock)"
    bootstrap_init
    registrar 10-bootstrap-destroy terraform -chdir="$BOOTDIR" destroy -auto-approve -input=false -no-color \
      -var "sufixo_bucket=$(cat "$EVID/sufixo-bucket.txt" 2>/dev/null || true)"
    registrar 10-verifica-pos-destroy-com-bootstrap "$RAIZ/verificacao/verifica.sh" --pos-destroy --incluir-bootstrap
  fi

  etapa "limpeza dos log streams do CloudWatch criados pelas execuções dos jobs"
  : >"$EVID/11-limpeza-logs-glue.txt"
  if [[ -s "$RUN_IDS_ARQUIVO" ]]; then
    while read -r _ run; do
      for grupo in /aws-glue/jobs/output /aws-glue/jobs/error /aws-glue/jobs/logs-v2; do
        for stream in $(aws logs describe-log-streams --log-group-name "$grupo" --log-stream-name-prefix "$run" \
          --query 'logStreams[].logStreamName' --output text 2>/dev/null); do
          [[ "$stream" == None ]] && continue
          aws logs delete-log-stream --log-group-name "$grupo" --log-stream-name "$stream" 2>/dev/null \
            && echo "removido $grupo/$stream" >>"$EVID/11-limpeza-logs-glue.txt"
        done
      done
    done <"$RUN_IDS_ARQUIVO"
  fi
  wc -l <"$EVID/11-limpeza-logs-glue.txt" | xargs echo "log streams removidos:"
}

if [[ "$SOMENTE_DESTROY" == 1 ]]; then
  destruir
  python3 "$PARTE2/scripts/atualizar_numeros_aws.py" || true
  exit 0
fi

etapa "00 pré-voo: identidade e ferramentas"
rm -f "$RUN_IDS_ARQUIVO"
{
  echo "data_execucao_utc=$(date -u +%FT%TZ)"
  echo "conta=$CONTA"
  echo "arn=$(aws sts get-caller-identity --query Arn --output text)"
  echo "regiao=$AWS_DEFAULT_REGION"
  echo "workspace=$WORKSPACE"
  aws --version 2>&1
  terraform version | head -1
  python3 --version
} | tee "$EVID/00-preflight.txt"

etapa "01 sufixo de bucket"
SUF="$(escolher_sufixo)"
echo "$SUF" >"$EVID/sufixo-bucket.txt"
echo "sufixo_bucket='${SUF}'  (vazio = nomes exatos do guia: eda262-g10-lake-<camada>)" | tee "$EVID/01-sufixo.txt"

if [[ "${LF_GARANTIR_ADMIN:-1}" == 1 ]]; then
  etapa "02 administrador do Lake Formation"
  registrar 02-lakeformation-admin "$PARTE2/scripts/garantir-admin-lakeformation.sh"
fi

etapa "03 bootstrap: bucket de state + tabela de lock (workspace local $BOOT_WS)"
bootstrap_init
registrar 03-bootstrap-apply terraform -chdir="$BOOTDIR" apply -auto-approve -input=false -no-color -var "sufixo_bucket=$SUF"
cat >"$TFDIR/backend.hcl" <<EOF
bucket         = "$(terraform -chdir="$BOOTDIR" output -raw state_bucket)"
key            = "parte-2/terraform.tfstate"
region         = "$AWS_DEFAULT_REGION"
dynamodb_table = "$(terraform -chdir="$BOOTDIR" output -raw lock_table)"
encrypt        = true
EOF
cp "$TFDIR/backend.hcl" "$EVID/03-backend.hcl"

etapa "04 terraform apply da Parte 2 (workspace $WORKSPACE)"
printf 'sufixo_bucket = "%s"\n' "$SUF" >"$TFDIR/conta.auto.tfvars"
stack_init | tee "$EVID/04-terraform-workspace.txt"
registrar 04-terraform-plan terraform -chdir="$TFDIR" plan -input=false -no-color -out=tfplan
registrar 04-terraform-apply terraform -chdir="$TFDIR" apply -input=false -no-color tfplan
rm -f "$TFDIR/tfplan"
terraform -chdir="$TFDIR" output -json >"$EVID/04-terraform-outputs.json"
terraform -chdir="$TFDIR" state list >"$EVID/04-terraform-state-list.txt"
echo "recursos no state: $(wc -l <"$EVID/04-terraform-state-list.txt" | xargs)"
carregar_outputs

etapa "05 carga da raw"
registrar 05-carga-raw "$PARTE2/carregar-raw.sh"
DIA="$(json_campo dias_backfill.0 <"$PARTE2/dados/manifesto.json")"

etapa "06 pipeline: carga diária 2x, refined, backfill de dt=$DIA 2x, refined final"
registrar 06a-trusted-diaria-execucao-1 "$PARTE2/rodar-jobs.sh" diaria 06a-relatorio-trusted-diaria-1
registrar 06b-trusted-diaria-execucao-2 "$PARTE2/rodar-jobs.sh" diaria 06b-relatorio-trusted-diaria-2
registrar 06c-refined-antes-do-backfill "$PARTE2/rodar-jobs.sh" refined "" 06c-relatorio-refined-antes-do-backfill
registrar 06d-backfill-execucao-1 "$PARTE2/backfill.sh" "$DIA" 06d-backfill-1
registrar 06e-backfill-execucao-2 "$PARTE2/backfill.sh" "$DIA" 06e-backfill-2
registrar 06f-refined-final "$PARTE2/rodar-jobs.sh" refined "" 06f-relatorio-refined-final

etapa "07 consultas de demonstração por perfil"
{
  for consulta in "negocio pergunta_refined" "analista pergunta_trusted" "engenharia pergunta_raw"; do
    set -- $consulta
    echo "--- $1: $2"
    "$PARTE2/como.sh" "$1" "$2" || true
  done
  echo "--- negocio tentando ler a trusted (deve ser RECUSADO)"
  "$PARTE2/como.sh" negocio "SELECT count(*) FROM $(tfout database_trusted).$(tfout tabela_trusted)" || true
  echo "--- analista tentando ler cliente_id (deve ser RECUSADO)"
  "$PARTE2/como.sh" analista "SELECT cliente_id FROM $(tfout database_trusted).$(tfout tabela_trusted) LIMIT 1" || true
} 2>&1 | tee "$EVID/07-consultas-por-perfil.txt"

etapa "08 verifica.sh"
VERIFICA=0
"$RAIZ/verificacao/verifica.sh" >"$EVID/08-verifica.txt" 2>&1 || VERIFICA=$?
cat "$EVID/08-verifica.txt"

if [[ "$MANTER" == 1 ]]; then
  echo "stack mantida (--manter). Para destruir: $0 --somente-destroy"
else
  destruir
fi

etapa "12 resumo e números no DECISOES.md"
python3 "$PARTE2/scripts/atualizar_numeros_aws.py" || true
echo
echo "verifica.sh terminou com código $VERIFICA. Evidências em $EVID"
exit "$VERIFICA"
