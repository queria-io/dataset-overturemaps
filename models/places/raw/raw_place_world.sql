{{ config(materialized='ephemeral') }}

select * replace ({{ without_crs() }})
from read_parquet('data/places/place_world.parquet')
