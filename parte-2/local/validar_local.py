import argparse
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

PARTE2 = Path(__file__).resolve().parents[1]
RAIZ = PARTE2.parent
SCRIPTS_GLUE = PARTE2 / "terraform" / "scripts"
SQL = PARTE2 / "sql"
PRECO_ATHENA_POR_TB = 5.0
MINIMO_COBRADO_BYTES = 10 * 1024 * 1024
DBS = {
    "db_raw": "eda262_g10_farmacia_raw",
    "db_trusted": "eda262_g10_farmacia_trusted",
    "db_refined": "eda262_g10_farmacia_refined",
}


def carregar_modulo(nome):
    spec = importlib.util.spec_from_file_location(nome, SCRIPTS_GLUE / f"{nome}.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


class Validacao:
    def __init__(self, dados, evidencias):
        self.dados = dados
        self.evidencias = evidencias
        self.criterios = []

    def criterio(self, nome, ok, detalhe):
        self.criterios.append({"criterio": nome, "resultado": "PASSA" if ok else "FALHA", "detalhe": detalhe})
        print(f"{'PASSA' if ok else 'FALHA'}  {nome}: {detalhe}", flush=True)

    def salvar(self, nome, conteudo):
        caminho = self.evidencias / nome
        caminho.write_text(json.dumps(conteudo, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return caminho


def hash_arvore(pasta, sufixo=""):
    resultado = {}
    for arquivo in sorted(pasta.rglob(f"*{sufixo}")):
        if arquivo.is_file():
            resultado[str(arquivo.relative_to(pasta))] = hashlib.sha256(arquivo.read_bytes()).hexdigest()
    return resultado


def hash_particoes(pasta):
    particoes = {}
    for arquivo, digest in hash_arvore(pasta, ".parquet").items():
        particoes.setdefault(arquivo.split("/")[0], []).append(digest)
    return {k: hashlib.sha256("".join(sorted(v)).encode()).hexdigest() for k, v in particoes.items()}


def gerar(destino, seed, data_referencia):
    if destino.exists():
        shutil.rmtree(destino)
    subprocess.run(
        [sys.executable, str(PARTE2 / "scripts" / "gerar_dados.py"), "--saida", str(destino),
         "--seed", str(seed), "--data-referencia", data_referencia],
        check=True,
    )
    return json.loads((destino / "manifesto.json").read_text(encoding="utf-8"))


def sessao_spark():
    from pyspark.sql import SparkSession

    return (
        SparkSession.builder.master("local[2]").appName("eda262-g10-validacao-local")
        .config("spark.driver.memory", "1g")
        .config("spark.sql.shuffle.partitions", "8")
        .config("spark.ui.enabled", "false")
        .config("spark.sql.session.timeZone", "UTC")
        .getOrCreate()
    )


def sem_volateis(relatorio):
    return {k: v for k, v in relatorio.items() if k not in ("job_run_id",)}


def snapshot_trusted(relatorio):
    chaves = ["linhas_na_tabela", "itens_distintos_na_tabela", "pedidos_distintos_na_tabela",
              "valor_total_itens", "linhas_por_dt"]
    return {k: relatorio[k] for k in chaves}


def renderizar(nome, inicio, fim):
    valores = {**DBS, "inicio": inicio, "fim": fim}
    return re.sub(r"\$\{(\w+)\}", lambda m: valores[m.group(1)], (SQL / f"{nome}.sql").read_text(encoding="utf-8"))


def consultar_duckdb(dados, sql_trino):
    import duckdb
    import sqlglot

    con = duckdb.connect()
    for db in DBS.values():
        con.execute(f"CREATE SCHEMA {db}")
    con.execute(
        f"CREATE VIEW {DBS['db_raw']}.itens_pedido AS SELECT * FROM read_csv("
        f"'{dados}/raw/itens_pedido/*/*.csv', header=true, all_varchar=true, hive_partitioning=true)"
    )
    con.execute(
        f"CREATE VIEW {DBS['db_trusted']}.itens_pedido AS SELECT * FROM read_parquet("
        f"'{dados}/trusted/itens_pedido/*/*.parquet', hive_partitioning=true, hive_types={{'dt': VARCHAR}})"
    )
    con.execute(
        f"CREATE VIEW {DBS['db_refined']}.receita_categoria_dia AS SELECT * FROM read_parquet("
        f"'{dados}/refined/receita_categoria_dia/*/*.parquet', hive_partitioning=true, hive_types={{'dt': VARCHAR}})"
    )
    sql_duck = sqlglot.transpile(sql_trino, read="trino", write="duckdb")[0]
    linhas = con.execute(sql_duck).fetchall()
    con.close()
    return sql_duck, [
        {"categoria": c, "receita_30d": f"{float(r):.2f}", "pedidos_30d": int(p), "ticket_medio_pedido": f"{float(t):.2f}"}
        for c, r, p, t in linhas
    ]


def bytes_parquet(pasta, colunas, inicio, fim):
    import pyarrow.parquet as pq

    total, arquivos = 0, 0
    for arquivo in sorted(pasta.rglob("*.parquet")):
        dt = arquivo.parent.name.removeprefix("dt=")
        if not (inicio <= dt <= fim):
            continue
        meta = pq.ParquetFile(arquivo).metadata
        arquivos += 1
        total += meta.serialized_size + 8
        for g in range(meta.num_row_groups):
            grupo = meta.row_group(g)
            for c in range(grupo.num_columns):
                coluna = grupo.column(c)
                if coluna.path_in_schema in colunas:
                    total += coluna.total_compressed_size
    return total, arquivos


def custo(bytes_lidos):
    cobrado = max(bytes_lidos, MINIMO_COBRADO_BYTES)
    return {
        "bytes": bytes_lidos,
        "mib": round(bytes_lidos / 1024 / 1024, 4),
        "custo_usd_sem_minimo": round(bytes_lidos / 1e12 * PRECO_ATHENA_POR_TB, 8),
        "custo_usd_cobrado_minimo_10mb": round(cobrado / 1e12 * PRECO_ATHENA_POR_TB, 8),
    }


def main():
    p = argparse.ArgumentParser(description="Valida localmente o pipeline raw -> trusted -> refined com PySpark e DuckDB.")
    p.add_argument("--dados", type=Path, default=PARTE2 / "dados")
    p.add_argument("--evidencias", type=Path, default=RAIZ / "evidencias" / "local")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--data-referencia", default="2026-11-30")
    a = p.parse_args()

    a.evidencias.mkdir(parents=True, exist_ok=True)
    v = Validacao(a.dados, a.evidencias)
    inicio_execucao = time.time()

    manifesto = gerar(a.dados, a.seed, a.data_referencia)
    copia = a.dados.parent / "dados-determinismo"
    gerar(copia, a.seed, a.data_referencia)
    iguais = hash_arvore(a.dados / "raw") == hash_arvore(copia / "raw")
    shutil.rmtree(copia)
    esperado = manifesto["esperado"]
    v.criterio("gerador determinístico", iguais,
               f"duas gerações com seed {a.seed} e data {a.data_referencia} produziram arquivos byte a byte iguais")
    resumo_raw = {k: x for k, x in manifesto["raw"].items() if k != "tamanho_por_arquivo"}
    v.salvar("01-gerador-manifesto.json", {
        "seed": a.seed, "data_referencia": a.data_referencia, "deterministico": iguais,
        "problemas_plantados": manifesto["problemas_plantados"], "raw": resumo_raw,
        "esperado": {k: x for k, x in esperado.items() if not k.startswith("trusted_apos")},
        "trusted_esperada": {k: {c: d for c, d in x.items() if c != "linhas_por_dt"}
                             for k, x in esperado.items() if k.startswith("trusted_apos")},
    })

    spec = importlib.util.spec_from_file_location("exportar_esperado", PARTE2 / "scripts" / "exportar_esperado.py")
    exportar = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(exportar)
    arquivo_esperado = PARTE2 / "verificacao" / "esperado.json"
    versionado = json.loads(arquivo_esperado.read_text(encoding="utf-8"))
    v.criterio("verificacao/esperado.json do verifica.sh = manifesto do gerador", versionado == exportar.esperado(manifesto),
               f"{arquivo_esperado.relative_to(RAIZ)} confere com o manifesto desta geração")

    trusted_job = carregar_modulo("trusted_itens_pedido")
    refined_job = carregar_modulo("refined_receita_categoria")
    spark = sessao_spark()
    spark.sparkContext.setLogLevel("ERROR")
    raw = str(a.dados / "raw" / "itens_pedido")
    trusted = a.dados / "trusted" / "itens_pedido"
    refined = a.dados / "refined" / "receita_categoria_dia"
    dia_backfill = manifesto["dias_backfill"][0]
    janela = manifesto["janela_atraso_dias"]

    execucoes = []
    for n in (1, 2):
        rel = trusted_job.executar(spark, raw, str(trusted), dias="todos", janela=janela)
        v.salvar(f"02-trusted-carga-diaria-execucao-{n}.json", rel)
        execucoes.append(rel)
    contagem = esperado["carga_diaria"]
    bate = all(execucoes[0][k] == contagem[k] for k in contagem)
    v.criterio("limpeza raw -> trusted bate com o manifesto", bate,
               f"lidas={execucoes[0]['linhas_lidas_da_raw']} descartes={execucoes[0]['descartes']} "
               f"fora_janela={execucoes[0]['fora_da_janela']} duplicatas={execucoes[0]['duplicatas_removidas']} "
               f"gravadas={execucoes[0]['linhas_gravadas_neste_run']}")
    perfil = esperado["trusted_apos_carga_diaria"]
    v.criterio("trusted após carga diária = verdade do gerador",
               execucoes[0]["linhas_na_tabela"] == perfil["linhas"]
               and execucoes[0]["linhas_por_dt"] == perfil["linhas_por_dt"]
               and execucoes[0]["valor_total_itens"] == perfil["valor_total_itens"],
               f"{execucoes[0]['linhas_na_tabela']} itens, {execucoes[0]['particoes_na_tabela']} partições, valor {execucoes[0]['valor_total_itens']}")
    v.criterio("categorias normalizadas sem separar grafias", execucoes[0]["categorias"] == sorted(
        ["medicamentos", "higiene", "dermocosmeticos", "vitaminas", "equipamentos"]),
        f"{len(execucoes[0]['categorias'])} categorias distintas: {execucoes[0]['categorias']}")
    v.criterio("datas DD/MM/AAAA convertidas, não descartadas",
               execucoes[0]["conversoes"]["data_convertida"] == manifesto["raw"]["sujeiras_por_linha"]["data_br"]
               and "data_invalida" not in execucoes[0]["descartes"],
               f"{execucoes[0]['conversoes']['data_convertida']} datas convertidas, 0 descartadas")
    v.criterio("idempotência da carga diária (2 execuções)",
               snapshot_trusted(execucoes[0]) == snapshot_trusted(execucoes[1]),
               f"execução 1 = {execucoes[0]['linhas_na_tabela']} linhas, execução 2 = {execucoes[1]['linhas_na_tabela']} linhas")

    antiprova = a.dados / "antiprova-append" / "itens_pedido"
    anti = []
    for _ in (1, 2):
        anti.append(trusted_job.executar(spark, raw, str(antiprova), dias="todos", janela=janela,
                                         modo="append", chave="item_id"))
    v.salvar("03-antiprova-modo-append.json", {
        "descricao": "mesma carga com MODO=append, executada 2 vezes em um destino separado",
        "linhas_apos_execucao_1": anti[0]["linhas_na_tabela"],
        "itens_distintos_apos_execucao_1": anti[0]["itens_distintos_na_tabela"],
        "linhas_apos_execucao_2": anti[1]["linhas_na_tabela"],
        "itens_distintos_apos_execucao_2": anti[1]["itens_distintos_na_tabela"],
    })
    shutil.rmtree(antiprova.parent)
    v.criterio("antiprova: append duplica na 2ª execução", anti[1]["linhas_na_tabela"] == 2 * anti[0]["linhas_na_tabela"],
               f"append: {anti[0]['linhas_na_tabela']} -> {anti[1]['linhas_na_tabela']} linhas")

    antes_backfill = hash_particoes(trusted)
    backfills = []
    for n in (1, 2):
        rel = trusted_job.executar(spark, raw, str(trusted), dias=dia_backfill, janela=janela)
        v.salvar(f"04-trusted-backfill-{dia_backfill}-execucao-{n}.json", rel)
        backfills.append(rel)
    depois_backfill = hash_particoes(trusted)
    alvo = f"dt={dia_backfill}"
    intocadas = [k for k in antes_backfill if k != alvo and antes_backfill[k] == depois_backfill.get(k)]
    perfil_final = esperado["trusted_apos_backfill"]
    recuperadas = backfills[0]["linhas_por_dt"][dia_backfill] - execucoes[1]["linhas_por_dt"][dia_backfill]
    v.salvar("05-backfill-particoes.json", {
        "particao_reprocessada": alvo,
        "linhas_antes": execucoes[1]["linhas_por_dt"][dia_backfill],
        "linhas_depois": backfills[0]["linhas_por_dt"][dia_backfill],
        "linhas_recuperadas_fora_da_janela": recuperadas,
        "particoes_com_arquivos_identicos_sha256": len(intocadas),
        "particoes_total": len(depois_backfill),
        "hash_alvo_antes": antes_backfill.get(alvo),
        "hash_alvo_depois": depois_backfill.get(alvo),
    })
    v.criterio("backfill recupera a partição sem tocar as demais",
               backfills[0]["linhas_por_dt"][dia_backfill] == perfil_final["linhas_por_dt"][dia_backfill]
               and len(intocadas) == len(antes_backfill) - 1,
               f"{alvo}: {execucoes[1]['linhas_por_dt'][dia_backfill]} -> {backfills[0]['linhas_por_dt'][dia_backfill]} "
               f"(+{recuperadas}); {len(intocadas)} de {len(antes_backfill) - 1} outras partições com sha256 idêntico")
    v.criterio("backfill idempotente (2 execuções)",
               snapshot_trusted(backfills[0]) == snapshot_trusted(backfills[1])
               and backfills[1]["linhas_na_tabela"] == perfil_final["linhas"],
               f"{backfills[0]['linhas_na_tabela']} = {backfills[1]['linhas_na_tabela']} linhas; esperado {perfil_final['linhas']}")
    v.criterio("cancelados medidos", backfills[1]["pedidos_cancelados"] == perfil_final["pedidos_cancelados"],
               f"{backfills[1]['pedidos_cancelados']} pedidos cancelados ({backfills[1]['pct_pedidos_cancelados']}%), "
               f"{backfills[1]['itens_cancelados']} itens ({backfills[1]['pct_itens_cancelados']}%)")

    refinados = []
    for n in (1, 2):
        rel = refined_job.executar(spark, str(trusted), str(refined), dias="todos", data_referencia=a.data_referencia)
        v.salvar(f"06-refined-execucao-{n}.json", rel)
        refinados.append(rel)
    v.criterio("idempotência da refined (2 execuções)",
               sem_volateis(refinados[0]) == sem_volateis(refinados[1]),
               f"{refinados[0]['linhas_na_tabela']} linhas (dt x categoria) nas duas execuções")
    v.criterio("resposta da refined (Spark) = verdade do gerador",
               refinados[1]["resposta"] == esperado["resposta_final"],
               "; ".join(f"{x['categoria']} R$ {x['receita_30d']} / {x['pedidos_30d']} pedidos = {x['ticket_medio_pedido']}"
                         for x in refinados[1]["resposta"]["linhas"]))
    spark.stop()

    inicio, fim = esperado["resposta_final"]["periodo"]
    consultas = {}
    for nome in ("pergunta_refined", "pergunta_trusted", "pergunta_raw"):
        sql = renderizar(nome, inicio, fim)
        sql_duck, linhas = consultar_duckdb(a.dados, sql)
        consultas[nome] = {"sql_athena": sql, "sql_duckdb_transpilado": sql_duck, "resultado": linhas,
                           "igual_ao_esperado": linhas == esperado["resposta_final"]["linhas"]}
        v.criterio(f"SQL oficial {nome}.sql responde certo (DuckDB)", consultas[nome]["igual_ao_esperado"],
                   f"{len(linhas)} categorias, top = {linhas[0]['categoria'] if linhas else '-'}")
    v.salvar("07-consultas-sql.json", consultas)

    raw_bytes = sum(manifesto["raw"]["tamanho_por_arquivo"].values())
    trusted_bytes, trusted_arquivos = bytes_parquet(trusted, {"categoria", "valor_item", "pedido_id", "status_pagamento"}, inicio, fim)
    refined_bytes, refined_arquivos = bytes_parquet(refined, {"categoria", "receita", "pedidos"}, inicio, fim)
    trusted_total = sum(f.stat().st_size for f in trusted.rglob("*.parquet"))
    refined_total = sum(f.stat().st_size for f in refined.rglob("*.parquet"))
    estimativa = {
        "metodo": "raw = bytes de todos os CSV (sem colunar, sem poda por data do pedido); parquet = rodapé + column chunks das colunas lidas nas 30 partições do período",
        "periodo": [inicio, fim],
        "armazenamento": {
            "raw_csv_bytes": raw_bytes, "trusted_parquet_bytes": trusted_total, "refined_parquet_bytes": refined_total,
            "compressao_trusted_vs_raw": round(raw_bytes / trusted_total, 2),
        },
        "consulta_raw": {**custo(raw_bytes), "arquivos": manifesto["raw"]["arquivos"]},
        "consulta_trusted": {**custo(trusted_bytes), "arquivos": trusted_arquivos},
        "consulta_refined": {**custo(refined_bytes), "arquivos": refined_arquivos},
        "reducao_raw_para_trusted": round(raw_bytes / trusted_bytes, 1),
        "reducao_raw_para_refined": round(raw_bytes / refined_bytes, 1),
    }
    v.salvar("08-custo-estimado-local.json", estimativa)
    v.criterio("bytes estimados: refined < trusted < raw", refined_bytes < trusted_bytes < raw_bytes,
               f"raw {raw_bytes} B, trusted {trusted_bytes} B, refined {refined_bytes} B")

    falhas = [c for c in v.criterios if c["resultado"] == "FALHA"]
    linhas_md = [
        "# Validação local (sem AWS)", "",
        f"Gerado por `parte-2/local/validar_local.py` (PySpark {__import__('pyspark').__version__}, mesmo Spark do Glue 4.0; DuckDB para o SQL do Athena).",
        f"Data de referência fixa: `{a.data_referencia}`. Seed: `{a.seed}`. Duração: {round(time.time() - inicio_execucao)} s.", "",
        "| Resultado | Critério | Detalhe |", "|---|---|---|",
    ]
    linhas_md += [f"| {c['resultado']} | {c['criterio']} | {c['detalhe'].replace('|', '/')} |" for c in v.criterios]
    linhas_md += ["", f"**{len(v.criterios) - len(falhas)} PASSA / {len(falhas)} FALHA**", ""]
    (a.evidencias / "00-resumo-validacao-local.md").write_text("\n".join(linhas_md), encoding="utf-8")
    print(f"\n{len(v.criterios) - len(falhas)} PASSA / {len(falhas)} FALHA")
    return 1 if falhas else 0


if __name__ == "__main__":
    os.environ.setdefault("PYSPARK_PYTHON", sys.executable)
    sys.exit(main())
