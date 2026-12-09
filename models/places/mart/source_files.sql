{# 読んだファイルの一覧。1 行が 1 つのファイル。place・world_places の source_url がこの表の source_url に当たる #}

select *
from {{ ref('stg_place_source_file') }}
order by source_url
