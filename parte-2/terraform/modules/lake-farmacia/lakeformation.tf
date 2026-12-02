resource "aws_iam_role" "lakeformation" {
  name = format(local.nome, "-lakeformation")
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "lakeformation.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}

resource "aws_iam_role_policy" "lakeformation" {
  name = "camadas"
  role = aws_iam_role.lakeformation.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
        Resource = [for c in local.camadas : "${aws_s3_bucket.camada[c].arn}/*"]
      },
      {
        Effect   = "Allow"
        Action   = ["s3:ListBucket"]
        Resource = [for c in local.camadas : aws_s3_bucket.camada[c].arn]
      },
    ]
  })
}

resource "aws_lakeformation_resource" "camada" {
  for_each   = local.camadas
  arn        = aws_s3_bucket.camada[each.key].arn
  role_arn   = aws_iam_role.lakeformation.arn
  depends_on = [aws_iam_role_policy.lakeformation, terraform_data.revoga_iam_allowed_principals]
}

resource "aws_iam_role" "perfil" {
  for_each = local.perfis
  name     = format(local.nome, "-${each.key}")
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { AWS = "arn:aws:iam::${local.conta}:root" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_policy" "consumo" {
  for_each = local.perfis
  name     = format(local.nome, "-consumo-${each.key}")
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = ["athena:StartQueryExecution", "athena:GetQueryExecution", "athena:GetQueryResults",
        "athena:StopQueryExecution", "athena:GetWorkGroup", "athena:ListNamedQueries", "athena:GetNamedQuery"]
        Resource = [aws_athena_workgroup.perfil[each.key].arn]
      },
      {
        Effect = "Allow"
        Action = ["glue:GetDatabase", "glue:GetDatabases", "glue:GetTable", "glue:GetTables",
        "glue:GetPartition", "glue:GetPartitions"]
        Resource = concat(
          ["arn:aws:glue:${var.regiao}:${local.conta}:catalog"],
          [for db in aws_glue_catalog_database.camada : db.arn],
          [for db in aws_glue_catalog_database.camada : "arn:aws:glue:${var.regiao}:${local.conta}:table/${db.name}/*"],
        )
      },
      { Effect = "Allow", Action = ["lakeformation:GetDataAccess"], Resource = ["*"] },
      {
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject", "s3:AbortMultipartUpload"]
        Resource = ["${aws_s3_bucket.camada["athena_results"].arn}/${each.key}/*"]
      },
      {
        Effect   = "Allow"
        Action   = ["s3:GetBucketLocation", "s3:ListBucket"]
        Resource = [aws_s3_bucket.camada["athena_results"].arn]
      },
    ]
  })
}

resource "aws_iam_role_policy_attachment" "perfil" {
  for_each   = aws_iam_role.perfil
  role       = each.value.name
  policy_arn = aws_iam_policy.consumo[each.key].arn
}

locals {
  acesso_banco = {
    "engenharia-raw"     = ["engenharia", "raw"]
    "engenharia-trusted" = ["engenharia", "trusted"]
    "engenharia-refined" = ["engenharia", "refined"]
    "analista-trusted"   = ["analista", "trusted"]
    "analista-refined"   = ["analista", "refined"]
    "negocio-refined"    = ["negocio", "refined"]
  }
  tabelas = {
    raw     = aws_glue_catalog_table.raw
    trusted = aws_glue_catalog_table.trusted
    refined = aws_glue_catalog_table.refined
  }
}

resource "aws_lakeformation_permissions" "descreve_banco" {
  for_each    = local.acesso_banco
  principal   = aws_iam_role.perfil[each.value[0]].arn
  permissions = ["DESCRIBE"]
  database {
    name = aws_glue_catalog_database.camada[each.value[1]].name
  }
  depends_on = [aws_lakeformation_resource.camada]
}

resource "aws_lakeformation_permissions" "engenharia" {
  for_each    = local.tabelas
  principal   = aws_iam_role.perfil["engenharia"].arn
  permissions = ["SELECT", "DESCRIBE"]
  table {
    database_name = each.value.database_name
    name          = each.value.name
  }
  depends_on = [aws_lakeformation_resource.camada]
}

resource "aws_lakeformation_permissions" "analista_trusted" {
  principal   = aws_iam_role.perfil["analista"].arn
  permissions = ["SELECT"]
  table_with_columns {
    database_name         = aws_glue_catalog_table.trusted.database_name
    name                  = aws_glue_catalog_table.trusted.name
    wildcard              = true
    excluded_column_names = var.colunas_ocultas_analista
  }
  depends_on = [aws_lakeformation_resource.camada]
}

resource "aws_lakeformation_permissions" "le_refined" {
  for_each    = toset(["analista", "negocio"])
  principal   = aws_iam_role.perfil[each.key].arn
  permissions = ["SELECT", "DESCRIBE"]
  table {
    database_name = aws_glue_catalog_table.refined.database_name
    name          = aws_glue_catalog_table.refined.name
  }
  depends_on = [aws_lakeformation_resource.camada]
}
