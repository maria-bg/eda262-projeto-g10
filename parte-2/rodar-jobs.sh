#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/lib.sh"

uso() {
  cat >&2 <<'TXT'
uso: ./rodar-jobs.sh diaria                 raw -> trusted, carga diária (DIAS=todos, janela de atraso)
     ./rodar-jobs.sh backfill AAAA-MM-DD    raw -> trusted só desses dias (vírgula separa), sem janela
     ./rodar-jobs.sh refined [AAAA-MM-DD]   trusted -> refined (todos os dias, ou só os informados)
     ./rodar-jobs.sh tudo                   diaria, backfill dos dias do manifesto e refined
TXT
  exit 2
}

carregar_outputs || { echo "sem outputs do Terraform: rode o apply antes" >&2; exit 2; }
JOB_TRUSTED="$(tfout job_trusted)"
JOB_REFINED="$(tfout job_refined)"

mostrar() {
  local rel
  rel="$(relatorio_s3 "$1")"
  if [[ -n "${EVIDENCIAS_DIR:-}" && -n "${2:-}" ]]; then
    printf '%s\n' "$rel" >"$EVIDENCIAS_DIR/$2.json"
  fi
  printf '%s\n' "$rel" | python3 -c '
import json, sys
r = json.load(sys.stdin)
r.pop("linhas_por_dt", None)
print(json.dumps(r, indent=2, ensure_ascii=False))'
}

diaria() {
  rodar_job "$JOB_TRUSTED" >/dev/null
  mostrar trusted/ultimo-diaria.json "${1:-}"
}

backfill() {
  rodar_job "$JOB_TRUSTED" "{\"--DIAS\":\"$1\"}" >/dev/null
  mostrar trusted/ultimo-backfill.json "${2:-}"
}

refined() {
  if [[ -n "${1:-}" ]]; then
    rodar_job "$JOB_REFINED" "{\"--DIAS\":\"$1\"}" >/dev/null
    mostrar refined/ultimo-backfill.json "${2:-}"
  else
    rodar_job "$JOB_REFINED" >/dev/null
    mostrar refined/ultimo-completa.json "${2:-}"
  fi
}

dias_backfill_manifesto() {
  aws s3 cp "s3://$(tfout bucket_artefatos)/manifesto/manifesto.json" - | json_campo dias_backfill \
    | python3 -c 'import json,sys; print(",".join(json.load(sys.stdin)))'
}

case "${1:-}" in
  diaria) diaria "${2:-}" ;;
  backfill) [[ -n "${2:-}" ]] || uso; backfill "$2" "${3:-}" ;;
  refined) refined "${2:-}" "${3:-}" ;;
  tudo)
    diaria
    backfill "$(dias_backfill_manifesto)"
    refined ;;
  *) uso ;;
esac
