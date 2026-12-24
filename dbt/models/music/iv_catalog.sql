select
    t.track_id,
    t.track_title,
    al.album_title,
    ar.artist_name,
    l.label_id,
    l.label_name,
    t.unit_price,
    t.cost_price
from {{ source('music', 'track') }}  t
    join {{ source('music', 'album') }}  al on t.album_id   = al.album_id
    join {{ source('music', 'artist') }} ar on al.artist_id = ar.artist_id
    join {{ source('music', 'label') }}  l  on ar.label_id  = l.label_id
