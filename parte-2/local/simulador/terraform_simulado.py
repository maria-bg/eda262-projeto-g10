import hashlib
import json
import re
import sys
from pathlib import Path

from aws_simulado import CONTA, PARTE2, REGIAO, S3, TAGS, carregar, salvar

SQL = PARTE2 / "sql"


def estado_dir(estado, d):
    chave = hashlib.md5(str(Path(d).resolve()).encode()).hexdigest()
    return estado["terraform"].setdefault(chave, {"workspace": "default", "saidas": {}})


def ler_hcl(arquivo):
    valores = {}
    if Path(arquivo).exists():
        for linha in Path(arquivo).read_text().splitlines():
            m = re.match(r'\s*(\w+)\s*=\s*"?([^"]*)"?', linha)
            if m:
                valores[m.group(1)] = m.group(2)
    return valores


def criar_bucket(estado, nome):
    estado["buckets"][nome] = {"tags": dict(TAGS)}
    (S3 / nome).mkdir(parents=True, exist_ok=True)


def apagar_bucket(estado, nome):
    estado["buckets"].pop(nome, None)
    alvo = S3 / nome
    if alvo.exists():
        import shutil
        shutil.rmtree(alvo)


def bootstrap_apply(estado, d, sufixo):
    bucket = f"eda262-g10-terraform-state{sufixo}"
    criar_bucket(estado, bucket)
    estado["dynamodb"]["eda262-g10-terraform-locks"] = {}
    return {"state_bucket": bucket, "lock_table": "eda262-g10-terraform-locks", "region": REGIAO}


def renderizar(nome, valores):
    return re.sub(r"\$\{(\w+)\}", lambda m: valores[m.group(1)], (SQL / f"{nome}.sql").read_text())


