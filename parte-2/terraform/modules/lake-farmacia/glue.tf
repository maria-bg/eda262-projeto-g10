resource "aws_iam_role" "glue_job" {
  name = format(local.nome, "-glue-job")
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "glue.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}

resource "aws_iam_role_policy_attachment" "glue_service" {
  role       = aws_iam_role.glue_job.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSGlueServiceRole"
}

resource "aws_iam_role_policy" "glue_buckets" {
  name = "camadas"
  role = aws_iam_role.glue_job.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:ListBucket"]
        Resource = [aws_s3_bucket.camada["raw"].arn, "${aws_s3_bucket.camada["raw"].arn}/*"]
      },
      {
        Effect = "Allow"
        Action = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject", "s3:ListBucket"]
        Resource = flatten([
          for c in ["trusted", "refined", "artefatos"] :
          [aws_s3_bucket.camada[c].arn, "${aws_s3_bucket.camada[c].arn}/*"]
        ])
      },
    ]
  })
}

resource "aws_glue_job" "trusted" {
  name              = format(local.nome, "-job-trusted")
  description       = "raw (CSV) -> trusted (Parquet): limpeza, janela de atraso, dedup por item_id, overwrite dinâmico por dt."
  role_arn          = aws_iam_role.glue_job.arn
  glue_version      = "4.0"
  worker_type       = "G.1X"
  number_of_workers = var.glue_workers
  timeout           = var.glue_timeout_minutos
  max_retries       = 0

  command {
    name            = "glueetl"
    python_version  = "3"
    script_location = "s3://${aws_s3_bucket.camada["artefatos"].id}/${aws_s3_object.script["trusted_itens_pedido.py"].key}"
  }

  default_arguments = {
    "--BUCKET_RAW"          = aws_s3_bucket.camada["raw"].id
    "--BUCKET_TRUSTED"      = aws_s3_bucket.camada["trusted"].id
    "--BUCKET_ARTEFATOS"    = aws_s3_bucket.camada["artefatos"].id
    "--DIAS"                = "todos"
    "--JANELA"              = tostring(var.janela_atraso_dias)
    "--MODO"                = var.modo_escrita
    "--CHAVE"               = var.chave_dedup
    "--TempDir"             = "s3://${aws_s3_bucket.camada["artefatos"].id}/temp/"
    "--job-language"        = "python"
    "--job-bookmark-option" = "job-bookmark-disable"
  }

  depends_on = [aws_iam_role_policy.glue_buckets, aws_iam_role_policy_attachment.glue_service]
}

resource "aws_glue_job" "refined" {
  name              = format(local.nome, "-job-refined")
  description       = "trusted -> refined: receita e pedidos por categoria e dia, sem identificadores."
  role_arn          = aws_iam_role.glue_job.arn
  glue_version      = "4.0"
  worker_type       = "G.1X"
  number_of_workers = var.glue_workers
  timeout           = var.glue_timeout_minutos
  max_retries       = 0

  command {
    name            = "glueetl"
    python_version  = "3"
    script_location = "s3://${aws_s3_bucket.camada["artefatos"].id}/${aws_s3_object.script["refined_receita_categoria.py"].key}"
  }

  default_arguments = {
    "--BUCKET_TRUSTED"      = aws_s3_bucket.camada["trusted"].id
    "--BUCKET_REFINED"      = aws_s3_bucket.camada["refined"].id
    "--BUCKET_ARTEFATOS"    = aws_s3_bucket.camada["artefatos"].id
    "--DIAS"                = "todos"
    "--DATA_REFERENCIA"     = var.data_referencia
    "--TempDir"             = "s3://${aws_s3_bucket.camada["artefatos"].id}/temp/"
    "--job-language"        = "python"
    "--job-bookmark-option" = "job-bookmark-disable"
  }

  depends_on = [aws_iam_role_policy.glue_buckets, aws_iam_role_policy_attachment.glue_service]
}
