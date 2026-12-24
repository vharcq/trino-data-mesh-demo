{{ config(materialized='table') }}
select
    label_id,
    label_name,
    sum(quantity)                             as units_sold,
    sum(quantity * unit_price)                as revenue,
    sum(quantity * (unit_price - cost_price)) as margin
from {{ ref('iv_sales') }}
group by label_id, label_name
