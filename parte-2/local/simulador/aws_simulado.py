import datetime as dt
import hashlib
import importlib.util
import json
import os
import re
import shutil
import sys
import time
from decimal import Decimal
from pathlib import Path

ESTADO_DIR = Path(os.environ["SIMULADOR_ESTADO"])
PARTE2 = Path(os.environ["SIMULADOR_PARTE2"])
S3 = ESTADO_DIR / "s3"
ARQ_ESTADO = ESTADO_DIR / "estado.json"
CONTA = "123456789012"
REGIAO = "us-east-1"
TAGS = {"turma": "eda262", "grupo": "g10", "projeto": "engenharia-de-dados"}


class ErroAws(Exception):
    def __init__(self, codigo, operacao, mensagem):
        super().__init__(f"An error occurred ({codigo}) when calling the {operacao} operation: {mensagem}")


def carregar():
    if ARQ_ESTADO.exists():
        return json.loads(ARQ_ESTADO.read_text())
    return {"buckets": {}, "glue_db": {}, "glue_tabelas": {}, "glue_jobs": {}, "runs": {}, "workgroups": {},
            "consultas": {}, "papeis": {}, "politicas": {}, "lf_recursos": [], "lf_admins": [], "dynamodb": {},
            "terraform": {}, "seq": 0}


def salvar(estado):
    ARQ_ESTADO.write_text(json.dumps(estado, indent=1, default=str))


def proximo_id(estado, prefixo):
    estado["seq"] += 1
    return f"{prefixo}{estado['seq']:06d}"


def perfil_atual():
    chave = os.environ.get("AWS_ACCESS_KEY_ID", "")
    return chave.removeprefix("ASIASIM").lower() if chave.startswith("ASIASIM") else None


def opcoes(args):
    pos, opt, i = [], {}, 0
    while i < len(args):
        a = args[i]
        if a.startswith("--"):
            if "=" in a:
                k, v = a[2:].split("=", 1)
                opt[k] = v
            elif i + 1 < len(args) and not args[i + 1].startswith("--"):
                opt[a[2:]] = args[i + 1]
                i += 1
            else:
                opt[a[2:]] = True
        else:
            pos.append(a)
        i += 1
    return pos, opt


def texto(valor):
    if valor is None:
        return "None"
    if isinstance(valor, bool):
        return "True" if valor else "False"
    if isinstance(valor, list):
        if all(isinstance(x, list) for x in valor) and valor:
            return "\n".join("\t".join(texto(y) for y in x) for x in valor)
        if any(isinstance(x, dict) for x in valor):
            return "\n".join(texto(x) for x in valor)
        return "\t".join(texto(x) for x in valor)
    if isinstance(valor, dict):
        return "\t".join(texto(v) for v in valor.values())
    return str(valor)


def emitir(resposta, opt):
    import jmespath

    if resposta is None:
        return
    if "query" in opt:
        resposta = jmespath.search(opt["query"], resposta)
    if opt.get("output") == "text":
        saida = texto(resposta)
        if saida != "":
            print(saida)
    else:
        print(json.dumps(resposta, indent=4, default=str, ensure_ascii=False))


def caminho_s3(url):
    m = re.match(r"s3://([^/]+)/?(.*)", url)
    return m.group(1), m.group(2)


def bucket_dir(estado, bucket, operacao="HeadBucket"):
    if bucket not in estado["buckets"]:
        raise ErroAws("404" if operacao == "HeadBucket" else "NoSuchBucket", operacao, "Not Found")
    return S3 / bucket


def negar_s3_para_papel(bucket, operacao):
    perfil = perfil_atual()
    if perfil and not bucket.endswith("athena-results"):
        raise ErroAws("AccessDenied", operacao, f"papel {perfil} sem permissão IAM no bucket {bucket}")


