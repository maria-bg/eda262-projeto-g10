mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = {
      account_id = "123456789012"
    }
  }
}

run "nomes_seguem_o_guia_no_workspace_prod" {
  command = plan

  assert {
    condition     = output.bucket_raw == "eda262-g10-lake-raw" && output.bucket_trusted == "eda262-g10-lake-trusted" && output.bucket_refined == "eda262-g10-lake-refined"
    error_message = "Buckets das camadas fora do padrão eda262-gNN-lake-<camada>."
  }

  assert {
    condition     = output.database_raw == "eda262_g10_farmacia_raw" && output.database_refined == "eda262_g10_farmacia_refined"
    error_message = "Databases fora do padrão."
  }

  assert {
    condition     = output.job_trusted == "eda262-g10-job-trusted" && output.workgroup_negocio == "eda262-g10-wg-negocio"
    error_message = "Job ou workgroup fora do prefixo eda262-g10-."
  }

  assert {
    condition     = alltrue([for n in concat(output.nomes_iam.papeis, output.nomes_iam.politicas) : startswith(n, "eda262-g10-")])
    error_message = "Papel ou política IAM fora do prefixo."
  }

  assert {
    condition     = output.periodo_inicio == "2026-11-01" && output.periodo_fim == "2026-11-30"
    error_message = "Período da pergunta deveria ser 2026-11-01 a 2026-11-30."
  }
}

run "sufixo_para_conta_alternativa" {
  command = plan

  variables {
    sufixo_bucket = "-a1b2c3"
  }

  assert {
    condition     = output.bucket_raw == "eda262-g10-lake-raw-a1b2c3" && output.bucket_athena_results == "eda262-g10-athena-results-a1b2c3"
    error_message = "Sufixo de bucket não aplicado."
  }

  assert {
    condition     = output.database_raw == "eda262_g10_farmacia_raw" && output.job_trusted == "eda262-g10-job-trusted"
    error_message = "O sufixo de bucket não deve mudar nomes que não são globais."
  }
}

run "sufixo_invalido_e_recusado" {
  command = plan

  variables {
    sufixo_bucket = "_Errado"
  }

  expect_failures = [var.sufixo_bucket]
}

run "sql_da_pergunta_renderizado_com_data_fixa" {
  command = plan

  assert {
    condition     = strcontains(output.consultas_athena.pergunta_refined, "FROM eda262_g10_farmacia_refined.receita_categoria_dia") && strcontains(output.consultas_athena.pergunta_refined, "BETWEEN '2026-11-01' AND '2026-11-30'")
    error_message = "SQL da refined sem database ou período fixo."
  }

  assert {
    condition     = alltrue([for q in values(output.consultas_athena) : !strcontains(upper(q), "CURRENT_DATE") && !strcontains(upper(q), "NOW()")])
    error_message = "Consulta depende do relógio."
  }

  assert {
    condition     = strcontains(output.consultas_athena.pergunta_trusted, "status_pagamento <> 'cancelado'") && strcontains(output.consultas_athena.pergunta_trusted, "COUNT(DISTINCT pedido_id)")
    error_message = "Trusted precisa excluir cancelados e contar pedidos distintos."
  }
}

run "lake_formation_por_camada" {
  command = plan

  assert {
    condition     = length(output.permissoes_lake_formation.bancos) == 6 && length(output.permissoes_lake_formation.engenharia) == 3
    error_message = "Esperado DESCRIBE em 6 pares perfil-banco e SELECT da engenharia nas 3 camadas."
  }

  assert {
    condition     = toset(output.permissoes_lake_formation.analista_excluidas) == toset(["cliente_id"])
    error_message = "Analista deveria ler a trusted sem cliente_id."
  }

  assert {
    condition     = toset(output.permissoes_lake_formation.refined) == toset(["analista", "negocio"])
    error_message = "Só analista e negocio leem a refined além da engenharia."
  }

  assert {
    condition     = !contains(keys(output.permissoes_lake_formation.bancos), "negocio-trusted") && !contains(keys(output.permissoes_lake_formation.bancos), "analista-raw")
    error_message = "Negócio não pode ver trusted; analista não pode ver raw."
  }
}

run "analista_sem_cliente_id_e_obrigatorio" {
  command = plan

  variables {
    colunas_ocultas_analista = ["produto_nome"]
  }

  expect_failures = [var.colunas_ocultas_analista]
}
