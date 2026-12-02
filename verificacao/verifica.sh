#!/usr/bin/env bash
set -uo pipefail
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
source "$RAIZ/parte-2/lib.sh"
ESPERADO="${ESPERADO:-$RAIZ/parte-2/verificacao/esperado.json}"

uso() {
  cat <<'TXT'
uso: ./verificacao/verifica.sh                      critérios 0 a 12 (stack no ar, raw carregada, jobs rodados)
     ./verificacao/verifica.sh --reexecutar         idem, e roda o pipeline inteiro de novo para provar idempotência ao vivo
     ./verificacao/verifica.sh --pos-destroy        critério 13: nenhum recurso eda262-g10- sobrou depois do destroy
     ./verificacao/verifica.sh --pos-destroy --incluir-bootstrap   idem, contando o bucket de state e a tabela de lock
Variáveis: AWS_PROFILE, AWS_REGION (padrão us-east-1), EVIDENCIAS_DIR (grava os JSON do Athena), TFDIR.
TXT
  exit 2
}

MODO=normal
REEXECUTAR=0
INCLUIR_BOOTSTRAP=0
for arg in "$@"; do
  case "$arg" in
    --pos-destroy) MODO=pos ;;
    --reexecutar) REEXECUTAR=1 ;;
    --incluir-bootstrap) INCLUIR_BOOTSTRAP=1 ;;
    *) uso ;;
  esac
done

export ATHENA_JSON_DIR="${EVIDENCIAS_DIR:-}"
npassa=0
nfalha=0
PASSA() { printf 'PASSA  [%s]  %s\n' "$1" "$2"; npassa=$((npassa + 1)); }
FALHA() { printf 'FALHA  [%s]  %s\n' "$1" "$2"; nfalha=$((nfalha + 1)); }
info() { printf '       %s\n' "$*"; }
titulo() { printf '\n== %s\n' "$*"; }
esperado() { json_campo "$1" <"$ESPERADO"; }
vazio() { [[ -z "$1" || "$1" == "None" ]]; }

fim() {
  echo
  echo "RESULTADO: $npassa PASSA | $nfalha FALHA   (região $AWS_DEFAULT_REGION, $(date -u +%FT%TZ))"
  [[ "$nfalha" -eq 0 ]]
  exit $?
}

CONTA="$(aws sts get-caller-identity --query Account --output text 2>/dev/null)" || {
  echo "FALHA  [-]  sem credenciais AWS válidas (aws sts get-caller-identity)"
  exit 2
}

if [[ "$MODO" == pos ]]; then
  titulo "13. destroy limpo (nenhum recurso órfão)"
  sobra=""
  for b in $(aws s3api list-buckets --query "Buckets[?starts_with(Name, 'eda262-g10-')].Name" --output text); do
    case "$b" in
      eda262-g10-terraform-state*) [[ "$INCLUIR_BOOTSTRAP" == 1 ]] && sobra+=" bucket:$b" ;;
      *) sobra+=" bucket:$b" ;;
    esac
  done
  for x in $(aws glue get-databases --query "DatabaseList[?starts_with(Name, 'eda262_g10_')].Name" --output text); do sobra+=" glue_database:$x"; done
  for x in $(aws glue list-jobs --query "JobNames[?starts_with(@, 'eda262-g10-')]" --output text); do sobra+=" glue_job:$x"; done
  for x in $(aws glue list-crawlers --query "CrawlerNames[?starts_with(@, 'eda262-g10-')]" --output text); do sobra+=" crawler:$x"; done
  for x in $(aws athena list-work-groups --query "WorkGroups[?starts_with(Name, 'eda262-g10-')].Name" --output text); do sobra+=" workgroup:$x"; done
  for x in $(aws iam list-roles --query "Roles[?starts_with(RoleName, 'eda262-g10-')].RoleName" --output text); do sobra+=" iam_role:$x"; done
  for x in $(aws iam list-policies --scope Local --query "Policies[?starts_with(PolicyName, 'eda262-g10-')].PolicyName" --output text); do sobra+=" iam_policy:$x"; done
  for x in $(aws lakeformation list-resources --query "ResourceInfoList[?contains(ResourceArn, 'eda262-g10-')].ResourceArn" --output text); do sobra+=" lf_registro:$x"; done
  if [[ "$INCLUIR_BOOTSTRAP" == 1 ]] && aws dynamodb describe-table --table-name eda262-g10-terraform-locks >/dev/null 2>&1; then
    sobra+=" dynamodb:eda262-g10-terraform-locks"
  fi
  sobra="$(echo "$sobra" | tr ' ' '\n' | grep -v '^None$' | grep -v '^$' | tr '\n' ' ')"
  if vazio "$sobra"; then
    PASSA 13 "nenhum bucket, database, job, crawler, workgroup, papel, política ou registro do Lake Formation eda262-g10- sobrou na conta $CONTA$([[ "$INCLUIR_BOOTSTRAP" == 1 ]] && echo ' (incluindo state e lock)')"
  else
    FALHA 13 "sobrou:$sobra"
  fi
  fim
