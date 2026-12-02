import json
import re
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
EVID = RAIZ / "evidencias" / "aws"
DECISOES = RAIZ / "DECISOES.md"
MARCADOR = re.compile(r"<!--aws:(\w+)-->(.*?)<!--/aws-->", re.S)


def inteiro(n):
    return f"{int(n):,}".replace(",", ".")


def decimal_br(x, casas=1):
    return f"{x:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def ler_json(nome):
    arq = EVID / nome
    return json.loads(arq.read_text()) if arq.exists() else None


def ler_texto(nome):
    arq = EVID / nome
    return arq.read_text(errors="replace") if arq.exists() else ""


def resultado(texto):
    m = re.findall(r"RESULTADO: (\d+) PASSA \| (\d+) FALHA", texto)
    return (int(m[-1][0]), int(m[-1][1])) if m else None


def criterio(texto, numero):
    m = re.search(rf"^(PASSA|FALHA)\s+\[{numero}\]\s+(.*)$", texto, re.M)
    return (m.group(1), m.group(2).strip()) if m else None


def coletar():
    v = {}
    custo = ler_json("custo-athena.json")
    if custo:
        for camada in ("raw", "trusted", "refined"):
            b = custo[camada]["bytes"]
            if b:
                v[f"bytes_{camada}"] = f"**{inteiro(b)} B** (US$ {decimal_br(custo[camada]['custo_usd'], 8)})"
        if custo.get("reducao_raw_para_trusted"):
            v["reducao_trusted"] = f"**{decimal_br(custo['reducao_raw_para_trusted'])}**"
        if custo.get("reducao_raw_para_refined"):
            v["reducao_refined"] = f"**{decimal_br(custo['reducao_raw_para_refined'])}**"

    q = ler_json("athena-pergunta-refined.json")
    if q:
        ms = q["QueryExecution"].get("Statistics", {}).get("EngineExecutionTimeInMillis")
        if ms is not None:
            v["tempo_refined_ms"] = f"**{inteiro(ms)}**"

    m = re.search(r"data_execucao_utc=(\S+)", ler_texto("00-preflight.txt"))
    if m:
        conta = re.search(r"conta=(\d+)", ler_texto("00-preflight.txt"))
        v["data_execucao"] = f"**{m.group(1)}**" + (f" (conta ...{conta.group(1)[-4:]})" if conta else "")

    r = resultado(ler_texto("08-verifica.txt"))
    if r:
        v["verifica"] = f"**{r[0]} PASSA, {r[1]} FALHA** em `evidencias/aws/08-verifica.txt`"

    pos = [(nome, resultado(ler_texto(nome))) for nome in ("09-verifica-pos-destroy.txt", "10-verifica-pos-destroy-com-bootstrap.txt")]
    pos = [(nome, r) for nome, r in pos if r]
    if pos:
        ok = all(r[1] == 0 for _, r in pos)
        v["pos_destroy"] = ("**PASSA**" if ok else "**FALHA**") + ", " + "; ".join(f"`{n}`" for n, _ in pos)

    m = re.search(r"Resources: (\d+) added", ler_texto("04-terraform-apply.txt"))
    linhas = [l for l in ler_texto("04-terraform-state-list.txt").splitlines() if l.strip()]
    if m:
        v["recursos_apply"] = f"**{m.group(1)}** (`evidencias/aws/04-terraform-apply.txt`)"
    elif linhas:
        v["recursos_apply"] = f"**{len(linhas)}** no state (`evidencias/aws/04-terraform-state-list.txt`)"
    return v, custo


def preencher(valores):
    texto = DECISOES.read_text()
    trocados = []

    def trocar(m):
        nome = m.group(1)
        if nome in valores:
            trocados.append(nome)
            return f"<!--aws:{nome}-->{valores[nome]}<!--/aws-->"
        return m.group(0)

    novo = MARCADOR.sub(trocar, texto)
    DECISOES.write_text(novo)
    pendentes = sorted({m.group(1) for m in MARCADOR.finditer(novo) if "PENDENTE" in m.group(2)})
    return trocados, pendentes


def resumo(valores, custo, trocados, pendentes):
    verifica = ler_texto("08-verifica.txt")
    linhas = ["# Execução na AWS: resumo", ""]
    if "data_execucao" in valores:
        linhas += [f"Execução: {valores['data_execucao']}", ""]
    linhas += ["## verifica.sh", "", "| Critério | Resultado | Detalhe |", "|---|---|---|"]
    for n in range(13):
        c = criterio(verifica, n)
        if c:
            linhas.append(f"| {n} | {c[0]} | {c[1].replace('|', '/')} |")
    for nome in ("09-verifica-pos-destroy.txt", "10-verifica-pos-destroy-com-bootstrap.txt"):
        c = criterio(ler_texto(nome), 13)
        if c:
            linhas.append(f"| 13 ({nome.split('-')[0]}) | {c[0]} | {c[1].replace('|', '/')} |")
    if custo:
        linhas += ["", "## Bytes lidos no Athena (mesma pergunta)", "", "| Camada | DataScannedInBytes | Custo US$ | Meta |", "|---|---|---|---|"]
        for camada in ("raw", "trusted", "refined"):
            c = custo[camada]
            meta = inteiro(c["meta_bytes"]) if c.get("meta_bytes") else "linha de base"
            linhas.append(f"| {camada} | {inteiro(c['bytes'])} | {decimal_br(c['custo_usd'], 8)} | {meta} |")
    linhas += ["", f"Marcadores preenchidos no DECISOES.md: {', '.join(trocados) or 'nenhum'}.",
               f"Ainda pendentes: {', '.join(pendentes) or 'nenhum'}.", ""]
    (EVID / "RESUMO.md").write_text("\n".join(linhas))


def main():
    if not EVID.is_dir():
        print(f"sem {EVID}: rode parte-2/executar-tudo-e-coletar-evidencias.sh antes", file=sys.stderr)
        return 1
    valores, custo = coletar()
    trocados, pendentes = preencher(valores)
    resumo(valores, custo, trocados, pendentes)
    print(f"DECISOES.md: {len(trocados)} números AWS preenchidos; pendentes: {', '.join(pendentes) or 'nenhum'}")
    print(f"resumo em {EVID / 'RESUMO.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
