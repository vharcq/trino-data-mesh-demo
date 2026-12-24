select
    i.invoice_id,
    i.customer_id,
    c.customer_name,
    c.email
from {{ source('sales', 'invoice') }} i
    join {{ source('sales', 'customer') }} c on i.customer_id = c.customer_id