fi

carregar_outputs || {
  echo "FALHA  [0]  não li os outputs do Terraform em $TFDIR: rode o apply e use o mesmo workspace"
  exit 2
}
[[ -f "$ESPERADO" ]] || { echo "FALHA  [0]  não achei $ESPERADO"; exit 2; }

B_RAW="$(tfout bucket_raw)"
B_TRUSTED="$(tfout bucket_trusted)"
B_REFINED="$(tfout bucket_refined)"
B_ART="$(tfout bucket_artefatos)"
B_RES="$(tfout bucket_athena_results)"
DB_RAW="$(tfout database_raw)"
DB_TRUSTED="$(tfout database_trusted)"
DB_REFINED="$(tfout database_refined)"
T_RAW="$(tfout tabela_raw)"
T_TRUSTED="$(tfout tabela_trusted)"
T_REFINED="$(tfout tabela_refined)"
JOB_TRUSTED="$(tfout job_trusted)"
JOB_REFINED="$(tfout job_refined)"
META_REFINED="$(tfout meta_bytes_refined)"
META_TRUSTED="$(tfout meta_bytes_trusted)"
WS="$(terraform -chdir="$TFDIR" workspace show 2>/dev/null)"
DIA_BACKFILL="$(esperado dias_backfill.0)"
TOTAL_TRUSTED="$(esperado trusted_final.linhas)"
REGIAO="$AWS_DEFAULT_REGION"

echo "verifica.sh Parte 2 · conta $CONTA · região $REGIAO · workspace $WS"

titulo "0. Terraform: módulo, backend remoto S3 + DynamoDB e workspace"
TFSTATE_LOCAL="$TFDIR/.terraform/terraform.tfstate"
read -r BACKEND ST_BUCKET ST_KEY ST_LOCK <<<"$(python3 -c '
import json, sys
b = json.load(open(sys.argv[1]))["backend"]
c = b.get("config", {})
print(b.get("type"), c.get("bucket") or "-", c.get("key") or "-", c.get("dynamodb_table") or "-")' "$TFSTATE_LOCAL" 2>/dev/null || echo "- - - -")"
CHAVE_STATE="$ST_KEY"
[[ "$WS" != default ]] && CHAVE_STATE="env:/$WS/$ST_KEY"
if [[ "$BACKEND" == s3 ]] && grep -q 'module "lake_farmacia"' "$TFDIR/main.tf" \
  && [[ -n "$WS" && "$WS" != default ]] \
  && aws s3api head-object --bucket "$ST_BUCKET" --key "$CHAVE_STATE" >/dev/null 2>&1 \
  && aws dynamodb describe-table --table-name "$ST_LOCK" >/dev/null 2>&1; then
  PASSA 0 "módulo lake_farmacia, state em s3://$ST_BUCKET/$CHAVE_STATE, lock DynamoDB $ST_LOCK, workspace '$WS'"
else
  FALHA 0 "backend=$BACKEND bucket=$ST_BUCKET chave=$CHAVE_STATE lock=$ST_LOCK workspace=$WS"
fi

titulo "1. Três camadas raw / trusted / refined"
ok=1
detalhe=""
REGISTRADOS="$(aws lakeformation list-resources --query 'ResourceInfoList[].ResourceArn' --output text 2>/dev/null)"
for par in "raw:$B_RAW:$DB_RAW:$T_RAW" "trusted:$B_TRUSTED:$DB_TRUSTED:$T_TRUSTED" "refined:$B_REFINED:$DB_REFINED:$T_REFINED"; do
  IFS=: read -r camada bucket db tabela <<<"$par"
  aws s3api head-bucket --bucket "$bucket" >/dev/null 2>&1 || { ok=0; detalhe+=" sem_bucket:$bucket"; }
  aws glue get-table --database-name "$db" --name "$tabela" >/dev/null 2>&1 || { ok=0; detalhe+=" sem_tabela:$db.$tabela"; }
  [[ " $REGISTRADOS " == *"arn:aws:s3:::$bucket"* ]] || { ok=0; detalhe+=" sem_registro_lf:$bucket"; }
done
if [[ "$ok" == 1 ]]; then
  PASSA 1 "buckets $B_RAW, $B_TRUSTED, $B_REFINED; databases ${DB_RAW%_raw}_{raw,trusted,refined}; 3 locais registrados no Lake Formation"
else
  FALHA 1 "$detalhe"
fi

