#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/lib.sh"
DIA="${1:?uso: ./backfill.sh AAAA-MM-DD   (reprocessa só a partição dt=AAAA-MM-DD da trusted e da refined)}"
[[ "$DIA" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]] || { echo "data inválida: $DIA" >&2; exit 2; }
carregar_outputs || { echo "sem outputs do Terraform: rode o apply antes" >&2; exit 2; }
TRUSTED="$(tfout bucket_trusted)"
REFINED="$(tfout bucket_refined)"
SAIDA="${EVIDENCIAS_DIR:-$(mktemp -d)}"
ROTULO="${2:-backfill-$DIA}"

objetos() {
  aws s3api list-objects-v2 --bucket "$1" --prefix "$2" \
    --query 'Contents[].[Key,ETag,LastModified]' --output text | sort
}

log "foto das partições ANTES do backfill de dt=$DIA"
objetos "$TRUSTED" itens_pedido/ >"$SAIDA/$ROTULO-trusted-antes.tsv"
objetos "$REFINED" receita_categoria_dia/ >"$SAIDA/$ROTULO-refined-antes.tsv"
relatorio_s3 trusted/ultimo.json >"$SAIDA/$ROTULO-relatorio-antes.json"

"$PARTE2/rodar-jobs.sh" backfill "$DIA" "$ROTULO-trusted"
"$PARTE2/rodar-jobs.sh" refined "$DIA" "$ROTULO-refined"
relatorio_s3 trusted/ultimo-backfill.json >"$SAIDA/$ROTULO-relatorio-depois.json"

objetos "$TRUSTED" itens_pedido/ >"$SAIDA/$ROTULO-trusted-depois.tsv"
objetos "$REFINED" receita_categoria_dia/ >"$SAIDA/$ROTULO-refined-depois.tsv"

python3 - "$DIA" "$SAIDA/$ROTULO" <<'PY'
import json, sys
dia, base = sys.argv[1], sys.argv[2]
antes = json.load(open(f"{base}-relatorio-antes.json"))["linhas_por_dt"]
depois = json.load(open(f"{base}-relatorio-depois.json"))["linhas_por_dt"]
alvo = f"dt={dia}/"
ok = True
for camada in ("trusted", "refined"):
    dados = lambda l: alvo not in l and ".parquet\t" in l and "/dt=" in l
    a = [l for l in open(f"{base}-{camada}-antes.tsv") if dados(l)]
    d = [l for l in open(f"{base}-{camada}-depois.tsv") if dados(l)]
    iguais = a == d
    ok &= iguais
    print(f"{camada}: {len(a)} arquivos Parquet fora de {alvo} com Key/ETag/LastModified {'idênticos' if iguais else 'DIFERENTES'}")
outras = [k for k in antes if k != dia and antes[k] != depois.get(k)]
ok &= not outras
print(f"trusted dt={dia}: {antes.get(dia)} -> {depois.get(dia)} linhas; outras partições com contagem alterada: {len(outras)}")
resumo = {"dia": dia, "linhas_antes": antes.get(dia), "linhas_depois": depois.get(dia),
          "particoes_alteradas_fora_do_alvo": outras, "ok": ok}
open(f"{base}-resumo.json", "w").write(json.dumps(resumo, indent=2))
print("BACKFILL OK" if ok else "BACKFILL FALHOU")
sys.exit(0 if ok else 1)
PY
