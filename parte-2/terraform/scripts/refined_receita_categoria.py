import datetime as dt
import json
import sys
from decimal import ROUND_HALF_UP, Decimal

from pyspark.sql import functions as F

COLUNAS_REFINED = [
    "categoria", "receita", "pedidos", "itens", "unidades",
    "pedidos_cancelados", "receita_cancelada", "dt",
]
JANELA_PERGUNTA_DIAS = 30


def configurar(spark):
    spark.conf.set("spark.sql.session.timeZone", "UTC")
    spark.conf.set("spark.sql.sources.partitionColumnTypeInference.enabled", "false")
    spark.conf.set("spark.sql.sources.partitionOverwriteMode", "dynamic")
    spark.conf.set("spark.sql.parquet.compression.codec", "snappy")


def agregar(trusted):
    ativo = F.col("status_pagamento") != "cancelado"
    zero = F.lit(0).cast("decimal(14,2)")
    return (
        trusted.groupBy("dt", "categoria")
        .agg(
            F.coalesce(F.sum(F.when(ativo, F.col("valor_item"))).cast("decimal(14,2)"), zero).alias("receita"),
            F.countDistinct(F.when(ativo, F.col("pedido_id"))).alias("pedidos"),
            F.count(F.when(ativo, F.lit(1))).alias("itens"),
            F.coalesce(F.sum(F.when(ativo, F.col("quantidade"))).cast("bigint"), F.lit(0).cast("bigint")).alias("unidades"),
            F.countDistinct(F.when(~ativo, F.col("pedido_id"))).alias("pedidos_cancelados"),
            F.coalesce(F.sum(F.when(~ativo, F.col("valor_item"))).cast("decimal(14,2)"), zero).alias("receita_cancelada"),
        )
        .select(*COLUNAS_REFINED)
    )


def periodo(data_referencia):
    fim = dt.date.fromisoformat(data_referencia)
    return (fim - dt.timedelta(days=JANELA_PERGUNTA_DIAS - 1)).isoformat(), fim.isoformat()


def responder(refined, data_referencia):
    inicio, fim = periodo(data_referencia)
    linhas = (
        refined.filter(F.col("dt").between(inicio, fim))
        .groupBy("categoria")
        .agg(F.sum("receita").alias("receita_30d"), F.sum("pedidos").alias("pedidos_30d"))
        .orderBy(F.col("receita_30d").desc())
        .collect()
    )
    return {
        "periodo": [inicio, fim],
        "linhas": [
            {
                "categoria": r["categoria"],
                "receita_30d": f"{r['receita_30d']:.2f}",
                "pedidos_30d": r["pedidos_30d"],
                "ticket_medio_pedido": f"{(r['receita_30d'] / r['pedidos_30d']).quantize(Decimal('0.01'), ROUND_HALF_UP):.2f}",
            }
            for r in linhas
        ],
    }


def executar(spark, origem, destino, dias="todos", data_referencia="2026-11-30"):
    configurar(spark)
    trusted = spark.read.parquet(origem)
    if dias != "todos":
        trusted = trusted.filter(F.col("dt").isin([d.strip() for d in dias.split(",") if d.strip()]))
    refined = agregar(trusted).cache()
    gravadas = refined.count()
    particoes = refined.select("dt").distinct().count()
    refined.repartition("dt").write.mode("overwrite").partitionBy("dt").option("compression", "snappy").parquet(destino)
    refined.unpersist()

    tabela = spark.read.parquet(destino).cache()
    totais = tabela.agg(
        F.count(F.lit(1)).alias("linhas"),
        F.countDistinct("dt").alias("particoes"),
        F.sum("receita").alias("receita"),
        F.sum("pedidos").alias("pedidos"),
        F.sum("itens").alias("itens"),
    ).first()
    relatorio = {
        "camada": "refined",
        "carga": "completa" if dias == "todos" else "backfill",
        "dias": dias,
        "data_referencia": data_referencia,
        "itens_lidos_da_trusted": trusted.count(),
        "linhas_gravadas_neste_run": gravadas,
        "particoes_gravadas_neste_run": particoes,
        "linhas_na_tabela": totais["linhas"],
        "particoes_na_tabela": totais["particoes"],
        "receita_total_sem_cancelados": f"{totais['receita']:.2f}",
        "pedidos_somados": totais["pedidos"],
        "itens_somados": totais["itens"],
        "resposta": responder(tabela, data_referencia),
    }
    tabela.unpersist()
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

    args = getResolvedOptions(sys.argv, ["BUCKET_TRUSTED", "BUCKET_REFINED", "BUCKET_ARTEFATOS", "DIAS", "DATA_REFERENCIA"])
    run_id = argumento_opcional("JOB_RUN_ID", "manual")
    spark = GlueContext(SparkContext.getOrCreate()).spark_session
    relatorio = executar(
        spark,
        origem=f"s3://{args['BUCKET_TRUSTED']}/itens_pedido/",
        destino=f"s3://{args['BUCKET_REFINED']}/receita_categoria_dia/",
        dias=args["DIAS"],
        data_referencia=args["DATA_REFERENCIA"],
    )
    relatorio["job_run_id"] = run_id
    texto = json.dumps(relatorio, indent=2, ensure_ascii=False)
    print(texto)
    s3 = boto3.client("s3")
    for chave in (
        f"relatorios/refined/{relatorio['carga']}/{run_id}.json",
        f"relatorios/refined/ultimo-{relatorio['carga']}.json",
        "relatorios/refined/ultimo.json",
    ):
        s3.put_object(Bucket=args["BUCKET_ARTEFATOS"], Key=chave, Body=texto.encode("utf-8"),
                      ContentType="application/json")


if __name__ == "__main__":
    main()