titulo "2. Nomenclatura eda262-g10- e tags obrigatórias (turma, grupo, projeto)"
checa_tags() {
  python3 -c '
import json, sys
try:
    t = json.load(sys.stdin)
except Exception:
    print("sem_tags"); sys.exit()
if isinstance(t, dict):
    t = t.get("TagSet", t.get("Tags", t))
if isinstance(t, list):
    t = {x["Key"]: x["Value"] for x in t}
falta = [f"{k}={v}" for k, v in {"turma": "eda262", "grupo": "g10", "projeto": "engenharia-de-dados"}.items() if t.get(k) != v]
print("ok" if not falta else "faltam:" + ",".join(falta))'
}
ok=1
detalhe=""
n=0
avalia() {
  local nome="$1" resultado="$2"
  n=$((n + 1))
  case "$nome" in eda262-g10-* | eda262_g10_*) ;; *) ok=0; detalhe+=" nome:$nome" ;; esac
  [[ "$resultado" == ok ]] || { ok=0; detalhe+=" $nome($resultado)"; }
}
for b in "$B_RAW" "$B_TRUSTED" "$B_REFINED" "$B_ART" "$B_RES" "$ST_BUCKET"; do
  avalia "$b" "$(aws s3api get-bucket-tagging --bucket "$b" --output json 2>/dev/null | checa_tags)"
done
for db in "$DB_RAW" "$DB_TRUSTED" "$DB_REFINED"; do
  avalia "$db" "$(aws glue get-tags --resource-arn "arn:aws:glue:$REGIAO:$CONTA:database/$db" --output json 2>/dev/null | checa_tags)"
done
for j in "$JOB_TRUSTED" "$JOB_REFINED"; do
  avalia "$j" "$(aws glue get-tags --resource-arn "arn:aws:glue:$REGIAO:$CONTA:job/$j" --output json 2>/dev/null | checa_tags)"
done
for p in engenharia analista negocio; do
  wg="$(tfout "workgroup_$p")"
  avalia "$wg" "$(aws athena list-tags-for-resource --resource-arn "arn:aws:athena:$REGIAO:$CONTA:workgroup/$wg" --output json 2>/dev/null | checa_tags)"
done
for r in $(tfout nomes_iam | json_campo papeis | python3 -c 'import json,sys; print(" ".join(json.load(sys.stdin)))'); do
  avalia "$r" "$(aws iam list-role-tags --role-name "$r" --output json 2>/dev/null | checa_tags)"
done
for pol in $(tfout nomes_iam | json_campo politicas | python3 -c 'import json,sys; print(" ".join(json.load(sys.stdin)))'); do
  avalia "$pol" "$(aws iam list-policy-tags --policy-arn "arn:aws:iam::$CONTA:policy/$pol" --output json 2>/dev/null | checa_tags)"
done
avalia "$ST_LOCK" "$(aws dynamodb list-tags-of-resource --resource-arn "arn:aws:dynamodb:$REGIAO:$CONTA:table/$ST_LOCK" --output json 2>/dev/null | checa_tags)"
if [[ "$ok" == 1 ]]; then
  PASSA 2 "$n recursos (buckets, databases, jobs, workgroups, papéis, políticas, state e lock) com prefixo e as 3 tags"
else
  FALHA 2 "$detalhe"
fi

titulo "3. Schema declarado no IaC, sem Crawler"
CRAWLERS="$(aws glue list-crawlers --query 'CrawlerNames' --output text 2>/dev/null)"
CRAWLER_NOSSO=""
for c in $CRAWLERS; do
  alvo="$(aws glue get-crawler --name "$c" --query 'Crawler.[Targets.S3Targets[].Path, DatabaseName]' --output text 2>/dev/null)"
  [[ "$alvo" == *eda262-g10-* || "$alvo" == *eda262_g10_* ]] && CRAWLER_NOSSO+=" $c"
done
ESQUEMA="$(for par in "$DB_RAW:$T_RAW:9" "$DB_TRUSTED:$T_TRUSTED:11" "$DB_REFINED:$T_REFINED:7"; do
  IFS=: read -r db t nesperado <<<"$par"
  aws glue get-table --database-name "$db" --name "$t" --output json 2>/dev/null | python3 -c '
import json, sys
t = json.load(sys.stdin)["Table"]
cols = t["StorageDescriptor"]["Columns"]
p = t.get("Parameters", {})
crawler = any(k in p for k in ("UPDATED_BY_CRAWLER", "CrawlerSchemaSerializerVersion", "CrawlerSchemaDeserializerVersion"))
ok = len(cols) == int(sys.argv[2]) and all(c.get("Type") for c in cols) and not crawler
marca = "(crawler)" if crawler else ""
print(sys.argv[1] + "=" + str(len(cols)) + "col" + marca + ("" if ok else "!"))' "$t@$db" "$nesperado"
done | tr '\n' ' ')"
if vazio "$CRAWLER_NOSSO" && [[ "$ESQUEMA" != *"!"* ]] && ! grep -rq --include='*.tf' --exclude-dir=.terraform 'aws_glue_crawler' "$TFDIR"; then
  PASSA 3 "tabelas declaradas em aws_glue_catalog_table, nenhum crawler: $ESQUEMA"
