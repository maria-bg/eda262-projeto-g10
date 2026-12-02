import json
import sys

from pyspark.sql import Window
from pyspark.sql import functions as F
from pyspark.sql import types as T

COLUNAS_RAW = [
    "pedido_id", "item_id", "produto_nome", "categoria", "quantidade",
    "preco_unitario", "data_pedido", "status_pagamento", "cliente_id",
]
SCHEMA_RAW = T.StructType([T.StructField(c, T.StringType()) for c in COLUNAS_RAW])
STATUS_VALIDOS = ["pago", "pendente", "cancelado"]
COLUNAS_TRUSTED = [
    "pedido_id", "item_id", "produto_nome", "categoria", "quantidade",
    "preco_unitario", "valor_item", "data_pedido", "status_pagamento",
    "cliente_id", "dt_chegada", "dt",
]
REGEX_INTEIRO = r"^-?[0-9]+$"
REGEX_DECIMAL = r"^-?[0-9]+(\.[0-9]{1,2})?$"
REGEX_DATA_ISO = r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$"
REGEX_DATA_BR = r"^[0-9]{2}/[0-9]{2}/[0-9]{4}$"


def configurar(spark):
    spark.conf.set("spark.sql.session.timeZone", "UTC")
    spark.conf.set("spark.sql.sources.partitionColumnTypeInference.enabled", "false")
    spark.conf.set("spark.sql.sources.partitionOverwriteMode", "dynamic")
    spark.conf.set("spark.sql.legacy.timeParserPolicy", "CORRECTED")
    spark.conf.set("spark.sql.parquet.compression.codec", "snappy")


def ler_raw(spark, origem):
    return (
        spark.read.option("header", "true").option("mode", "PERMISSIVE")
        .option("encoding", "UTF-8").schema(SCHEMA_RAW).csv(origem)
        .withColumnRenamed("dt", "dt_chegada")
        .withColumn("arquivo_origem", F.input_file_name())
    )


def vazio_para_nulo(coluna):
    texto = F.trim(F.col(coluna))
    return F.when(texto == "", None).otherwise(texto)


def limpar(raw):
    quantidade_txt = F.trim(F.col("quantidade"))
    preco_txt = F.regexp_replace(F.trim(F.col("preco_unitario")), ",", ".")
    data_txt = F.trim(F.col("data_pedido"))
    produto_txt = F.trim(F.col("produto_nome"))

    quantidade = F.when(quantidade_txt.rlike(REGEX_INTEIRO), quantidade_txt.cast("int"))
    preco = F.when(preco_txt.rlike(REGEX_DECIMAL), preco_txt.cast("decimal(10,2)"))
    data = (
        F.when(data_txt.rlike(REGEX_DATA_ISO), F.to_date(data_txt, "yyyy-MM-dd"))
        .when(data_txt.rlike(REGEX_DATA_BR), F.to_date(data_txt, "dd/MM/yyyy"))
    )
    categoria = F.lower(F.trim(F.col("categoria")))
    status = F.lower(F.trim(F.col("status_pagamento")))

    tipado = raw.select(
        vazio_para_nulo("pedido_id").alias("pedido_id"),
        vazio_para_nulo("item_id").alias("item_id"),
        F.when(F.lower(produto_txt).isin("null", ""), None).otherwise(produto_txt).alias("produto_nome"),
        F.when(categoria == "", None).otherwise(categoria).alias("categoria"),
        quantidade.alias("quantidade"),
        preco.alias("preco_unitario"),
        data.alias("data_pedido"),
        status.alias("status_pagamento"),
        vazio_para_nulo("cliente_id").alias("cliente_id"),
        F.col("dt_chegada"),
        F.col("arquivo_origem"),
        (F.col("categoria") != categoria).alias("categoria_normalizada"),
        F.col("preco_unitario").contains(",").alias("preco_virgula"),
        data_txt.rlike(REGEX_DATA_BR).alias("data_convertida"),
        F.lower(produto_txt).isin("null").alias("produto_null"),
        (F.col("status_pagamento") != status).alias("status_normalizado"),
    )
    motivo = (
        F.when(F.col("item_id").isNull(), "item_id_nulo")
        .when(F.col("pedido_id").isNull(), "pedido_id_nulo")
        .when(F.col("data_pedido").isNull(), "data_invalida")
        .when(F.col("quantidade").isNull() | (F.col("quantidade") <= 0), "quantidade_invalida")
        .when(F.col("preco_unitario").isNull() | (F.col("preco_unitario") <= 0), "preco_invalido")
        .when(~F.col("status_pagamento").isin(STATUS_VALIDOS), "status_invalido")
        .when(F.col("categoria").isNull(), "categoria_nula")
    )
    return (
        tipado.withColumn("motivo_descarte", motivo)
        .withColumn("valor_item", (F.col("quantidade") * F.col("preco_unitario")).cast("decimal(12,2)"))
        .withColumn("dt", F.date_format(F.col("data_pedido"), "yyyy-MM-dd"))
        .withColumn("atraso_dias", F.datediff(F.to_date(F.col("dt_chegada")), F.col("data_pedido")))
    )


