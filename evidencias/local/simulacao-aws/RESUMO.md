# Execução na AWS: resumo

Execução: **2026-12-02T03:03:31Z** (conta ...9012)

## verifica.sh

| Critério | Resultado | Detalhe |
|---|---|---|
| 0 | PASSA | módulo lake_farmacia, state em s3://eda262-g10-terraform-state/env:/prod/parte-2/terraform.tfstate, lock DynamoDB eda262-g10-terraform-locks, workspace 'prod' |
| 1 | PASSA | buckets eda262-g10-lake-raw, eda262-g10-lake-trusted, eda262-g10-lake-refined; databases eda262_g10_farmacia_{raw,trusted,refined}; 3 locais registrados no Lake Formation |
| 2 | PASSA | 23 recursos (buckets, databases, jobs, workgroups, papéis, políticas, state e lock) com prefixo e as 3 tags |
| 3 | PASSA | tabelas declaradas em aws_glue_catalog_table, nenhum crawler: itens_pedido@eda262_g10_farmacia_raw=9col itens_pedido@eda262_g10_farmacia_trusted=11col receita_categoria_dia@eda262_g10_farmacia_refined=7col |
| 4 | PASSA | trusted: 60 arquivos .snappy.parquet em 60 partições dt (máx 1/pasta); refined: 60 em 60; partition projection ligada |
| 5 | PASSA | 292817 itens = 292817 item_id distintos (esperado 292817); 5 categorias normalizadas; quantidade mín 1; preço mín 6.90; 0 'null'; 0 data nula; 60 dias; 0 pedido em 2 datas; cancelados 8.1% dos itens |
| 6 | PASSA | carga diária 2x: IGUAL 291400 291400 linhas; backfill 2x: IGUAL 292817 292817; refined 2x: IGUAL 300 300 linhas (relatórios dos jobs em s3://eda262-g10-artefatos/relatorios/) |
| 7 | PASSA | dt=2026-11-20: 4177 -> 5594 itens (recuperou o lote fora da janela); 0 de 59 outras partições alteradas; Athena confirma 5594 sem duplicata |
| 8 | PASSA | refined leu 53092 B (meta 131072); trusted 900501 B (meta 3145728); raw CSV 28909935 B; redução raw->refined 544.5x; teto do workgroup negocio 10 MiB |
| 9 | PASSA | refined, trusted e raw dão a mesma resposta, igual à verdade do gerador (receita sem cancelados; ticket = receita / pedidos distintos) |
| 10 | PASSA | IAM_ALLOWED_PRINCIPALS revogado nos 3 databases e 3 tabelas; negocio: refined=OK trusted=RECUSADO raw=RECUSADO s3_direto=RECUSADO / analista: trusted=OK(292817) cliente_id=RECUSADO raw=RECUSADO refined=OK / engenharia: raw=OK(305645 linhas) |
| 11 | PASSA | descrição com 103 caracteres, dono/grão/atualização/data_referencia nos parâmetros, comentário nas 8 colunas (inclui dt) |
| 12 | PASSA | DECISOES.md cobre grão, chaves, partição, formato, custo, idempotência, backfill e Lake Formation; README.md presente |
| 13 (09) | PASSA | nenhum bucket, database, job, crawler, workgroup, papel, política ou registro do Lake Formation eda262-g10- sobrou na conta 123456789012 |
| 13 (10) | PASSA | nenhum bucket, database, job, crawler, workgroup, papel, política ou registro do Lake Formation eda262-g10- sobrou na conta 123456789012 (incluindo state e lock) |

## Bytes lidos no Athena (mesma pergunta)

| Camada | DataScannedInBytes | Custo US$ | Meta |
|---|---|---|---|
| raw | 28.909.935 | 0,00014455 | linha de base |
| trusted | 900.501 | 0,00005243 | 3.145.728 |
| refined | 53.092 | 0,00005243 | 131.072 |

Marcadores preenchidos no DECISOES.md: bytes_raw, bytes_trusted, bytes_refined, reducao_trusted, reducao_refined, data_execucao, tempo_refined_ms, verifica, pos_destroy, recursos_apply.
Ainda pendentes: nenhum.