else
  FALHA 3 "crawlers:${CRAWLER_NOSSO:- nenhum} esquema: $ESQUEMA"
fi

titulo "4. Formato e partição: raw CSV por chegada; trusted e refined Parquet Snappy por dt"
formato() {
  aws glue get-table --database-name "$1" --name "$2" --output json 2>/dev/null | python3 -c '
import json, sys
t = json.load(sys.stdin)["Table"]
serde = t["StorageDescriptor"]["SerdeInfo"]["SerializationLibrary"].rsplit(".", 1)[-1]
chaves = ",".join(k["Name"] for k in t.get("PartitionKeys", []))
proj = t.get("Parameters", {}).get("projection.enabled", "false")
print(serde, chaves, proj)'
}
arquivos() {
  aws s3api list-objects-v2 --bucket "$1" --prefix "$2" --query 'Contents[].Key' --output text 2>/dev/null | tr '\t' '\n' | python3 -c '
import sys, collections
chaves = [l.strip() for l in sys.stdin if l.strip() and l.strip() != "None"]
dados = [k for k in chaves if k.count("/") >= 2 and k.split("/")[1].startswith("dt=")
         and not k.rsplit("/", 1)[-1].startswith(("_", ".")) and not k.endswith("$folder$")]
por_dt = collections.Counter(k.split("/")[1] for k in dados)
snappy = all(k.endswith(".snappy.parquet") for k in dados)
print(len(dados), len(por_dt), max(por_dt.values()) if por_dt else 0, "snappy" if snappy and dados else "nao_snappy")'
}
read -r S_RAW K_RAW P_RAW <<<"$(formato "$DB_RAW" "$T_RAW")"
read -r S_TRU K_TRU P_TRU <<<"$(formato "$DB_TRUSTED" "$T_TRUSTED")"
read -r S_REF K_REF P_REF <<<"$(formato "$DB_REFINED" "$T_REFINED")"
read -r N_TRU D_TRU M_TRU Z_TRU <<<"$(arquivos "$B_TRUSTED" itens_pedido/)"
read -r N_REF D_REF M_REF Z_REF <<<"$(arquivos "$B_REFINED" receita_categoria_dia/)"
if [[ "$S_RAW" == OpenCSVSerde && "$K_RAW" == dt && "$S_TRU" == ParquetHiveSerDe && "$K_TRU" == dt \
  && "$S_REF" == ParquetHiveSerDe && "$K_REF" == dt && "$P_TRU" == true && "$P_REF" == true \
  && "$Z_TRU" == snappy && "$Z_REF" == snappy && "$D_TRU" == 60 && "$D_REF" == 60 && "$M_TRU" -le 4 && "$M_REF" -le 4 ]]; then
  PASSA 4 "trusted: $N_TRU arquivos .snappy.parquet em $D_TRU partições dt (máx $M_TRU/pasta); refined: $N_REF em $D_REF; partition projection ligada"
else
  FALHA 4 "raw=$S_RAW/$K_RAW trusted=$S_TRU/$K_TRU/proj=$P_TRU/$Z_TRU/$D_TRU dts/máx $M_TRU refined=$S_REF/$K_REF/proj=$P_REF/$Z_REF/$D_REF dts/máx $M_REF"
fi

titulo "5. Limpeza raw -> trusted conferida no Athena (perfil engenharia)"
SQL5="SELECT count(*), count(DISTINCT item_id), count(DISTINCT categoria),
 sum(CASE WHEN categoria <> lower(trim(categoria)) THEN 1 ELSE 0 END), min(quantidade), min(preco_unitario),
 sum(CASE WHEN lower(produto_nome) = 'null' THEN 1 ELSE 0 END), sum(CASE WHEN data_pedido IS NULL THEN 1 ELSE 0 END),
 count(DISTINCT dt), round(100.0 * sum(CASE WHEN status_pagamento = 'cancelado' THEN 1 ELSE 0 END) / count(*), 2)
 FROM $DB_TRUSTED.$T_TRUSTED"