def stack_apply(estado, d, ws):
    sufixo = ler_hcl(Path(d) / "conta.auto.tfvars").get("sufixo_bucket", "")
    amb = "" if ws == "prod" else f"-{ws}"
    amb_ = amb.replace("-", "_")
    nome = lambda r: f"eda262-g10-{r}{amb}"
    buckets = {c: f"{nome(c2)}{sufixo}" for c, c2 in [("raw", "lake-raw"), ("trusted", "lake-trusted"), ("refined", "lake-refined"),
                                                         ("artefatos", "artefatos"), ("athena_results", "athena-results")]}
    for b in buckets.values():
        criar_bucket(estado, b)
    dbs = {c: f"eda262_g10_farmacia_{c}{amb_}" for c in ("raw", "trusted", "refined")}
    for c, db in dbs.items():
        estado["glue_db"][db] = {"Name": db, "LocationUri": f"s3://{buckets[c]}/"}
    projecao = {"projection.enabled": "true", "projection.dt.type": "date"}
    parquet = "org.apache.hadoop.hive.ql.io.parquet.serde.ParquetHiveSerDe"
    col = lambda n, t="string": {"Name": n, "Type": t, "Comment": f"comentário de {n}"}
    estado["glue_tabelas"][f"{dbs['raw']}.itens_pedido"] = {
        "Name": "itens_pedido", "camada": "raw", "bucket": buckets["raw"], "prefixo": "itens_pedido",
        "Description": "Itens de pedido como o export mandou.", "Parameters": dict(projecao, classification="csv"),
        "PartitionKeys": [col("dt")],
        "StorageDescriptor": {"SerdeInfo": {"SerializationLibrary": "org.apache.hadoop.hive.serde2.OpenCSVSerde"},
                              "Columns": [col(c) for c in ["pedido_id", "item_id", "produto_nome", "categoria", "quantidade",
                                                           "preco_unitario", "data_pedido", "status_pagamento", "cliente_id"]]}}
    estado["glue_tabelas"][f"{dbs['trusted']}.itens_pedido"] = {
        "Name": "itens_pedido", "camada": "trusted", "bucket": buckets["trusted"], "prefixo": "itens_pedido",
        "Description": "Uma linha por item.", "Parameters": dict(projecao, classification="parquet"),
        "PartitionKeys": [col("dt")],
        "StorageDescriptor": {"SerdeInfo": {"SerializationLibrary": parquet},
                              "Columns": [col(c) for c in ["pedido_id", "item_id", "produto_nome", "categoria", "quantidade",
                                                           "preco_unitario", "valor_item", "data_pedido", "status_pagamento",
                                                           "cliente_id", "dt_chegada"]]}}
    estado["glue_tabelas"][f"{dbs['refined']}.receita_categoria_dia"] = {
        "Name": "receita_categoria_dia", "camada": "refined", "bucket": buckets["refined"], "prefixo": "receita_categoria_dia",
        "Description": "Receita sem cancelados e pedidos distintos por categoria e dia do pedido, sem identificador de cliente.",
        "Parameters": dict(projecao, classification="parquet", dono="Engenharia de Dados do Grupo 10", grao="categoria x dia",
                           atualizacao="a cada job refined", data_referencia="2026-11-30"),
        "PartitionKeys": [col("dt")],
        "StorageDescriptor": {"SerdeInfo": {"SerializationLibrary": parquet},
                              "Columns": [col(c) for c in ["categoria", "receita", "pedidos", "itens", "unidades",
                                                           "pedidos_cancelados", "receita_cancelada"]]}}
    comum = {"--BUCKET_ARTEFATOS": buckets["artefatos"], "--DIAS": "todos"}
    estado["glue_jobs"][nome("job-trusted")] = {"Name": nome("job-trusted"), "DefaultArguments": dict(
        comum, **{"--BUCKET_RAW": buckets["raw"], "--BUCKET_TRUSTED": buckets["trusted"], "--JANELA": "3",
                  "--MODO": "sobrescrever", "--CHAVE": "item_id"})}
    estado["glue_jobs"][nome("job-refined")] = {"Name": nome("job-refined"), "DefaultArguments": dict(
        comum, **{"--BUCKET_TRUSTED": buckets["trusted"], "--BUCKET_REFINED": buckets["refined"],
                  "--DATA_REFERENCIA": "2026-11-30"})}
    tetos = {"engenharia": 1073741824, "analista": 104857600, "negocio": 10485760}
    for p, teto in tetos.items():
        estado["workgroups"][nome(f"wg-{p}")] = {"perfil": p, "teto": teto}
    papeis = [nome("glue-job"), nome("lakeformation")] + [nome(p) for p in tetos]
    politicas = [nome(f"consumo-{p}") for p in tetos]
    for r in papeis:
        estado["papeis"][r] = {}
    for p in politicas:
        estado["politicas"][p] = {}
    estado["lf_recursos"] = [f"arn:aws:s3:::{buckets[c]}" for c in ("raw", "trusted", "refined")]
    valores = {"db_raw": dbs["raw"], "db_trusted": dbs["trusted"], "db_refined": dbs["refined"],
               "inicio": "2026-11-01", "fim": "2026-11-30"}
    saidas = {
        "workspace": ws, "regiao": REGIAO, "data_referencia": "2026-11-30", "periodo_inicio": "2026-11-01",
        "periodo_fim": "2026-11-30", "janela_atraso_dias": 3, "meta_bytes_refined": 131072, "meta_bytes_trusted": 3145728,
        **{f"bucket_{k}": v for k, v in buckets.items()},
        **{f"database_{k}": v for k, v in dbs.items()},
        "tabela_raw": "itens_pedido", "tabela_trusted": "itens_pedido", "tabela_refined": "receita_categoria_dia",
        "job_trusted": nome("job-trusted"), "job_refined": nome("job-refined"),
        **{f"workgroup_{p}": nome(f"wg-{p}") for p in tetos},
        **{f"papel_{p}": f"arn:aws:iam::{CONTA}:role/{nome(p)}" for p in tetos},
        "nomes_iam": {"papeis": papeis, "politicas": politicas},
        "colunas_ocultas_analista": ["cliente_id"],
        "consultas_athena": {n: renderizar(n, valores) for n in ("pergunta_refined", "pergunta_trusted", "pergunta_raw")},
    }
    return saidas, buckets


