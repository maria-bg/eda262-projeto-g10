SELECT categoria,
       CAST(SUM(valor_item) AS DECIMAL(14,2)) AS receita_30d,
       COUNT(DISTINCT pedido_id) AS pedidos_30d,
       CAST(ROUND(SUM(valor_item) / COUNT(DISTINCT pedido_id), 2) AS DECIMAL(10,2)) AS ticket_medio_pedido
FROM ${db_trusted}.itens_pedido
WHERE dt BETWEEN '${inicio}' AND '${fim}'
  AND status_pagamento <> 'cancelado'
GROUP BY categoria
ORDER BY receita_30d DESC
