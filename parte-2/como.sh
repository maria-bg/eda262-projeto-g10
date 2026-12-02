#!/usr/bin/env bash
set -uo pipefail
source "$(dirname "$0")/lib.sh"
PERFIL="${1:?uso: ./como.sh <engenharia|analista|negocio> \"<SQL>\" | pergunta_refined | pergunta_trusted | pergunta_raw}"
SQL="${2:?falta o SQL}"
carregar_outputs || { echo "sem outputs do Terraform: rode o apply antes" >&2; exit 2; }
case "$SQL" in pergunta_refined | pergunta_trusted | pergunta_raw) SQL="$(sql_pergunta "$SQL")" ;; esac
RESULTADO="$(consulta_como "$PERFIL" "$SQL")"
read -r ESTADO BYTES QID <<<"$(printf '%s\n' "$RESULTADO" | head -1)"
printf '%s\n' "$RESULTADO" | tail -n +2
echo "perfil=$PERFIL estado=$ESTADO DataScannedInBytes=$BYTES custo_usd=$(python3 -c "print(f'{max($BYTES, 10485760) / 1e12 * 5:.8f}')") query_id=$QID"
[[ "$ESTADO" == OK ]]
