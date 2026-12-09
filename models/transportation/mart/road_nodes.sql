{# 道路網の節点（交差点と道の端）。road_edges の from_node / to_node が指す。
   node_id は 2 次メッシュ順に振り直した整数で、Overture の版が変わると振り直しになる。 #}

with node as (
    select * from {{ ref('stg_connector') }}
)

select
    -- 到達圏の計算が読む列 (2 次メッシュ・節点・経緯度) を先頭に続けて並べ、往復を減らす
    {{ jis_mesh2('longitude', 'latitude') }} as mesh_10km_code,
    row_number() over (order by {{ jis_mesh2('longitude', 'latitude') }}, gers_id) as node_id,
    longitude,
    latitude,
    gers_id,
    {{ jis_mesh1('longitude', 'latitude') }} as mesh_80km_code,
    geometry
from node
order by node_id
