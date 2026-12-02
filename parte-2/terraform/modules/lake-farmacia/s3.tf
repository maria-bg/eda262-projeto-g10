resource "aws_s3_bucket" "camada" {
  for_each      = local.buckets
  bucket        = each.value
  force_destroy = true
}

resource "aws_s3_bucket_public_access_block" "camada" {
  for_each                = aws_s3_bucket.camada
  bucket                  = each.value.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "camada" {
  for_each = aws_s3_bucket.camada
  bucket   = each.value.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_object" "script" {
  for_each = toset(["trusted_itens_pedido.py", "refined_receita_categoria.py"])
  bucket   = aws_s3_bucket.camada["artefatos"].id
  key      = "scripts/${each.key}"
  source   = "${var.scripts_dir}/${each.key}"
  etag     = filemd5("${var.scripts_dir}/${each.key}")
}
