{# 読んだファイルの一覧を型付けする #}

select
    url as source_url,
    page_url,
    bytes,
    cast(retrieved_at as timestamptz) as retrieved_at,
    etag,
    cast(last_modified as timestamptz) as last_modified
from {{ ref('raw_place_source_file') }}
