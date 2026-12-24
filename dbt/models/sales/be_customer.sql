select
    inv.customer_id,
    inv.customer_name,
    inv.email,
    count(distinct inv.invoice_id) as invoice_count,
    sum(il.quantity)               as units_bought
from {{ ref('iv_invoices') }} inv
    join {{ ref('iv_invoice_line') }} il on il.invoice_id = inv.invoice_id
group by inv.customer_id, inv.customer_name, inv.email
