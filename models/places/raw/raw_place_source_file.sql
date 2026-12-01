{# 読んだリリースのファイルの一覧 (data/places/source_file.parquet、pipelines/places.py が S3 の一覧から書く)。取得したままの形 #}

select * from read_parquet('data/places/source_file.parquet')