def lista_dias(dias):
    return [d.strip() for d in dias.split(",") if d.strip()]


def selecionar(validos, dias, janela):
    if dias == "todos":
        dentro = F.col("atraso_dias").between(0, janela)
        return validos.filter(dentro), validos.filter(~dentro).count()
    alvo = validos.filter(F.col("dt").isin(lista_dias(dias)) & (F.col("atraso_dias") >= 0))
    return alvo, 0


def deduplicar(df, chave):
    if chave == "nenhuma":
        return df
    ordem = Window.partitionBy(chave).orderBy(F.col("dt_chegada"), F.col("arquivo_origem"))
    return df.withColumn("_ordem", F.row_number().over(ordem)).filter("_ordem = 1").drop("_ordem")


def gravar(df, destino, modo):
    modo_spark = "overwrite" if modo == "sobrescrever" else "append"
    (
        df.select(*COLUNAS_TRUSTED).repartition("dt")
        .write.mode(modo_spark).partitionBy("dt").option("compression", "snappy")
        .parquet(destino)
    )


def conferir_tabela(spark, destino):
    tabela = spark.read.parquet(destino).cache()
    por_dt = {r["dt"]: r["n"] for r in tabela.groupBy("dt").agg(F.count(F.lit(1)).alias("n")).collect()}
    agregado = tabela.agg(
        F.count(F.lit(1)).alias("linhas"),
        F.countDistinct("item_id").alias("itens_distintos"),
        F.countDistinct("pedido_id").alias("pedidos_distintos"),
        F.sum("valor_item").alias("valor_total"),
        F.sum(F.when(F.col("status_pagamento") == "cancelado", 1).otherwise(0)).alias("itens_cancelados"),
        F.sum(F.when(F.col("status_pagamento") == "cancelado", F.col("valor_item")).otherwise(0)).alias("valor_cancelado"),
    ).first()
    pedidos_status = tabela.groupBy("pedido_id").agg(
        F.countDistinct("dt").alias("dias"),
        F.max(F.when(F.col("status_pagamento") == "cancelado", 1).otherwise(0)).alias("cancelado"),
    )
    pedidos = pedidos_status.agg(
        F.sum(F.when(F.col("dias") > 1, 1).otherwise(0)).alias("pedidos_em_mais_de_um_dt"),
        F.sum("cancelado").alias("pedidos_cancelados"),
    ).first()
    categorias = sorted(r["categoria"] for r in tabela.select("categoria").distinct().collect())
    resultado = {
        "linhas_na_tabela": agregado["linhas"],
        "itens_distintos_na_tabela": agregado["itens_distintos"],
        "pedidos_distintos_na_tabela": agregado["pedidos_distintos"],
        "valor_total_itens": f"{agregado['valor_total']:.2f}",
        "itens_cancelados": agregado["itens_cancelados"],
        "pct_itens_cancelados": round(100 * agregado["itens_cancelados"] / agregado["linhas"], 2),
        "pedidos_cancelados": pedidos["pedidos_cancelados"],
        "pct_pedidos_cancelados": round(100 * pedidos["pedidos_cancelados"] / agregado["pedidos_distintos"], 2),
        "valor_cancelado": f"{agregado['valor_cancelado']:.2f}",
        "pedidos_em_mais_de_um_dt": pedidos["pedidos_em_mais_de_um_dt"],
        "categorias": categorias,
        "particoes_na_tabela": len(por_dt),
        "linhas_por_dt": dict(sorted(por_dt.items())),
    }
    tabela.unpersist()
    return resultado