def objetos(estado, bucket, prefixo=""):
    raiz = bucket_dir(estado, bucket, "ListObjectsV2")
    lista = []
    for f in sorted(raiz.rglob("*")):
        if f.is_file():
            chave = str(f.relative_to(raiz))
            if chave.startswith(prefixo):
                st = f.stat()
                lista.append({
                    "Key": chave, "Size": st.st_size,
                    "ETag": '"' + hashlib.md5(f.read_bytes()).hexdigest() + '"',
                    "LastModified": dt.datetime.fromtimestamp(st.st_mtime, dt.timezone.utc).isoformat(timespec="microseconds"),
                })
    return lista


def s3_alto_nivel(estado, args):
    pos, opt = opcoes(args)
    cmd = pos[0]
    if cmd == "cp":
        origem, destino = pos[1], pos[2]
        if origem.startswith("s3://"):
            b, k = caminho_s3(origem)
            negar_s3_para_papel(b, "GetObject")
            f = bucket_dir(estado, b, "GetObject") / k
            if not f.exists():
                raise ErroAws("404", "HeadObject", "Key not found")
            if destino == "-":
                sys.stdout.write(f.read_text())
            else:
                shutil.copy(f, destino)
        else:
            b, k = caminho_s3(destino)
            alvo = bucket_dir(estado, b, "PutObject") / k
            alvo.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(origem, alvo)
    elif cmd == "sync":
        b, k = caminho_s3(pos[2])
        base = bucket_dir(estado, b, "PutObject") / k
        for f in Path(pos[1]).rglob("*"):
            if f.is_file():
                alvo = base / f.relative_to(pos[1])
                alvo.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(f, alvo)
    elif cmd == "rm":
        b, k = caminho_s3(pos[1])
        alvo = bucket_dir(estado, b, "DeleteObject") / k
        if alvo.is_dir():
            shutil.rmtree(alvo)
        elif alvo.exists():
            alvo.unlink()
    elif cmd == "ls":
        b, k = caminho_s3(pos[1])
        negar_s3_para_papel(b, "ListObjectsV2")
        lista = objetos(estado, b, k)
        if "recursive" in opt:
            for o in lista:
                print(f"{o['LastModified'][:19].replace('T', ' ')} {o['Size']:>10} {o['Key']}")
            if "summarize" in opt:
                print(f"\nTotal Objects: {len(lista)}\n   Total Size: {sum(o['Size'] for o in lista)}")
        else:
            vistos = set()
            for o in lista:
                resto = o["Key"][len(k):]
                if "/" in resto:
                    p = resto.split("/")[0] + "/"
                    if p not in vistos:
                        vistos.add(p)
                        print(f"                           PRE {p}")
                else:
                    print(f"{o['LastModified'][:19].replace('T', ' ')} {o['Size']:>10} {resto}")
    else:
        raise ErroAws("Simulador", f"s3 {cmd}", "comando não simulado")


def s3api(estado, op, opt):
    if op == "head-bucket":
        bucket_dir(estado, opt["bucket"])
        return None
    if op == "get-bucket-tagging":
        b = estado["buckets"].get(opt["bucket"])
        if b is None:
            raise ErroAws("NoSuchBucket", "GetBucketTagging", "not found")
        return {"TagSet": [{"Key": k, "Value": v} for k, v in b["tags"].items()]}
    if op == "list-objects-v2":
        negar_s3_para_papel(opt["bucket"], "ListObjectsV2")
        lista = objetos(estado, opt["bucket"], opt.get("prefix", ""))
        return {"Contents": lista, "KeyCount": len(lista)} if lista else {"KeyCount": 0}
    if op == "head-object":
        f = bucket_dir(estado, opt["bucket"], "HeadObject") / opt["key"]
        if not f.exists():
            raise ErroAws("404", "HeadObject", "Not Found")
        return {"ContentLength": f.stat().st_size}
    if op == "list-buckets":
        return {"Buckets": [{"Name": b} for b in sorted(estado["buckets"])]}
    raise ErroAws("Simulador", op, "não simulado")


