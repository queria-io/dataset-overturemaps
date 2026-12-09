{{ config(materialized='ephemeral') }}

-- pipelines/places.py が書く取得したままの列名（address など）を、公開する名前に付け替える
select * rename (
    address as full_address,
    address_locality as locality,
    address_region as region
)
from {{ ref('raw_place_world') }}