def executar(spark, origem, destino, dias="todos", janela=3, modo="sobrescrever", chave="item_id"):
    if modo not in ("sobrescrever", "append"):
        raise ValueError("MODO precisa ser sobrescrever ou append")
    if chave not in ("item_id", "nenhuma"):
        raise ValueError("CHAVE precisa ser item_id ou nenhuma")
    configurar(spark)
    limpo = limpar(ler_raw(spark, origem)).cache()
    linhas_raw = limpo.count()

    sinais = limpo.agg(*[
        F.sum(F.col(c).cast("int")).alias(c)
        for c in ["categoria_normalizada", "preco_virgula", "data_convertida", "produto_null", "status_normalizado"]
    ]).first().asDict()
    descartes = {
        r["motivo_descarte"]: r["n"]
        for r in limpo.filter(F.col("motivo_descarte").isNotNull())
        .groupBy("motivo_descarte").agg(F.count(F.lit(1)).alias("n")).collect()
    }
    validos = limpo.filter(F.col("motivo_descarte").isNull())
    aceitos, fora = selecionar(validos, dias, janela)
    antes = aceitos.count()
    final = deduplicar(aceitos, chave).cache()
    gravadas = final.count()
    particoes = final.select("dt").distinct().count()
    gravar(final, destino, modo)

    relatorio = {
        "camada": "trusted",
        "carga": "diaria" if dias == "todos" else "backfill",
        "dias": dias,
        "modo": modo,
        "chave_dedup": chave,
        "janela_atraso_dias": janela,
        "linhas_lidas_da_raw": linhas_raw,
        "descartes": dict(sorted(descartes.items())),
        "conversoes": {k: int(v or 0) for k, v in sorted(sinais.items())},
        "fora_da_janela": fora,
        "duplicatas_removidas": antes - gravadas,
        "linhas_gravadas_neste_run": gravadas,
        "particoes_gravadas_neste_run": particoes,
    }
    relatorio.update(conferir_tabela(spark, destino))
    relatorio["ok"] = (
        relatorio["linhas_na_tabela"] == relatorio["itens_distintos_na_tabela"]
        and relatorio["pedidos_em_mais_de_um_dt"] == 0
        and len(relatorio["categorias"]) == 5
    ) if chave != "nenhuma" else None
    limpo.unpersist()
    final.unpersist()
    return relatorio


def argumento_opcional(nome, padrao):
    chave = f"--{nome}"
    if chave in sys.argv:
        return sys.argv[sys.argv.index(chave) + 1]
    return padrao


def main():
    import boto3
    from awsglue.context import GlueContext
    from awsglue.utils import getResolvedOptions
    from pyspark.context import SparkContext

    args = getResolvedOptions(
        sys.argv, ["BUCKET_RAW", "BUCKET_TRUSTED", "BUCKET_ARTEFATOS", "DIAS", "JANELA", "MODO", "CHAVE"]
    )
    run_id = argumento_opcional("JOB_RUN_ID", "manual")
    spark = GlueContext(SparkContext.getOrCreate()).spark_session
    relatorio = executar(
        spark,
        origem=f"s3://{args['BUCKET_RAW']}/itens_pedido/",
        destino=f"s3://{args['BUCKET_TRUSTED']}/itens_pedido/",
        dias=args["DIAS"],
        janela=int(args["JANELA"]),
        modo=args["MODO"],
        chave=args["CHAVE"],
    )
    relatorio["job_run_id"] = run_id
    texto = json.dumps(relatorio, indent=2, ensure_ascii=False)
    print(texto)
    s3 = boto3.client("s3")
    for chave in (
        f"relatorios/trusted/{relatorio['carga']}/{run_id}.json",
        f"relatorios/trusted/ultimo-{relatorio['carga']}.json",
        "relatorios/trusted/ultimo.json",
    ):
        s3.put_object(Bucket=args["BUCKET_ARTEFATOS"], Key=chave, Body=texto.encode("utf-8"),
                      ContentType="application/json")
    if relatorio["ok"] is False:
        raise RuntimeError("conferência da trusted falhou: " + texto)


if __name__ == "__main__":
    main()
