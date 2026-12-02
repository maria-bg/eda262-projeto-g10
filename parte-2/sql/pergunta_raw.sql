WITH tipado AS (
  SELECT trim(item_id) AS item_id,
         trim(pedido_id) AS pedido_id,
         lower(trim(categoria)) AS categoria,
         lower(trim(status_pagamento)) AS status_pagamento,
         CASE WHEN regexp_like(trim(quantidade), '^-?[0-9]+$')
              THEN CAST(trim(quantidade) AS INTEGER) END AS quantidade,
         CASE WHEN regexp_like(replace(trim(preco_unitario), ',', '.'), '^-?[0-9]+([.][0-9]{1,2})?$')
              THEN CAST(replace(trim(preco_unitario), ',', '.') AS DECIMAL(10,2)) END AS preco_unitario,
         CASE WHEN regexp_like(trim(data_pedido), '^[0-9]{4}-[0-9]{2}-[0-9]{2}$') THEN trim(data_pedido)
              WHEN regexp_like(trim(data_pedido), '^[0-9]{2}/[0-9]{2}/[0-9]{4}$')
              THEN concat(substr(trim(data_pedido), 7, 4), '-', substr(trim(data_pedido), 4, 2), '-', substr(trim(data_pedido), 1, 2))
         END AS data_pedido,
         dt AS dt_chegada
  FROM ${db_raw}.itens_pedido
),
validos AS (
  SELECT *, row_number() OVER (PARTITION BY item_id ORDER BY dt_chegada) AS ordem
  FROM tipado
  WHERE quantidade > 0 AND preco_unitario > 0 AND data_pedido IS NOT NULL
    AND status_pagamento IN ('pago', 'pendente', 'cancelado')
)
SELECT categoria,
       CAST(SUM(quantidade * preco_unitario) AS DECIMAL(14,2)) AS receita_30d,
       COUNT(DISTINCT pedido_id) AS pedidos_30d,
       CAST(ROUND(SUM(quantidade * preco_unitario) / COUNT(DISTINCT pedido_id), 2) AS DECIMAL(10,2)) AS ticket_medio_pedido
FROM validos
WHERE ordem = 1
  AND data_pedido BETWEEN '${inicio}' AND '${fim}'
  AND status_pagamento <> 'cancelado'
GROUP BY categoria
ORDER BY receita_30d DESC
