{# GERS の台帳の、日本の範囲にある places の ID (data/places/place_registry.parquet、pipelines/places.py が書く)。取得したままの形 #}

select * from read_parquet('data/places/place_registry.parquet')
