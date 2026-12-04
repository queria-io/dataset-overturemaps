{{ config(materialized='ephemeral') }}

select *
from read_parquet('data/places/place_world.parquet')
