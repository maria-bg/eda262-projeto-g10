#!/usr/bin/env bash
set -euo pipefail
PARTE2="$(cd "$(dirname "$0")/.." && pwd)"
command -v uv >/dev/null || { echo "instale o uv: https://docs.astral.sh/uv/" >&2; exit 2; }
uv venv --python 3.10 "$PARTE2/.venv"
uv pip install --python "$PARTE2/.venv/bin/python" -r "$PARTE2/local/requirements.txt"
for java in /opt/homebrew/opt/openjdk@17/libexec/openjdk.jdk/Contents/Home /usr/lib/jvm/java-17-openjdk-amd64 /usr/lib/jvm/java-17-openjdk; do
  [[ -x "$java/bin/java" ]] && { echo "export JAVA_HOME=$java"; exit 0; }
done
echo "instale o Java 17 (o Spark 3.3 do Glue 4.0 não roda em Java 21+) e exporte JAVA_HOME" >&2