def glue(estado, op, opt):
    if op == "get-database":
        if opt["name"] not in estado["glue_db"]:
            raise ErroAws("EntityNotFoundException", "GetDatabase", "Database not found")
        return {"Database": estado["glue_db"][opt["name"]]}
    if op == "get-databases":
        return {"DatabaseList": list(estado["glue_db"].values())}
    if op == "update-database":
        entrada = json.loads(opt["database-input"])
        estado["glue_db"][opt["name"]].update(entrada)
        return None
    if op == "get-table":
        chave = f"{opt['database-name']}.{opt['name']}"
        if chave not in estado["glue_tabelas"]:
            raise ErroAws("EntityNotFoundException", "GetTable", "Table not found")
        return {"Table": estado["glue_tabelas"][chave]}
    if op == "get-tags":
        arn = opt["resource-arn"]
        nome = arn.rsplit("/", 1)[-1]
        if (":database/" in arn and nome in estado["glue_db"]) or (":job/" in arn and nome in estado["glue_jobs"]):
            return {"Tags": dict(TAGS, ambiente="prod", cenario="farmacia-online")}
        raise ErroAws("EntityNotFoundException", "GetTags", "not found")
    if op == "list-crawlers":
        return {"CrawlerNames": []}
    if op == "list-jobs":
        return {"JobNames": sorted(estado["glue_jobs"])}
    if op == "get-job":
        if opt["job-name"] not in estado["glue_jobs"]:
            raise ErroAws("EntityNotFoundException", "GetJob", "not found")
        return {"Job": estado["glue_jobs"][opt["job-name"]]}
    if op == "start-job-run":
        job = estado["glue_jobs"].get(opt["job-name"])
        if job is None:
            raise ErroAws("EntityNotFoundException", "StartJobRun", "job not found")
        argumentos = dict(job["DefaultArguments"])
        argumentos.update(json.loads(opt.get("arguments", "{}")))
        run_id = "jr_" + hashlib.sha256(proximo_id(estado, "run").encode()).hexdigest()[:40]
        salvar(estado)
        erro = executar_job(job["Name"], argumentos, run_id)
        estado = carregar()
        estado["runs"][run_id] = {"JobRunState": "FAILED" if erro else "SUCCEEDED", "ErrorMessage": erro}
        salvar(estado)
        return {"JobRunId": run_id}
    if op == "get-job-run":
        return {"JobRun": estado["runs"][opt["run-id"]]}
    raise ErroAws("Simulador", op, "não simulado")


