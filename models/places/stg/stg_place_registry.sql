{# GERS の台帳の ID ごとの日付。リリース名（YYYY-MM-DD.N）を日付にする #}

select
    id,
    strptime(split_part(first_seen, '.', 1), '%Y-%m-%d')::date as first_seen_date,
    strptime(split_part(last_changed, '.', 1), '%Y-%m-%d')::date as last_changed_date
from {{ ref('raw_place_registry') }}
