{# geometry の列から座標系の指定を外す。select * replace ({{ without_crs() }}) のように使う。
   Overture の GeoParquet は座標系を OGC:CRS84 と書いている。そのまま Parquet に書き出すと、
   ブラウザの DuckDB (WASM) は spatial 拡張を読み込んだあとにそのファイルを開けない (stoi: no conversion)。
   この列から作る点や面積の列にも同じ指定が付くので、取り込む raw で外す。
   座標の値と並び (経度, 緯度) は変わらない。 #}
{% macro without_crs(column='geometry') -%}
{{ column }}::geometry as geometry
{%- endmacro %}