R5="$(ATHENA_ROTULO=limpeza-trusted consulta_como engenharia "$SQL5")"
read -r E5 _ _ <<<"$(printf '%s\n' "$R5" | head -1)"
IFS=$'\t' read -r TOT DIST CATS SUJAS MINQ MINP NULLS DNULL DTS PCTC <<<"$(printf '%s\n' "$R5" | sed -n 2p)"
SQL5B="SELECT count(*) FROM (SELECT pedido_id FROM $DB_TRUSTED.$T_TRUSTED GROUP BY pedido_id HAVING count(DISTINCT dt) > 1)"
R5B="$(consulta_como engenharia "$SQL5B" | sed -n 2p)"
if [[ "$E5" == OK && "$TOT" == "$TOTAL_TRUSTED" && "$DIST" == "$TOT" && "$CATS" == 5 && "$SUJAS" == 0 \
  && "$MINQ" -ge 1 && "$NULLS" == 0 && "$DNULL" == 0 && "$DTS" == 60 && "$R5B" == 0 ]] \
  && python3 -c "import sys; sys.exit(0 if float('$MINP') > 0 else 1)" 2>/dev/null; then
  PASSA 5 "$TOT itens = $DIST item_id distintos (esperado $TOTAL_TRUSTED); 5 categorias normalizadas; quantidade mín $MINQ; preço mín $MINP; 0 'null'; 0 data nula; 60 dias; 0 pedido em 2 datas; cancelados $PCTC% dos itens"
else
  FALHA 5 "estado=$E5 total=$TOT distintos=$DIST categorias=$CATS sujas=$SUJAS qmin=$MINQ pmin=$MINP null=$NULLS datas_nulas=$DNULL dts=$DTS pedidos_2_datas=$R5B"
fi

titulo "6. Idempotência: executar de novo não muda a contagem"
ultimos_relatorios() {
  local consulta="sort_by(Contents, &LastModified)[-2:].Key"
  [[ -n "${2:-}" ]] && consulta="sort_by(Contents[?$2], &LastModified)[-2:].Key"
  aws s3api list-objects-v2 --bucket "$B_ART" --prefix "relatorios/$1/" \
    --query "$consulta" --output text 2>/dev/null | tr '\t' ' '
}
compara_relatorios() {
  local a="$1" b="$2" campos="$3"
  python3 - "$campos" <(aws s3 cp "s3://$B_ART/$a" - 2>/dev/null) <(aws s3 cp "s3://$B_ART/$b" - 2>/dev/null) <<'PY'
import json, sys
campos = sys.argv[1].split(",")
x, y = json.load(open(sys.argv[2])), json.load(open(sys.argv[3]))
iguais = all(x.get(c) == y.get(c) for c in campos)
print(("IGUAL" if iguais else "DIFERENTE") + f" {x.get(campos[0])} {y.get(campos[0])}")
PY
}
snapshot_athena() {
  local t r
  t="$(consulta_como engenharia "SELECT count(*), count(DISTINCT item_id), sum(valor_item), count(DISTINCT dt) FROM $DB_TRUSTED.$T_TRUSTED" | sed -n 2p)"
  r="$(consulta_como engenharia "SELECT count(*), sum(receita), sum(pedidos) FROM $DB_REFINED.$T_REFINED" | sed -n 2p)"
  echo "$t | $r" | tr '\t' ' '
}
read -r D1 D2 <<<"$(ultimos_relatorios trusted/diaria)"
read -r K1 K2 <<<"$(ultimos_relatorios trusted/backfill)"
read -r F1 F2 <<<"$(ultimos_relatorios refined "contains(Key, '/completa/') || contains(Key, '/backfill/')")"
if [[ "$REEXECUTAR" == 1 ]] || vazio "${D2:-}" || vazio "${F2:-}"; then
  info "reexecutando o pipeline inteiro (diaria + backfill $DIA_BACKFILL + refined), ~8 min"
  ANTES6="$(snapshot_athena)"
  "$RAIZ/parte-2/rodar-jobs.sh" tudo >/dev/null
  DEPOIS6="$(snapshot_athena)"
  if [[ -n "$ANTES6" && "$ANTES6" == "$DEPOIS6" ]]; then
    PASSA 6 "pipeline reexecutado ao vivo: antes [$ANTES6] = depois [$DEPOIS6]"
  else
    FALHA 6 "antes [$ANTES6] depois [$DEPOIS6]"
  fi
else
  CMP_D="$(compara_relatorios "$D1" "$D2" linhas_na_tabela,itens_distintos_na_tabela,valor_total_itens,linhas_por_dt)"
  CMP_F="$(compara_relatorios "$F1" "$F2" linhas_na_tabela,receita_total_sem_cancelados,pedidos_somados,resposta)"
  CMP_K="IGUAL"
  vazio "${K2:-}" || CMP_K="$(compara_relatorios "$K1" "$K2" linhas_na_tabela,itens_distintos_na_tabela,valor_total_itens,linhas_por_dt)"
  if [[ "$CMP_D" == IGUAL* && "$CMP_F" == IGUAL* && "$CMP_K" == IGUAL* ]]; then
    PASSA 6 "carga diária 2x: $CMP_D linhas; backfill 2x: $CMP_K; refined 2x: $CMP_F linhas (relatórios dos jobs em s3://$B_ART/relatorios/)"
  else
    FALHA 6 "diária: $CMP_D | backfill: $CMP_K | refined: $CMP_F"
  fi
