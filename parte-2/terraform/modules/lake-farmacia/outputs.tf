output "periodo_inicio" { value = local.inicio_30 }

output "buckets" {
  value = { for k, b in aws_s3_bucket.camada : k => b.bucket }
}

output "databases" {
  value = { for k, d in aws_glue_catalog_database.camada : k => d.name }
}

output "tabelas" {
  value = {
    raw     = aws_glue_catalog_table.raw.name
    trusted = aws_glue_catalog_table.trusted.name
    refined = aws_glue_catalog_table.refined.name
  }
}

output "jobs" {
  value = {
    trusted = aws_glue_job.trusted.name
    refined = aws_glue_job.refined.name
  }
}

output "workgroups" {
  value = { for k, w in aws_athena_workgroup.perfil : k => w.name }
}

output "papeis" {
  value = { for k, r in aws_iam_role.perfil : k => r.arn }
}

output "nomes_iam" {
  value = {
    papeis    = concat([aws_iam_role.glue_job.name, aws_iam_role.lakeformation.name], [for r in aws_iam_role.perfil : r.name])
    politicas = [for p in aws_iam_policy.consumo : p.name]
  }
}

output "consultas" {
  value = { for k, q in aws_athena_named_query.pergunta : k => q.query }
}

output "permissoes_lake_formation" {
  value = {
    bancos             = { for k, p in aws_lakeformation_permissions.descreve_banco : k => p.permissions }
    engenharia         = { for k, p in aws_lakeformation_permissions.engenharia : k => p.permissions }
    analista_excluidas = one(aws_lakeformation_permissions.analista_trusted.table_with_columns).excluded_column_names
    refined            = keys(aws_lakeformation_permissions.le_refined)
  }
}
