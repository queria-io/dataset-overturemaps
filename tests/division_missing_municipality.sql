{# 区画にコードの付かなかった市区町村と政令市の区を、警告に出す。Overture のリリースによって区画の名前の字体が
   変わったりポリゴンが無くなったりすると、その地域の施設や建物にもコードが付かなくなる。
   Overture が直るまで公開を止めないよう、ビルドは落とさない。北方領土の 6 村は照合から外している。 #}

{{ config(severity='warn') }}

select lg_code.local_government_code, lg_code.prefecture, lg_code.city
from {{ ref('stg_lg_code') }} as lg_code
where lg_code.code_type in ('municipality', 'ward')
  and not (lg_code.code_type = 'municipality' and lg_code.local_government_code between '016951' and '017001')
  and lg_code.local_government_code not in (
      select local_government_code
      from {{ ref('division') }}
      where is_municipality
  )