fi

titulo "7. Backfill da partição dt=$DIA_BACKFILL sem afetar as demais"
read -r _ ULT_K <<<"$(ultimos_relatorios trusted/backfill)"
vazio "${ULT_K:-}" && ULT_K="$(ultimos_relatorios trusted/backfill | awk '{print $1}')"
R7="$(python3 - "$DIA_BACKFILL" "$(esperado trusted_final.linhas_dia_backfill)" "$(esperado trusted_apos_diaria.linhas_dia_backfill)" \
  <(aws s3 cp "s3://$B_ART/$ULT_K" - 2>/dev/null) <(aws s3 cp "s3://$B_ART/$D2" - 2>/dev/null) <<'PY'
import json, sys
dia, depois_esp, antes_esp = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
try:
    b, d = json.load(open(sys.argv[4])), json.load(open(sys.argv[5]))
except Exception:
    print("SEM_RELATORIO"); sys.exit()
outras = [k for k in d["linhas_por_dt"] if k != dia and d["linhas_por_dt"][k] != b["linhas_por_dt"].get(k)]
ok = b["dias"] == dia and b["linhas_gravadas_neste_run"] == depois_esp and b["linhas_por_dt"][dia] == depois_esp \
     and d["linhas_por_dt"][dia] == antes_esp and not outras and b["particoes_gravadas_neste_run"] == 1
print(("OK" if ok else "NAO"), d["linhas_por_dt"][dia], b["linhas_por_dt"][dia], len(outras), len(d["linhas_por_dt"]) - 1)
PY
)"
read -r OK7 ANTES7 DEPOIS7 ALTERADAS7 OUTRAS7 <<<"$R7"
VIVO7="$(consulta_como engenharia "SELECT count(*), count(DISTINCT item_id) FROM $DB_TRUSTED.$T_TRUSTED WHERE dt = '$DIA_BACKFILL'" | sed -n 2p | tr '\t' ' ')"
if [[ "$OK7" == OK && "$VIVO7" == "$DEPOIS7 $DEPOIS7" ]]; then
  PASSA 7 "dt=$DIA_BACKFILL: $ANTES7 -> $DEPOIS7 itens (recuperou o lote fora da janela); $ALTERADAS7 de $OUTRAS7 outras partições alteradas; Athena confirma $DEPOIS7 sem duplicata"
else
  FALHA 7 "relatório: $R7 | Athena dt=$DIA_BACKFILL: $VIVO7 (esperado $(esperado trusted_final.linhas_dia_backfill))"
fi

titulo "8. Meta de custo por consulta (DataScannedInBytes no Athena)"
R_REF="$(ATHENA_ROTULO=pergunta-refined consulta_como negocio "$(sql_pergunta pergunta_refined)")"
R_TRU="$(ATHENA_ROTULO=pergunta-trusted consulta_como analista "$(sql_pergunta pergunta_trusted)")"
R_RAW="$(ATHENA_ROTULO=pergunta-raw consulta_como engenharia "$(sql_pergunta pergunta_raw)")"
read -r E_REF BY_REF Q_REF <<<"$(printf '%s\n' "$R_REF" | head -1)"
read -r E_TRU BY_TRU Q_TRU <<<"$(printf '%s\n' "$R_TRU" | head -1)"
read -r E_RAW BY_RAW Q_RAW <<<"$(printf '%s\n' "$R_RAW" | head -1)"
CUSTO="$(python3 - "$BY_RAW" "$BY_TRU" "$BY_REF" "$META_TRUSTED" "$META_REFINED" <<'PY'
import json, sys
raw, tru, ref, meta_t, meta_r = (int(x or 0) for x in sys.argv[1:6])
usd = lambda b: round(max(b, 10 * 1024 * 1024) / 1e12 * 5, 8)
print(json.dumps({
    "raw": {"bytes": raw, "custo_usd": usd(raw)},
    "trusted": {"bytes": tru, "meta_bytes": meta_t, "custo_usd": usd(tru)},
    "refined": {"bytes": ref, "meta_bytes": meta_r, "custo_usd": usd(ref)},
    "reducao_raw_para_refined": round(raw / ref, 1) if ref else None,
    "reducao_raw_para_trusted": round(raw / tru, 1) if tru else None,
    "preco": "US$ 5,00 por TB lido, mínimo de 10 MB por consulta",
}))
PY
)"
[[ -n "${EVIDENCIAS_DIR:-}" ]] && printf '%s\n' "$CUSTO" >"$EVIDENCIAS_DIR/custo-athena.json"
TETO_NEG="$(aws athena get-work-group --work-group "$(tfout workgroup_negocio)" --query 'WorkGroup.Configuration.[BytesScannedCutoffPerQuery,EnforceWorkGroupConfiguration]' --output text 2>/dev/null | tr '\t' ' ')"
if [[ "$E_REF" == OK && "$E_TRU" == OK && "$E_RAW" == OK && "$BY_REF" -le "$META_REFINED" && "$BY_TRU" -le "$META_TRUSTED" \
  && "$BY_REF" -lt "$BY_TRU" && "$BY_TRU" -lt "$BY_RAW" && "$TETO_NEG" == "10485760 True" ]]; then
  PASSA 8 "refined leu $BY_REF B (meta $META_REFINED); trusted $BY_TRU B (meta $META_TRUSTED); raw CSV $BY_RAW B; redução raw->refined $(echo "$CUSTO" | json_campo reducao_raw_para_refined)x; teto do workgroup negocio 10 MiB"
