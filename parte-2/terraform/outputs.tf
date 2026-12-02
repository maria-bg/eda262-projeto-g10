output "workspace" {
  value = terraform.workspace

  precondition {
    condition     = terraform.workspace != "default"
    error_message = "Use um workspace nomeado: terraform workspace select -or-create prod (ou dev)."
  }
}

output "regiao" { value = var.regiao }
output "data_referencia" { value = var.data_referencia }
output "periodo_inicio" { value = module.lake_farmacia.periodo_inicio }
output "periodo_fim" { value = var.data_referencia }
output "janela_atraso_dias" { value = var.janela_atraso_dias }
output "meta_bytes_refined" { value = var.meta_bytes_refined }
output "meta_bytes_trusted" { value = var.meta_bytes_trusted }

output "bucket_raw" { value = module.lake_farmacia.buckets.raw }
output "bucket_trusted" { value = module.lake_farmacia.buckets.trusted }
output "bucket_refined" { value = module.lake_farmacia.buckets.refined }
output "bucket_artefatos" { value = module.lake_farmacia.buckets.artefatos }
output "bucket_athena_results" { value = module.lake_farmacia.buckets.athena_results }

output "database_raw" { value = module.lake_farmacia.databases.raw }
output "database_trusted" { value = module.lake_farmacia.databases.trusted }
output "database_refined" { value = module.lake_farmacia.databases.refined }
output "tabela_raw" { value = module.lake_farmacia.tabelas.raw }
output "tabela_trusted" { value = module.lake_farmacia.tabelas.trusted }
output "tabela_refined" { value = module.lake_farmacia.tabelas.refined }

output "job_trusted" { value = module.lake_farmacia.jobs.trusted }
output "job_refined" { value = module.lake_farmacia.jobs.refined }

output "workgroup_engenharia" { value = module.lake_farmacia.workgroups.engenharia }
output "workgroup_analista" { value = module.lake_farmacia.workgroups.analista }
output "workgroup_negocio" { value = module.lake_farmacia.workgroups.negocio }

output "papel_engenharia" { value = module.lake_farmacia.papeis.engenharia }
output "papel_analista" { value = module.lake_farmacia.papeis.analista }
output "papel_negocio" { value = module.lake_farmacia.papeis.negocio }

output "nomes_iam" { value = module.lake_farmacia.nomes_iam }
output "colunas_ocultas_analista" { value = var.colunas_ocultas_analista }

output "consultas_athena" { value = module.lake_farmacia.consultas }
output "permissoes_lake_formation" { value = module.lake_farmacia.permissoes_lake_formation }
