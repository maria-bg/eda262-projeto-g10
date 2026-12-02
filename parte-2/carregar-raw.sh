#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/lib.sh"
carregar_outputs || { echo "sem outputs do Terraform: rode o apply antes" >&2; exit 2; }

RAW="$(tfout bucket_raw)"
ARTEFATOS="$(tfout bucket_artefatos)"
REFERENCIA="$(tfout data_referencia)"
DADOS="$PARTE2/dados"

log "gerando o raw determinístico (seed 42, referência $REFERENCIA)"
rm -rf "$DADOS"
python3 "$PARTE2/scripts/gerar_dados.py" --saida "$DADOS" --seed 42 --data-referencia "$REFERENCIA"

log "enviando para s3://$RAW/itens_pedido/ (dt = dia de chegada)"
aws s3 rm "s3://$RAW/itens_pedido/" --recursive --only-show-errors
aws s3 sync "$DADOS/raw/itens_pedido/" "s3://$RAW/itens_pedido/" --only-show-errors
aws s3 cp "$DADOS/manifesto.json" "s3://$ARTEFATOS/manifesto/manifesto.json" --only-show-errors

aws s3 ls "s3://$RAW/itens_pedido/" --recursive --summarize | tail -2
python3 - "$DADOS/manifesto.json" <<'PY'
import json, sys
m = json.load(open(sys.argv[1]))
r, p = m["raw"], m["problemas_plantados"]
print(f"esperado: Total Objects: {r['arquivos']} | Total Size: {r['bytes']} | linhas: {r['linhas']}")
print(f"lote atrasado dentro da janela: pedidos de {p['dia_lote_atrasado_na_janela']} chegando em {p['chegada_dos_lotes_atrasados']}")
print(f"lote atrasado fora da janela:   pedidos de {p['dia_lote_fora_da_janela']} chegando em {p['chegada_dos_lotes_atrasados']} (só o backfill recupera)")
print(f"arquivo reenviado:              {p['dia_arquivo_reenviado']} chegando de novo em {p['chegada_do_reenvio']}")
PY
