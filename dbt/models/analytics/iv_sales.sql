select
    il.invoice_id,
    inv.customer_id,
    inv.customer_name,
    cat.track_title,
    cat.label_id,
    cat.label_name,
    cat.unit_price,
    cat.cost_price,
    il.quantity
from {{ ref('iv_invoice_line') }} il
    join {{ ref('iv_invoices') }} inv on il.invoice_id = inv.invoice_id
    join {{ ref('iv_catalog') }}  cat on il.track_id   = cat.track_id