def carregar_job(arquivo):
    spec = importlib.util.spec_from_file_location(arquivo, PARTE2 / "terraform" / "scripts" / f"{arquivo}.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def executar_job(nome, a, run_id):
    stdout_original = os.dup(1)
    os.dup2(2, 1)
    try:
        return executar_job_spark(nome, a, run_id)
    finally:
        sys.stdout.flush()
        os.dup2(stdout_original, 1)
        os.close(stdout_original)


def executar_job_spark(nome, a, run_id):
    from pyspark.sql import SparkSession

    spark = (SparkSession.builder.master("local[2]").config("spark.driver.memory", "1g")
             .config("spark.ui.enabled", "false").config("spark.sql.shuffle.partitions", "8").getOrCreate())
    spark.sparkContext.setLogLevel("ERROR")
    try:
        if nome.endswith("job-trusted"):
            rel = carregar_job("trusted_itens_pedido").executar(
                spark, str(S3 / a["--BUCKET_RAW"] / "itens_pedido"), str(S3 / a["--BUCKET_TRUSTED"] / "itens_pedido"),
                dias=a["--DIAS"], janela=int(a["--JANELA"]), modo=a["--MODO"], chave=a["--CHAVE"])
            camada = "trusted"
        else:
            rel = carregar_job("refined_receita_categoria").executar(
                spark, str(S3 / a["--BUCKET_TRUSTED"] / "itens_pedido"), str(S3 / a["--BUCKET_REFINED"] / "receita_categoria_dia"),
                dias=a["--DIAS"], data_referencia=a["--DATA_REFERENCIA"])
            camada = "refined"
    except Exception as e:
        return str(e)[:500]
    finally:
        spark.stop()
    rel["job_run_id"] = run_id
    for chave in (f"relatorios/{camada}/{rel['carga']}/{run_id}.json", f"relatorios/{camada}/ultimo-{rel['carga']}.json",
                  f"relatorios/{camada}/ultimo.json"):
        alvo = S3 / a["--BUCKET_ARTEFATOS"] / chave
        alvo.parent.mkdir(parents=True, exist_ok=True)
        alvo.write_text(json.dumps(rel, indent=2, ensure_ascii=False))
        time.sleep(0.01)
    if rel.get("ok") is False:
        return "conferência da trusted falhou"
    return None


PERMISSOES = {
    "engenharia": {"raw": "tudo", "trusted": "tudo", "refined": "tudo"},
    "analista": {"trusted": "sem_cliente_id", "refined": "tudo"},
    "negocio": {"refined": "tudo"},
}


def athena_executar(estado, wg, sql):
    import duckdb
    import sqlglot
    from sqlglot import exp

    perfil = perfil_atual()
    if perfil and estado["workgroups"].get(wg, {}).get("perfil") != perfil:
        raise ErroAws("AccessDeniedException", "StartQueryExecution", f"{perfil} não pode usar o workgroup {wg}")
    if wg not in estado["workgroups"]:
        raise ErroAws("InvalidRequestException", "StartQueryExecution", "WorkGroup is not found")
    qid = proximo_id(estado, "q-")
    reg = {"Query": sql, "WorkGroup": wg, "State": "SUCCEEDED", "Reason": None, "Bytes": 0, "Linhas": []}
    try:
        arvore = sqlglot.parse_one(sql, read="trino")
        tabelas = {(t.db, t.name) for t in arvore.find_all(exp.Table) if t.db}
        colunas = {c.name for c in arvore.find_all(exp.Column)}
        estrela = any(True for _ in arvore.find_all(exp.Star)) and not re.search(r"count\(\s*\*\s*\)", sql, re.I)
        con = duckdb.connect()
        total_bytes = 0
        for db, nome in tabelas:
            info = estado["glue_tabelas"].get(f"{db}.{nome}")
            if info is None:
                raise PermissionError(f"Table {db}.{nome} does not exist")
            camada = info["camada"]
            regra = PERMISSOES.get(perfil, {"raw": "tudo", "trusted": "tudo", "refined": "tudo"}).get(camada) if perfil else "tudo"
            if regra is None:
                raise PermissionError(f"Insufficient Lake Formation permission(s) on {nome} (Database name: {db})")
            if regra == "sem_cliente_id" and ("cliente_id" in colunas or estrela):
                raise PermissionError("COLUMN_NOT_FOUND: Column 'cliente_id' cannot be resolved or requester is not authorized to access requested resources")
            con.execute(f"CREATE SCHEMA IF NOT EXISTS {db}")
            base = S3 / info["bucket"] / info["prefixo"]
            if camada == "raw":
                con.execute(f"CREATE VIEW {db}.{nome} AS SELECT * FROM read_csv('{base}/*/*.csv', header=true, all_varchar=true, hive_partitioning=true)")
            else:
                con.execute(f"CREATE VIEW {db}.{nome} AS SELECT * FROM read_parquet('{base}/*/*.parquet', hive_partitioning=true, hive_types={{'dt': VARCHAR}})")
            total_bytes += bytes_lidos(base, camada, colunas, sql)
        limite = estado["workgroups"][wg]["teto"]
        if total_bytes > limite:
            raise PermissionError("Bytes scanned limit was exceeded")
        cursor = con.execute(sqlglot.transpile(sql, read="trino", write="duckdb")[0])
        cabecalho = [d[0] for d in cursor.description]
        reg["Linhas"] = [cabecalho] + [[None if v is None else formatar(v) for v in linha] for linha in cursor.fetchall()]
        reg["Bytes"] = total_bytes
    except PermissionError as e:
        reg.update(State="FAILED", Reason=str(e))
    estado["consultas"][qid] = reg
    return qid


def formatar(v):
    if isinstance(v, Decimal):
        return str(v)
    if isinstance(v, float):
        return repr(v)
    return str(v)


def bytes_lidos(base, camada, colunas, sql):
    import pyarrow.parquet as pq

    igual = set(re.findall(r"dt\s*=\s*'(\d{4}-\d{2}-\d{2})'", sql))
    entre = re.findall(r"dt\s+BETWEEN\s+'(\d{4}-\d{2}-\d{2})'\s+AND\s+'(\d{4}-\d{2}-\d{2})'", sql, re.I)

    def entra(dia):
        if igual and dia not in igual:
            return False
        return all(a <= dia <= b for a, b in entre)

    total = 0
    for f in base.rglob("*"):
        if not f.is_file() or f.name.startswith(("_", ".")) or not entra(f.parent.name.removeprefix("dt=")):
            continue
        if camada == "raw":
            total += f.stat().st_size
            continue
        meta = pq.ParquetFile(f).metadata
        total += meta.serialized_size + 8
        for g in range(meta.num_row_groups):
            for c in range(meta.row_group(g).num_columns):
                coluna = meta.row_group(g).column(c)
                if coluna.path_in_schema in colunas:
                    total += coluna.total_compressed_size
    return total


def athena(estado, op, opt):
    if op == "start-query-execution":
        return {"QueryExecutionId": athena_executar(estado, opt["work-group"], opt["query-string"])}
    if op == "get-query-execution":
        r = estado["consultas"][opt["query-execution-id"]]
        return {"QueryExecution": {
            "QueryExecutionId": opt["query-execution-id"], "Query": r["Query"], "WorkGroup": r["WorkGroup"],
            "Status": {"State": r["State"], **({"StateChangeReason": r["Reason"]} if r["Reason"] else {})},
            "Statistics": {"DataScannedInBytes": r["Bytes"], "EngineExecutionTimeInMillis": 321, "TotalExecutionTimeInMillis": 456},
        }}
    if op == "get-query-results":
        r = estado["consultas"][opt["query-execution-id"]]
        return {"ResultSet": {"Rows": [{"Data": [{} if v is None else {"VarCharValue": v} for v in linha]} for linha in r["Linhas"]]}}
    if op == "get-work-group":
        w = estado["workgroups"].get(opt["work-group"])
        if w is None:
            raise ErroAws("InvalidRequestException", "GetWorkGroup", "not found")
        return {"WorkGroup": {"Name": opt["work-group"], "Configuration": {
            "BytesScannedCutoffPerQuery": w["teto"], "EnforceWorkGroupConfiguration": True}}}
    if op == "list-work-groups":
        return {"WorkGroups": [{"Name": n} for n in sorted(estado["workgroups"])]}
    if op == "list-tags-for-resource":
        nome = opt["resource-arn"].rsplit("/", 1)[-1]
        if nome not in estado["workgroups"]:
            raise ErroAws("InvalidRequestException", "ListTagsForResource", "not found")
        return {"Tags": [{"Key": k, "Value": v} for k, v in TAGS.items()]}
    raise ErroAws("Simulador", op, "não simulado")


def iam(estado, op, opt):
    if op == "get-role":
        if opt["role-name"] not in estado["papeis"]:
            raise ErroAws("NoSuchEntity", "GetRole", "not found")
        return {"Role": {"Arn": f"arn:aws:iam::{CONTA}:role/{opt['role-name']}"}}
    if op == "list-role-tags":
        if opt["role-name"] not in estado["papeis"]:
            raise ErroAws("NoSuchEntity", "ListRoleTags", "not found")
        return {"Tags": [{"Key": k, "Value": v} for k, v in TAGS.items()]}
    if op == "list-policy-tags":
        if opt["policy-arn"].rsplit("/", 1)[-1] not in estado["politicas"]:
            raise ErroAws("NoSuchEntity", "ListPolicyTags", "not found")
        return {"Tags": [{"Key": k, "Value": v} for k, v in TAGS.items()]}
    if op == "list-roles":
        return {"Roles": [{"RoleName": r} for r in sorted(estado["papeis"])]}
    if op == "list-policies":
        return {"Policies": [{"PolicyName": p} for p in sorted(estado["politicas"])]}
    raise ErroAws("Simulador", op, "não simulado")


def lakeformation(estado, op, opt):
    if op == "get-data-lake-settings":
        return {"DataLakeSettings": {"DataLakeAdmins": [{"DataLakePrincipalIdentifier": a} for a in estado["lf_admins"]],
                                     "CreateDatabaseDefaultPermissions": [], "CreateTableDefaultPermissions": []}}
    if op == "put-data-lake-settings":
        estado["lf_admins"] = [a["DataLakePrincipalIdentifier"] for a in json.loads(opt["data-lake-settings"])["DataLakeAdmins"]]
        return None
    if op == "list-resources":
        return {"ResourceInfoList": [{"ResourceArn": r} for r in estado["lf_recursos"]]}
    if op == "list-permissions":
        return {"PrincipalResourcePermissions": []}
    if op == "revoke-permissions":
        return None
    raise ErroAws("Simulador", op, "não simulado")


def aws(args):
    estado = carregar()
    if args and args[0] == "--version":
        print("aws-cli/2.simulado Python/3 simulador-local")
        return 0
    servico, op = args[0], args[1] if len(args) > 1 else ""
    pos, opt = opcoes(args[2:])
    try:
        if servico == "s3":
            s3_alto_nivel(estado, args[1:])
            resposta = None
        elif servico == "sts":
            if op == "get-caller-identity":
                perfil = perfil_atual()
                arn = f"arn:aws:sts::{CONTA}:assumed-role/eda262-g10-{perfil}/sessao" if perfil else f"arn:aws:iam::{CONTA}:user/simulado"
                resposta = {"Account": CONTA, "Arn": arn, "UserId": "AIDASIMULADO"}
            else:
                perfil = opt["role-arn"].rsplit("-", 1)[-1]
                resposta = {"Credentials": {"AccessKeyId": f"ASIASIM{perfil.upper()}", "SecretAccessKey": "x", "SessionToken": "y"}}
        elif servico == "s3api":
            resposta = s3api(estado, op, opt)
        elif servico == "glue":
            resposta = glue(estado, op, opt)
            estado = carregar() if op == "start-job-run" else estado
        elif servico == "athena":
            resposta = athena(estado, op, opt)
        elif servico == "iam":
            resposta = iam(estado, op, opt)
        elif servico == "lakeformation":
            resposta = lakeformation(estado, op, opt)
        elif servico == "dynamodb":
            nome = opt.get("table-name") or opt.get("resource-arn", "").rsplit("/", 1)[-1]
            if nome not in estado["dynamodb"]:
                raise ErroAws("ResourceNotFoundException", op, "not found")
            resposta = {"Table": {"TableName": nome}} if op == "describe-table" else {"Tags": [{"Key": k, "Value": v} for k, v in TAGS.items()]}
        elif servico == "logs":
            resposta = {"logStreams": []} if op == "describe-log-streams" else None
        else:
            raise ErroAws("Simulador", f"{servico} {op}", "serviço não simulado")
    except ErroAws as e:
        print(f"\n{e}", file=sys.stderr)
        return 254
    if servico != "glue" or op != "start-job-run":
        salvar(estado)
    emitir(resposta, opt)
    return 0


if __name__ == "__main__":
    if Path(sys.argv[0]).name == "terraform_simulado.py" or os.environ.get("SIMULADOR_MODO") == "terraform":
        from terraform_simulado import terraform
        sys.exit(terraform(sys.argv[1:]))
    sys.exit(aws(sys.argv[1:]))
