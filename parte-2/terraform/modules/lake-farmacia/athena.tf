resource "aws_athena_workgroup" "perfil" {
  for_each      = local.perfis
  name          = format(local.nome, "-wg-${each.key}")
  description   = "Workgroup do perfil ${each.key}; teto de ${var.teto_bytes_workgroup[each.key]} bytes por consulta."
  state         = "ENABLED"
  force_destroy = true

  configuration {
    enforce_workgroup_configuration    = true
    publish_cloudwatch_metrics_enabled = true
    bytes_scanned_cutoff_per_query     = var.teto_bytes_workgroup[each.key]

    engine_version {
      selected_engine_version = "Athena engine version 3"
    }

    result_configuration {
      output_location = "s3://${aws_s3_bucket.camada["athena_results"].id}/${each.key}/"
      encryption_configuration {
        encryption_option = "SSE_S3"
      }
    }
  }
}

locals {
  consultas = {
    pergunta_refined = { workgroup = "negocio", descricao = "Pergunta de negócio na refined (meta ${var.meta_bytes_refined} bytes)." }
    pergunta_trusted = { workgroup = "analista", descricao = "Mesma pergunta calculada na trusted (meta ${var.meta_bytes_trusted} bytes)." }
    pergunta_raw     = { workgroup = "engenharia", descricao = "Mesma pergunta limpando o CSV bruto em SQL (linha de base de custo)." }
  }
  sql_vars = {
    db_raw     = aws_glue_catalog_database.camada["raw"].name
    db_trusted = aws_glue_catalog_database.camada["trusted"].name
    db_refined = aws_glue_catalog_database.camada["refined"].name
    inicio     = local.inicio_30
    fim        = var.data_referencia
  }
}

resource "aws_athena_named_query" "pergunta" {
  for_each    = local.consultas
  name        = format(local.nome, "-${replace(each.key, "_", "-")}")
  description = each.value.descricao
  workgroup   = aws_athena_workgroup.perfil[each.value.workgroup].id
  database    = local.sql_vars["db_${split("_", each.key)[1]}"]
  query       = templatefile("${var.sql_dir}/${each.key}.sql", local.sql_vars)
}
