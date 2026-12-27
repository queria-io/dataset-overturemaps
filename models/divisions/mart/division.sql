{# 日本の行政区画に地方公共団体コードを付けたもの。1行が1区画。
   Overture の区画はコードを持たないので、都道府県名と市区町村名を総務省の一覧（Queria の
   lg_code、stg_lg_code）と照合する。

   市区町村にあたる区画は subtype = locality（市町村・東京の特別区）と macrohood（政令市の区）。
   locality には郡や大字・字（class = hamlet）も混ざっているが、照合のキーが一覧の名前と
   一致するものだけが残るので、ここでは絞らない。郡は階層の途中に挟まるので、親をたどる
   ときに飛ばす（「上川郡(石狩国)」のように旧国名の付くものがある）。

   町丁・字にはそれ自身のコードは無いので、階層をさかのぼって最初にコードが付いた区画の
   コードを入れる。政令市の区の中の町丁なら区のコードになる。

   Overture に日本語名の区画のポリゴンが無い市区町村（箱根町）がある。geoBoundaries 由来の
   county は全国の市区町村の範囲を持つが、名前がローマ字なので一覧と照合できない。ポリゴンのある
   市区町村とほとんど重ならない county が同じ都道府県に 1 つだけ残り、ポリゴンの無い市区町村も 1 つだけの
   とき、その 2 つを同じ市区町村とする。 #}

{% set gun = "'郡(\\(.*\\))?$'" %}

with division as (
    select * from {{ ref('stg_division') }}
),

lg_code as (
    -- 「保土ケ谷区」と「保土ヶ谷区」のような小書きの揺れは stg_lg_code で畳んである。区画の側はここで畳む。
    -- 梼原町と飛騨市は Overture が「檮原町」「飛驒市」と書くので、これも一覧の字体に合わせる
    select *
    from {{ ref('stg_lg_code') }}
    -- 北方領土の 6 村は Overture に区画が無く、国後島の泊村は北海道の泊村と名前が重なる
    where not (code_type = 'municipality' and local_government_code between '016951' and '017001')
),

candidate as (
    select
        division_id,
        prefecture,
        -- 政令市の区は一覧で「札幌市中央区」と市の名前から書くので、郡でない親の名前を前に付ける
        translate(
            coalesce(list_filter(hierarchy[1:-2], lambda h: h.subtype = 'locality' and not regexp_matches(h.name, {{ gun }}))[-1].name, '')
                || name,
            'ヶヵ檮驒', 'ケカ梼騨') as city
    from division
    where subtype in ('locality', 'macrohood')
      and not regexp_matches(name, {{ gun }})
),

named_municipality as (
    select candidate.division_id, lg_code.local_government_code
    from candidate
    join lg_code using (prefecture, city)
    where lg_code.code_type in ('municipality', 'ward')
    -- 同じ都道府県に同じ名前の市区町村は無いはずだが、あれば付けない
    qualify count(*) over (partition by candidate.division_id) = 1
),

municipality_land as (
    select lg_code.prefecture, named_municipality.local_government_code, area.geometry
    from named_municipality
    join lg_code using (local_government_code)
    join {{ ref('stg_division_area') }} as area using (division_id)
    where area.is_land
),

municipality_without_land as (
    select prefecture, local_government_code
    from lg_code
    where code_type = 'municipality'
      and local_government_code not in (select local_government_code from municipality_land)
    qualify count(*) over (partition by prefecture) = 1
),

remaining_county as (
    -- 隣の市区町村とは境界線の描き方の違いで少し重なるので、面積の半分を境にする
    select division.division_id, municipality_without_land.local_government_code
    from division
    join municipality_without_land using (prefecture)
    join {{ ref('stg_division_area') }} as county
        on county.division_id = division.division_id and county.is_land
    left join municipality_land
        on municipality_land.prefecture = division.prefecture
        and st_intersects(county.geometry, municipality_land.geometry)
    where division.subtype = 'county'
    group by division.division_id, municipality_without_land.local_government_code
    having coalesce(sum(st_area(st_intersection(county.geometry, municipality_land.geometry))), 0)
        < 0.5 * any_value(st_area(county.geometry))
    qualify count(*) over (partition by municipality_without_land.local_government_code) = 1
),

municipality as (
    select * from named_municipality
    union all
    select * from remaining_county
),

representative as (
    -- 同じ市区町村が点だけの区画とポリゴンを持つ区画の 2 行で載っていることがある（利尻町など）。
    -- is_municipality はポリゴンのある方の 1 行だけに付け、GERS ID と市区町村コードを 1 対 1 にする。
    -- 下の町丁へのコードの引き継ぎは、どちらの行の下にあっても効くよう municipality を使う
    select municipality.division_id
    from municipality
    left join (select distinct division_id from {{ ref('stg_division_area') }}) as area using (division_id)
    qualify row_number() over (
        partition by municipality.local_government_code
        order by area.division_id is not null desc, municipality.division_id
    ) = 1
),

ancestor as (
    select division_id, unnest(hierarchy).division_id as ancestor_id, generate_subscripts(hierarchy, 1) as depth
    from division
),

nearest as (
    select ancestor.division_id, arg_max(municipality.local_government_code, ancestor.depth) as local_government_code
    from ancestor
    join municipality on municipality.division_id = ancestor.ancestor_id
    group by ancestor.division_id
)

select
    division.division_id,
    division.subtype,
    division.class,
    division.name,
    division.name_en,
    division.prefecture,
    prefecture.prefecture_code,
    nearest.local_government_code,
    representative.division_id is not null as is_municipality,
    division.parent_division_id,
    array_to_string(list_transform(division.hierarchy[2:], lambda h: h.name), ' > ') as hierarchy_names,
    division.population,
    division.wikidata,
    st_x(division.geometry) as longitude,
    st_y(division.geometry) as latitude,
    {{ jis_mesh1('st_x(division.geometry)', 'st_y(division.geometry)') }} as mesh_80km_code,
    {{ jis_mesh2('st_x(division.geometry)', 'st_y(division.geometry)') }} as mesh_10km_code,
    division.geometry,
    division.release
from division
left join lg_code as prefecture
    on prefecture.code_type = 'prefecture' and prefecture.prefecture = division.prefecture
left join nearest using (division_id)
left join representative using (division_id)
order by mesh_10km_code, division.division_id
