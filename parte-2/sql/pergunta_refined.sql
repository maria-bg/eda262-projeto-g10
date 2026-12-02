SELECT categoria,
       CAST(SUM(receita) AS DECIMAL(14,2)) AS receita_30d,
       SUM(pedidos) AS pedidos_30d,
       CAST(ROUND(SUM(receita) / SUM(pedidos), 2) AS DECIMAL(10,2)) AS ticket_medio_pedido
FROM ${db_refined}.receita_categoria_dia
WHERE dt BETWEEN '${inicio}' AND '${fim}'
GROUP BY categoria
ORDER BY receita_30d DESC