else
  FALHA 8 "refined=$E_REF/$BY_REF (meta $META_REFINED) trusted=$E_TRU/$BY_TRU (meta $META_TRUSTED) raw=$E_RAW/$BY_RAW teto_negocio='$TETO_NEG'"
fi
info "custo: $CUSTO"

titulo "9. Resposta da pergunta de negócio ($(esperado periodo.0) a $(esperado periodo.1))"
ESP9="$(esperado resposta_final.linhas | python3 -c '
import json, sys
for l in json.load(sys.stdin):
    print("\t".join([l["categoria"], l["receita_30d"], str(l["pedidos_30d"]), l["ticket_medio_pedido"]]))')"
L_REF="$(printf '%s\n' "$R_REF" | tail -n +2)"
L_TRU="$(printf '%s\n' "$R_TRU" | tail -n +2)"
L_RAW="$(printf '%s\n' "$R_RAW" | tail -n +2)"
printf '%s\n' "$L_REF" | sed 's/^/       /'
if [[ "$L_REF" == "$ESP9" && "$L_TRU" == "$ESP9" && "$L_RAW" == "$ESP9" ]]; then
  PASSA 9 "refined, trusted e raw dão a mesma resposta, igual à verdade do gerador (receita sem cancelados; ticket = receita / pedidos distintos)"
else
  FALHA 9 "refined==esperado: $([[ "$L_REF" == "$ESP9" ]] && echo sim || echo não); trusted: $([[ "$L_TRU" == "$ESP9" ]] && echo sim || echo não); raw: $([[ "$L_RAW" == "$ESP9" ]] && echo sim || echo não)"
fi

titulo "10. Lake Formation: permissão por camada, acesso permitido e negado"
iap=""
for db in "$DB_RAW" "$DB_TRUSTED" "$DB_REFINED"; do
  x="$(aws lakeformation list-permissions --principal DataLakePrincipalIdentifier=IAM_ALLOWED_PRINCIPALS \
    --resource "{\"Database\":{\"Name\":\"$db\"}}" --query 'PrincipalResourcePermissions[].Permissions[]' --output text 2>/dev/null)"
  vazio "$x" || iap+=" $db:$x"
done
for par in "$DB_RAW:$T_RAW" "$DB_TRUSTED:$T_TRUSTED" "$DB_REFINED:$T_REFINED"; do
  IFS=: read -r db t <<<"$par"
  x="$(aws lakeformation list-permissions --principal DataLakePrincipalIdentifier=IAM_ALLOWED_PRINCIPALS \
    --resource "{\"Table\":{\"DatabaseName\":\"$db\",\"Name\":\"$t\"}}" --query 'PrincipalResourcePermissions[].Permissions[]' --output text 2>/dev/null)"
  vazio "$x" || iap+=" $db.$t:$x"
