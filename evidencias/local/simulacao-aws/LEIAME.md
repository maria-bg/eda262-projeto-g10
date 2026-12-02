# Simulação local da execução na AWS (não é execução real)

Saída do `parte-2/executar-tudo-e-coletar-evidencias.sh --manter` seguido de `--somente-destroy`, rodado por `parte-2/local/simular-aws.sh` em 02/12/2026 enquanto a conta AWS da disciplina estava fora do ar (`InvalidClientTokenId`).

- `aws` e `terraform` são substituídos por `parte-2/local/simulador/` (conta fictícia `123456789012`). O S3 é uma pasta local.
- Os jobs "Glue" executam os scripts reais de `parte-2/terraform/scripts/` em PySpark 3.3.4 (o Spark do Glue 4.0).
- O "Athena" executa o SQL real de `parte-2/sql/` em DuckDB. Os bytes lidos são estimados a partir dos metadados do Parquet, e o simulador aplica as regras do Lake Formation e o teto de bytes de cada workgroup.
- O objetivo é provar que os scripts (orquestrador, `rodar-jobs.sh`, `backfill.sh`, `como.sh`, `verifica.sh` e `atualizar_numeros_aws.py`) rodam de ponta a ponta e que o `verifica.sh` dá 13 PASSA e 0 FALHA, mais o critério 13 depois do destroy.

A execução real grava em `evidencias/aws/` com a mesma estrutura de arquivos.
