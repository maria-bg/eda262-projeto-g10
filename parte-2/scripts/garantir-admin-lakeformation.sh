#!/usr/bin/env bash
set -euo pipefail
export AWS_PAGER=""

ARN="$(aws sts get-caller-identity --query Arn --output text)"
case "$ARN" in
  arn:aws:iam::*:root)
    echo "o usuário root não pode ser administrador do Lake Formation; use um usuário ou papel IAM com AdministratorAccess" >&2
    exit 1 ;;
  arn:aws:sts::*:assumed-role/*)
    PAPEL="$(echo "$ARN" | cut -d/ -f2)"
    ADMIN="$(aws iam get-role --role-name "$PAPEL" --query Role.Arn --output text)" ;;
  *) ADMIN="$ARN" ;;
esac

CONFIG="$(aws lakeformation get-data-lake-settings --query DataLakeSettings --output json)"
NOVA="$(python3 - "$ADMIN" "$CONFIG" <<'PY'
import json, sys
admin, config = sys.argv[1], json.loads(sys.argv[2])
admins = config.get("DataLakeAdmins") or []
if any(a.get("DataLakePrincipalIdentifier") == admin for a in admins):
    print("")
else:
    config["DataLakeAdmins"] = admins + [{"DataLakePrincipalIdentifier": admin}]
    print(json.dumps(config))
PY
)"

if [[ -z "$NOVA" ]]; then
  echo "$ADMIN já é administrador do Lake Formation"
else
  aws lakeformation put-data-lake-settings --data-lake-settings "$NOVA"
  echo "$ADMIN adicionado aos administradores do Lake Formation (os demais foram mantidos)"
fi