done
estado() { printf '%s\n' "$1" | head -1 | awk '{print $1}'; }
primeira() { printf '%s\n' "$1" | sed -n 2p | tr '\t' ' '; }
N_REF_OK="$E_REF"
N_TRU="$(estado "$(consulta_como negocio "SELECT count(*) FROM $DB_TRUSTED.$T_TRUSTED WHERE dt = '$DIA_BACKFILL'")")"
N_RAW="$(estado "$(consulta_como negocio "SELECT count(*) FROM $DB_RAW.$T_RAW WHERE dt = '$DIA_BACKFILL'")")"
if com_papel negocio aws s3 ls "s3://$B_REFINED/receita_categoria_dia/" >/dev/null 2>&1; then N_S3=LEU; else N_S3=RECUSADO; fi
A_TRU_R="$(consulta_como analista "SELECT count(item_id) FROM $DB_TRUSTED.$T_TRUSTED")"
A_TRU="$(estado "$A_TRU_R")"
A_TRU_N="$(primeira "$A_TRU_R")"
A_CLI="$(estado "$(consulta_como analista "SELECT cliente_id FROM $DB_TRUSTED.$T_TRUSTED WHERE dt = '$DIA_BACKFILL' LIMIT 1")")"
A_RAW="$(estado "$(consulta_como analista "SELECT count(*) FROM $DB_RAW.$T_RAW WHERE dt = '$DIA_BACKFILL'")")"
A_REF="$(estado "$(consulta_como analista "SELECT count(*) FROM $DB_REFINED.$T_REFINED WHERE dt = '$DIA_BACKFILL'")")"
G_RAW_R="$(consulta_como engenharia "SELECT count(*) FROM $DB_RAW.$T_RAW")"
G_RAW="$(estado "$G_RAW_R")"
G_RAW_N="$(primeira "$G_RAW_R")"
LINHA10="negocio: refined=$N_REF_OK trusted=$N_TRU raw=$N_RAW s3_direto=$N_S3 | analista: trusted=$A_TRU($A_TRU_N) cliente_id=$A_CLI raw=$A_RAW refined=$A_REF | engenharia: raw=$G_RAW($G_RAW_N linhas)"
if vazio "$iap" && [[ "$N_REF_OK" == OK && "$N_TRU" == RECUSADO && "$N_RAW" == RECUSADO && "$N_S3" == RECUSADO \
  && "$A_TRU" == OK && "$A_TRU_N" == "$TOTAL_TRUSTED" && "$A_CLI" == RECUSADO && "$A_RAW" == RECUSADO && "$A_REF" == OK \
  && "$G_RAW" == OK && "$G_RAW_N" == "$(esperado raw.linhas)" ]]; then
  PASSA 10 "IAM_ALLOWED_PRINCIPALS revogado nos 3 databases e 3 tabelas; $LINHA10"
else
  FALHA 10 "IAM_ALLOWED_PRINCIPALS:${iap:- nenhum} | $LINHA10"
fi

titulo "11. Contrato da refined no catálogo"
C11="$(aws glue get-table --database-name "$DB_REFINED" --name "$T_REFINED" --output json 2>/dev/null | python3 -c '
import json, sys
t = json.load(sys.stdin)["Table"]
p = t.get("Parameters", {})
desc = (t.get("Description") or "").strip()
cols = t["StorageDescriptor"]["Columns"] + t.get("PartitionKeys", [])
sem = [c["Name"] for c in cols if not (c.get("Comment") or "").strip()]
faltam = [k for k in ("dono", "grao", "atualizacao", "data_referencia") if not p.get(k)]
ok = len(desc) >= 40 and not sem and not faltam
sem_txt = ",".join(sem) or "-"
faltam_txt = ",".join(faltam) or "-"
print(("OK" if ok else "NAO"), len(desc), len(cols), sem_txt, faltam_txt)')"
read -r OK11 DESC11 COLS11 SEM11 FALT11 <<<"$C11"
if [[ "$OK11" == OK ]]; then
  PASSA 11 "descrição com $DESC11 caracteres, dono/grão/atualização/data_referencia nos parâmetros, comentário nas $COLS11 colunas (inclui dt)"
else
  FALHA 11 "descrição=$DESC11 caracteres, sem comentário: $SEM11, parâmetros faltando: $FALT11"
fi

titulo "12. Documentação"
FALT12=""
for f in DECISOES.md README.md; do [[ -s "$RAIZ/$f" ]] || FALT12+=" $f"; done
for termo in "Grão" "Chave" "Partição" "Formato" "Custo" "Idempot" "Backfill" "Lake Formation"; do
  grep -qi "$termo" "$RAIZ/DECISOES.md" 2>/dev/null || FALT12+=" DECISOES:$termo"
done
PEND="$(grep -c 'PENDENTE MEDIÇÃO AWS' "$RAIZ/DECISOES.md" 2>/dev/null || true)"
if vazio "$FALT12"; then
  PASSA 12 "DECISOES.md cobre grão, chaves, partição, formato, custo, idempotência, backfill e Lake Formation; README.md presente"
else
  FALHA 12 "faltando:$FALT12"
fi
info "marcadores [PENDENTE MEDIÇÃO AWS] restantes no DECISOES.md: ${PEND:-0} (preencha com parte-2/scripts/atualizar_numeros_aws.py)"

echo
echo "evidência: conta=$CONTA workspace=$WS trusted=$TOT itens backfill_dt=$DIA_BACKFILL:$ANTES7->$DEPOIS7 bytes_refined=$BY_REF bytes_trusted=$BY_TRU bytes_raw=$BY_RAW"
info "falta rodar depois do destroy: ./verificacao/verifica.sh --pos-destroy"
fim
