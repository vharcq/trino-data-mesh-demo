select
    il.line_id,
    il.invoice_id,
    inv.customer_id,
    il.track_id,
    il.quantity
from {{ source('sales', 'invoice_line') }} il
    left join {{ source('sales', 'invoice') }} inv on il.invoice_id = inv.invoice_id
