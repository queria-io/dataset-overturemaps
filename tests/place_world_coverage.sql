-- 日本国外の地点と、配布元を追跡する列が揃っていることを確認する。
with coverage as (
    select
        count(*) filter (where country = 'JP') as japan,
        count(*) filter (where country <> 'JP') as outside_japan,
        count(distinct release) as releases,
        count(*) filter (where release is null or source_url is null) as missing_provenance
    from {{ ref('world_places') }}
)
select * from coverage
where japan = 0 or outside_japan = 0 or releases <> 1 or missing_provenance > 0