def stack_destroy(estado, saidas):
    for k, v in saidas.items():
        if k.startswith("bucket_"):
            apagar_bucket(estado, v)
    for k in [k for k in estado["glue_db"] if k.startswith("eda262_g10_")]:
        estado["glue_db"].pop(k)
    estado["glue_tabelas"] = {}
    estado["glue_jobs"] = {}
    estado["workgroups"] = {}
    estado["papeis"] = {}
    estado["politicas"] = {}
    estado["lf_recursos"] = []


def terraform(args):
    d = "."
    if args and args[0].startswith("-chdir="):
        d = args[0].split("=", 1)[1]
        args = args[1:]
    cmd = args[0] if args else ""
    estado = carregar()
    tf = estado_dir(estado, d)
    eh_bootstrap = Path(d).resolve().name == "bootstrap"
    if cmd == "version":
        print("Terraform v1.simulado")
    elif cmd == "init":
        cfg = [a.split("=", 1)[1] for a in args if a.startswith("-backend-config=")]
        if cfg:
            valores = ler_hcl(Path(d) / cfg[0])
            arq = Path(d) / ".terraform" / "terraform.tfstate"
            arq.parent.mkdir(parents=True, exist_ok=True)
            arq.write_text(json.dumps({"backend": {"type": "s3", "config": valores}}))
            tf["backend"] = valores
        print("Terraform has been successfully initialized!")
    elif cmd == "workspace":
        if args[1] == "show":
            print(tf["workspace"])
        else:
            tf["workspace"] = args[-1]
            print(f'Switched to workspace "{args[-1]}".')
    elif cmd == "plan":
        print("Plan: simulado")
    elif cmd == "apply":
        ws = tf["workspace"]
        if eh_bootstrap:
            sufixo = next((a.split("=", 1)[1] for a in args if a.startswith("sufixo_bucket=")), "")
            tf["saidas"][ws] = bootstrap_apply(estado, d, sufixo)
        else:
            if ws == "default":
                print("Error: Module output value precondition failed", file=sys.stderr)
                return 1
            tf["saidas"][ws], _ = stack_apply(estado, d, ws)
            b = tf["backend"]
            alvo = S3 / b["bucket"] / f"env:/{ws}/{b['key']}"
            alvo.parent.mkdir(parents=True, exist_ok=True)
            alvo.write_text("{}")
        print("Apply complete! Resources: simulado added, 0 changed, 0 destroyed.")
    elif cmd == "destroy":
        ws = tf["workspace"]
        saidas = tf["saidas"].pop(ws, {})
        if eh_bootstrap:
            apagar_bucket(estado, saidas.get("state_bucket", ""))
            estado["dynamodb"].pop("eda262-g10-terraform-locks", None)
        else:
            stack_destroy(estado, saidas)
        print("Destroy complete! Resources: simulado destroyed.")
    elif cmd == "output":
        saidas = tf["saidas"].get(tf["workspace"], {})
        if "-json" in args:
            nomes = [a for a in args[1:] if not a.startswith("-")]
            if nomes:
                print(json.dumps(saidas.get(nomes[0])))
            else:
                print(json.dumps({k: {"value": v} for k, v in saidas.items()}))
        else:
            nome = [a for a in args[1:] if not a.startswith("-")][0]
            if nome not in saidas:
                print(f"Error: Output \"{nome}\" not found", file=sys.stderr)
                return 1
            v = saidas[nome]
            print(v if isinstance(v, str) else json.dumps(v), end="")
    elif cmd == "state":
        for k in sorted(tf["saidas"].get(tf["workspace"], {})):
            print(f"module.lake_farmacia.simulado.{k}")
    salvar(estado)
    return 0
