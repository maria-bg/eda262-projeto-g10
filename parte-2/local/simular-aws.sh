#!/usr/bin/env bash
set -euo pipefail
PARTE2="$(cd "$(dirname "$0")/.." && pwd)"
RAIZ="$(cd "$PARTE2/.." && pwd)"
SIM="${1:-${TMPDIR:-/tmp}/eda262-g10-simulacao}"
PY="$PARTE2/.venv/bin/python"
[[ -x "$PY" ]] || { echo "crie o venv antes: parte-2/local/preparar-ambiente.sh" >&2; exit 2; }

rm -rf "$SIM"
mkdir -p "$SIM/bin" "$SIM/estado"
rsync -a --exclude .git --exclude .venv --exclude 'parte-2/dados' --exclude 'evidencias/aws' --exclude '.terraform' \
  --exclude 'backend.hcl' --exclude '*.auto.tfvars' --exclude 'terraform.tfstate*' "$RAIZ/" "$SIM/repo/"

for cmd in aws terraform; do
  cat >"$SIM/bin/$cmd" <<SH
#!/usr/bin/env bash
export SIMULADOR_ESTADO="$SIM/estado" SIMULADOR_PARTE2="$SIM/repo/parte-2" PYTHONPATH="$PARTE2/local/simulador"
$([[ "$cmd" == terraform ]] && echo 'export SIMULADOR_MODO=terraform')
exec "$PY" "$PARTE2/local/simulador/aws_simulado.py" "\$@"
SH
  chmod +x "$SIM/bin/$cmd"
done

export PATH="$SIM/bin:$PATH"
export JAVA_HOME="${JAVA_HOME:-/opt/homebrew/opt/openjdk@17/libexec/openjdk.jdk/Contents/Home}"
export PYSPARK_PYTHON="$PY"
unset AWS_PROFILE
echo "simulação em $SIM (aws e terraform simulados; Glue executa os scripts PySpark reais; Athena via DuckDB)"
"$SIM/repo/parte-2/executar-tudo-e-coletar-evidencias.sh" "${@:2}"
