import argparse
import json
from pathlib import Path


def esperado(manifesto):
    e = manifesto["esperado"]
    dia = manifesto["dias_backfill"][0]
    return {
        "origem": "parte-2/scripts/gerar_dados.py --seed 42 --data-referencia 2026-11-30 (verdade calculada antes de sujar os dados)",
        "seed": manifesto["seed"],
        "data_referencia": manifesto["data_referencia"],
        "periodo": e["resposta_final"]["periodo"],
        "janela_atraso_dias": manifesto["janela_atraso_dias"],
        "dias_backfill": manifesto["dias_backfill"],
        "raw": {k: manifesto["raw"][k] for k in ("arquivos", "linhas", "bytes")},
        "carga_diaria": e["carga_diaria"],
        "backfill": e["backfill"],
        "trusted_apos_diaria": {
            "linhas": e["trusted_apos_carga_diaria"]["linhas"],
            "linhas_dia_backfill": e["trusted_apos_carga_diaria"]["linhas_por_dt"][dia],
        },
        "trusted_final": {
            **{k: v for k, v in e["trusted_apos_backfill"].items() if k != "linhas_por_dt"},
            "linhas_dia_backfill": e["trusted_apos_backfill"]["linhas_por_dt"][dia],
        },
        "resposta_apos_carga_diaria": e["resposta_apos_carga_diaria"],
        "resposta_final": e["resposta_final"],
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--manifesto", type=Path, required=True)
    p.add_argument("--saida", type=Path, required=True)
    a = p.parse_args()
    dado = esperado(json.loads(a.manifesto.read_text(encoding="utf-8")))
    a.saida.write_text(json.dumps(dado, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
