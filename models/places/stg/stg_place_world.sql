{{ config(materialized='ephemeral') }}

select * from {{ ref('raw_place_world') }}
