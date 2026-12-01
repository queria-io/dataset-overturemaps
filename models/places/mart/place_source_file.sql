{# 読んだファイルの一覧。1 行が 1 つのファイル。place の source_url がこの表の url に当たる #}

{{ config(alias='source_file') }}

select *
from {{ ref('stg_place_source_file') }}
order by url
