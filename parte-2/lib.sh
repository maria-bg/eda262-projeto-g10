#!/usr/bin/env bash
PARTE2="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RAIZ="$(cd "$PARTE2/.." && pwd)"
TFDIR="${TFDIR:-$PARTE2/terraform}"
export AWS_PAGER=""
export AWS_DEFAULT_REGION="${AWS_DEFAULT_REGION:-${AWS_REGION:-us-east-1}}"

carregar_outputs() {
  TF_OUTPUTS_JSON="$(mktemp "${TMPDIR:-/tmp}/eda262-g10-outputs.XXXXXX")"
  export TF_OUTPUTS_JSON
  terraform -chdir="$TFDIR" output -json >"$TF_OUTPUTS_JSON" 2>/dev/null || return 1
  [[ "$(cat "$TF_OUTPUTS_JSON")" != "{}" ]]
}

tfout() {
  if [[ -n "${TF_OUTPUTS_JSON:-}" && -s "$TF_OUTPUTS_JSON" ]]; then
    python3 -c '
import json, sys
valor = json.load(open(sys.argv[1])).get(sys.argv[2], {}).get("value", "")
print(valor if isinstance(valor, str) else json.dumps(valor, ensure_ascii=False))' "$TF_OUTPUTS_JSON" "$1"
  else
    terraform -chdir="$TFDIR" output -raw "$1" 2>/dev/null
  fi
}

log() { printf '%s  %s\n' "$(date +%H:%M:%S)" "$*" >&2; }

json_campo() {
  python3 -c '
import json, sys
dado = json.load(sys.stdin)
for parte in sys.argv[1].split("."):
    dado = dado[int(parte)] if isinstance(dado, list) else dado.get(parte, "")
print(json.dumps(dado, ensure_ascii=False) if isinstance(dado, (dict, list)) else dado)' "$1"
}

rodar_job() {
  local job="$1" argumentos="${2:-}" run estado saida tentativa
  for tentativa in $(seq 1 20); do
    if [[ -n "$argumentos" ]]; then
      saida="$(aws glue start-job-run --job-name "$job" --arguments "$argumentos" --query JobRunId --output text 2>&1)" && break
    else
      saida="$(aws glue start-job-run --job-name "$job" --query JobRunId --output text 2>&1)" && break
    fi
    if [[ "$saida" == *ConcurrentRunsExceeded* && "$tentativa" -lt 20 ]]; then
      log "job $job ainda ocupado pela execução anterior; nova tentativa em 15 s ($tentativa/20)"
      sleep 15
    else
      echo "$saida" >&2
      return 1
    fi
  done
  run="$saida"
  [[ -n "${RUN_IDS_ARQUIVO:-}" ]] && echo "$job $run" >>"$RUN_IDS_ARQUIVO"
  log "job $job disparado: $run ${argumentos}"
  while :; do
    estado="$(aws glue get-job-run --job-name "$job" --run-id "$run" --query JobRun.JobRunState --output text)"
    case "$estado" in
      SUCCEEDED) log "job $job $run: SUCCEEDED"; echo "$run"; return 0 ;;
      FAILED | STOPPED | TIMEOUT | ERROR)
        log "job $job $run: $estado"
        aws glue get-job-run --job-name "$job" --run-id "$run" --query JobRun.ErrorMessage --output text >&2
        return 1 ;;
    esac
    sleep 15
  done
}

relatorio_s3() {
  aws s3 cp "s3://$(tfout bucket_artefatos)/relatorios/$1" - 2>/dev/null
}

credenciais_papel() {
  aws sts assume-role --role-arn "$(tfout "papel_$1")" --role-session-name "eda262-g10-$1" \
    --duration-seconds 900 --query 'Credentials.[AccessKeyId,SecretAccessKey,SessionToken]' --output text
}

com_papel() {
  local perfil="$1" ak sk st
  shift
  read -r ak sk st <<<"$(credenciais_papel "$perfil")" || return 1
  [[ -n "$st" ]] || { echo "não consegui assumir o papel $perfil" >&2; return 1; }
  (
    unset AWS_PROFILE
    export AWS_ACCESS_KEY_ID="$ak" AWS_SECRET_ACCESS_KEY="$sk" AWS_SESSION_TOKEN="$st"
    "$@"
  )
}

athena() {
  local wg="$1" sql="$2" qid estado
  qid="$(aws athena start-query-execution --work-group "$wg" --query-string "$sql" \
    --query QueryExecutionId --output text 2>/dev/null)" || { echo "RECUSADO 0 -"; return 0; }
  while :; do
    estado="$(aws athena get-query-execution --query-execution-id "$qid" --query QueryExecution.Status.State --output text 2>/dev/null)"
    case "$estado" in SUCCEEDED | FAILED | CANCELLED) break ;; esac
    sleep 1
  done
  if [[ -n "${ATHENA_JSON_DIR:-}" && -n "${ATHENA_ROTULO:-}" ]]; then
    aws athena get-query-execution --query-execution-id "$qid" --output json >"$ATHENA_JSON_DIR/athena-$ATHENA_ROTULO.json"
  fi
  local bytes
  bytes="$(aws athena get-query-execution --query-execution-id "$qid" \
    --query QueryExecution.Statistics.DataScannedInBytes --output text 2>/dev/null)"
  [[ "$estado" == SUCCEEDED ]] || estado=RECUSADO
  echo "$estado ${bytes:-0} $qid"
}

athena_linhas() {
  aws athena get-query-results --query-execution-id "$1" --output json | python3 -c '
import json, sys
linhas = json.load(sys.stdin)["ResultSet"]["Rows"][1:]
for r in linhas:
    print("\t".join(c.get("VarCharValue", "") for c in r["Data"]))'
}

athena_motivo() {
  aws athena get-query-execution --query-execution-id "$1" \
    --query QueryExecution.Status.StateChangeReason --output text 2>/dev/null
}

consulta_como() {
  local perfil="$1" sql="$2" resultado estado bytes qid
  resultado="$(com_papel "$perfil" athena "$(tfout "workgroup_$perfil")" "$sql")" || resultado="RECUSADO 0 -"
  read -r estado bytes qid <<<"$resultado"
  if [[ "$estado" == SUCCEEDED ]]; then
    echo "OK $bytes $qid"
    com_papel "$perfil" athena_linhas "$qid"
  else
    echo "RECUSADO $bytes $qid"
    [[ "$qid" != "-" ]] && com_papel "$perfil" athena_motivo "$qid"
  fi
}

sql_pergunta() {
  tfout consultas_athena | json_campo "$1"
}
