resource "aws_glue_catalog_database" "camada" {
  for_each     = local.camadas
  name         = format(local.banco, each.key)
  description  = "Camada ${each.key} do lake da farmácia online (grupo ${var.prefixo})."
  location_uri = "s3://${aws_s3_bucket.camada[each.key].id}/"
}

resource "terraform_data" "revoga_iam_allowed_principals" {
  for_each = aws_glue_catalog_database.camada
  input    = each.value.name

  lifecycle {
    replace_triggered_by = [aws_glue_catalog_database.camada[each.key]]
  }

  provisioner "local-exec" {
    interpreter = ["bash", "-c"]
    environment = {
      AWS_DEFAULT_REGION = var.regiao
      AWS_PAGER          = ""
      DATABASE           = each.value.name
      DATABASE_INPUT = jsonencode({
        Name                          = each.value.name
        Description                   = each.value.description
        LocationUri                   = each.value.location_uri
        CreateTableDefaultPermissions = []
      })
      LF_RESOURCE = jsonencode({ Database = { Name = each.value.name } })
    }
    command = <<-EOT
      set -euo pipefail
      aws glue update-database --name "$DATABASE" --database-input "$DATABASE_INPUT"
      principal=DataLakePrincipalIdentifier=IAM_ALLOWED_PRINCIPALS
      permissoes=$(aws lakeformation list-permissions --principal "$principal" \
        --resource "$LF_RESOURCE" --query 'PrincipalResourcePermissions[].Permissions[]' --output text)
      if [[ " $permissoes " == *" ALL "* ]]; then
        aws lakeformation revoke-permissions --principal "$principal" --resource "$LF_RESOURCE" --permissions ALL
      fi
      echo "IAM_ALLOWED_PRINCIPALS revogado em $DATABASE"
    EOT
  }
}

resource "aws_glue_catalog_table" "raw" {
  name          = "itens_pedido"
  database_name = terraform_data.revoga_iam_allowed_principals["raw"].output
  description   = "Itens de pedido exatamente como o export mandou (CSV). dt = dia em que o arquivo chegou."
  table_type    = "EXTERNAL_TABLE"

  parameters = merge(local.projecao, {
    "classification"            = "csv"
    "skip.header.line.count"    = "1"
    "storage.location.template" = "s3://${aws_s3_bucket.camada["raw"].id}/itens_pedido/dt=$${dt}/"
    "grao"                      = "uma linha por linha de arquivo recebido (pode repetir item)"
  })

  partition_keys {
    name    = "dt"
    type    = "string"
    comment = "Dia de chegada do arquivo na raw (AAAA-MM-DD)."
  }

  storage_descriptor {
    location      = "s3://${aws_s3_bucket.camada["raw"].id}/itens_pedido/"
    input_format  = "org.apache.hadoop.mapred.TextInputFormat"
    output_format = "org.apache.hadoop.hive.ql.io.HiveIgnoreKeyTextOutputFormat"

    ser_de_info {
      name                  = "OpenCSVSerde"
      serialization_library = "org.apache.hadoop.hive.serde2.OpenCSVSerde"
      parameters = {
        "separatorChar" = ","
        "quoteChar"     = "\""
        "escapeChar"    = "\\"
      }
    }

    dynamic "columns" {
      for_each = local.colunas_raw
      content {
        name    = columns.value[0]
        type    = "string"
        comment = columns.value[1]
      }
    }
  }
}

resource "aws_glue_catalog_table" "trusted" {
  name          = "itens_pedido"
  database_name = terraform_data.revoga_iam_allowed_principals["trusted"].output
  description   = "Uma linha por item de pedido, limpa, tipada e deduplicada por item_id. dt = data do pedido."
  table_type    = "EXTERNAL_TABLE"

  parameters = merge(local.projecao, {
    "classification"            = "parquet"
    "parquet.compression"       = "SNAPPY"
    "storage.location.template" = "s3://${aws_s3_bucket.camada["trusted"].id}/itens_pedido/dt=$${dt}/"
    "grao"                      = "um item de pedido"
    "chave"                     = "item_id"
    "janela_atraso_dias"        = tostring(var.janela_atraso_dias)
  })

  partition_keys {
    name    = "dt"
    type    = "string"
    comment = "Data do pedido (AAAA-MM-DD), chave de partição."
  }

  storage_descriptor {
    location      = "s3://${aws_s3_bucket.camada["trusted"].id}/itens_pedido/"
    input_format  = local.parquet.input
    output_format = local.parquet.output

    ser_de_info {
      serialization_library = local.parquet.serde
    }

    dynamic "columns" {
      for_each = local.colunas_trusted
      content {
        name    = columns.value[0]
        type    = columns.value[1]
        comment = columns.value[2]
      }
    }
  }
}

resource "aws_glue_catalog_table" "refined" {
  name          = "receita_categoria_dia"
  database_name = terraform_data.revoga_iam_allowed_principals["refined"].output
  description   = "Receita sem cancelados e pedidos distintos por categoria e dia do pedido, sem identificador de cliente. Responde: receita e ticket médio por pedido por categoria nos últimos 30 dias (SUM(receita)/SUM(pedidos))."
  table_type    = "EXTERNAL_TABLE"

  parameters = merge(local.projecao, {
    "classification"            = "parquet"
    "parquet.compression"       = "SNAPPY"
    "storage.location.template" = "s3://${aws_s3_bucket.camada["refined"].id}/receita_categoria_dia/dt=$${dt}/"
    "grao"                      = "uma linha por categoria e dia do pedido"
    "dono"                      = "Engenharia de Dados do Grupo 10"
    "atualizacao"               = "A cada execução do job refined após a carga trusted; backfill reprocessa só os dias pedidos."
    "data_referencia"           = var.data_referencia
    "meta_bytes_pergunta"       = tostring(var.meta_bytes_refined)
  })

  partition_keys {
    name    = "dt"
    type    = "string"
    comment = "Data do pedido (AAAA-MM-DD)."
  }

  storage_descriptor {
    location      = "s3://${aws_s3_bucket.camada["refined"].id}/receita_categoria_dia/"
    input_format  = local.parquet.input
    output_format = local.parquet.output

    ser_de_info {
      serialization_library = local.parquet.serde
    }

    columns {
      name    = "categoria"
      type    = "string"
      comment = "Categoria normalizada do produto."
    }
    columns {
      name    = "receita"
      type    = "decimal(14,2)"
      comment = "Soma de valor_item dos pedidos não cancelados (pago + pendente), em BRL."
    }
    columns {
      name    = "pedidos"
      type    = "bigint"
      comment = "Pedidos distintos não cancelados com ao menos um item da categoria no dia; somável entre dias porque cada pedido tem uma única data."
    }
    columns {
      name    = "itens"
      type    = "bigint"
      comment = "Itens de pedido não cancelados."
    }
    columns {
      name    = "unidades"
      type    = "bigint"
      comment = "Soma de quantidade dos itens não cancelados."
    }
    columns {
      name    = "pedidos_cancelados"
      type    = "bigint"
      comment = "Pedidos distintos cancelados com item da categoria no dia (fora da receita)."
    }
    columns {
      name    = "receita_cancelada"
      type    = "decimal(14,2)"
      comment = "Valor dos itens cancelados, excluído da receita, em BRL."
    }
  }
}
