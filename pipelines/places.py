"""Overture Maps の places テーマから日本と世界の POI を取り出す。

Overture は月1回ほどリリースを出し、古いリリースは数か月で配布元から消える。
版を固定すると取れなくなるので、毎回バケットを一覧して最新のリリースを使う。

配布元は匿名で読める S3（us-west-2）の GeoParquet。bbox の列で絞ると
DuckDB が行グループの統計で読み飛ばすので、全世界のファイルを落とさずに済む。
bbox には韓国・ロシア極東・中国の一部が入るので、住所の国コードで日本に絞る。
列は Overture のスキーマのまま全部残し、平坦化は dbt のマートで行う。

出力:
- data/places/place.parquet（1行 = 1 POI）。各行は読んだファイルの URL を source_url に持つ
- data/places/place_world.parquet（配布範囲全体）。地図と検索に使う列、提供元、リリースを持つ
- data/places/place_registry.parquet（1行 = 日本の範囲の places の GERS ID）。GERS の台帳（registry）から、
  ID が初めて現れたリリース・最後に変わったリリースを取る。台帳は 2025-06-25 のリリースから
- data/places/source_file.parquet（1行 = 読んだリリースの 1 ファイル）。S3 の一覧の URL・サイズ・ETag・
  更新日時を書く。sha256 は保存しない

データソース: Overture Maps Foundation
https://docs.overturemaps.org/guides/places/
"""

import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote
from urllib.request import Request, urlopen
from xml.etree import ElementTree

import duckdb

from shared.fetch import download, replacing

logger = logging.getLogger("pipelines")

USER_AGENT = "dataset-overturemaps (+https://github.com/queria-io/dataset-overturemaps)"

BUCKET = "overturemaps-us-west-2"
REGION = "us-west-2"
BUCKET_URL = f"https://{BUCKET}.s3.{REGION}.amazonaws.com"
LIST_URL = f"{BUCKET_URL}/?list-type=2&prefix=release/&delimiter=/"
PAGE_URL = "https://docs.overturemaps.org/guides/places/"

# リリース名は YYYY-MM-DD.N。.N は同じ日の再リリース
RELEASE_PATTERN = re.compile(r"^release/(\d{4}-\d{2}-\d{2}\.\d+)/$")

# 日本の外接矩形。端は沖ノ鳥島 北緯 20.42 / 択捉島 北緯 45.55 /
# 与那国島 東経 122.93 / 南鳥島 東経 153.98
JAPAN_BBOX = {"xmin": 122.0, "xmax": 154.5, "ymin": 20.0, "ymax": 46.0}

OUTPUT_DIR = Path("data/places")


def latest_release() -> str:
    request = Request(LIST_URL, headers={"User-Agent": USER_AGENT})
    with urlopen(request, timeout=60) as response:
        root = ElementTree.fromstring(response.read())
    namespace = {"s3": root.tag.split("}")[0].strip("{")}
    releases = [
        match.group(1)
        for prefix in root.iterfind("s3:CommonPrefixes/s3:Prefix", namespace)
        if (match := RELEASE_PATTERN.match(prefix.text or ""))
    ]
    if not releases:
        raise RuntimeError(f"no release found in {LIST_URL}")
    # .N は文字列で比べると .10 が .9 より前に来るので、数として比べる
    return max(releases, key=lambda name: (name.split(".")[0], int(name.split(".")[1])))


def connect_overture() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    for extension in ("httpfs", "spatial"):
        con.install_extension(extension)
        con.load_extension(extension)
    con.execute(f"SET s3_region = '{REGION}'")
    # 匿名で読む。認証情報を探しに行かせない
    con.execute(f"CREATE SECRET overture (TYPE s3, PROVIDER config, REGION '{REGION}')")
    return con


def list_files(prefix: str) -> list[dict]:
    """S3 の prefix の下のファイルを、source_file の行（url・bytes・etag・last_modified）にして返す。"""
    rows, token = [], None
    while True:
        url = f"{BUCKET_URL}/?list-type=2&prefix={quote(prefix)}"
        if token:
            url += f"&continuation-token={quote(token)}"
        with urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=60) as response:
            root = ElementTree.fromstring(response.read())
        ns = {"s3": root.tag.split("}")[0].strip("{")}
        retrieved_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        for item in root.iterfind("s3:Contents", ns):
            key = item.findtext("s3:Key", namespaces=ns)
            if not key.endswith(".parquet"):
                continue
            rows.append(
                {
                    "url": f"{BUCKET_URL}/{key}",
                    "page_url": PAGE_URL,
                    "bytes": int(item.findtext("s3:Size", namespaces=ns)),
                    "retrieved_at": retrieved_at,
                    "etag": item.findtext("s3:ETag", namespaces=ns),
                    "last_modified": item.findtext("s3:LastModified", namespaces=ns),
                }
            )
        token = root.findtext("s3:NextContinuationToken", namespaces=ns)
        if not token:
            return rows


def write_source_files(rows: list[dict], output: Path) -> None:
    lines = output.with_suffix(".jsonl")
    lines.write_text("".join(json.dumps(r) + "\n" for r in rows))
    columns = {"url": "VARCHAR", "page_url": "VARCHAR", "bytes": "BIGINT", "retrieved_at": "VARCHAR", "etag": "VARCHAR", "last_modified": "VARCHAR"}
    with duckdb.connect() as con:
        con.execute(
            f"COPY (SELECT * FROM read_json('{lines}', format = 'newline_delimited', columns = {columns}) ORDER BY url) "
            f"TO '{output}'"
        )
    lines.unlink()


def extract_places(release: str, output: Path) -> int:
    source = f"s3://{BUCKET}/release/{release}/theme=places/type=place/*.parquet"
    con = connect_overture()

    # filename は s3://<bucket>/<key>。source_file の url と同じ https の URL にする
    con.execute(
        f"""
        COPY (
            SELECT * EXCLUDE (filename), '{release}' AS release,
                '{BUCKET_URL}/' || filename[len('s3://{BUCKET}/') + 1:] AS source_url
            FROM read_parquet('{source}', hive_partitioning = false, filename = true)
            WHERE bbox.xmin BETWEEN {JAPAN_BBOX['xmin']} AND {JAPAN_BBOX['xmax']}
              AND bbox.ymin BETWEEN {JAPAN_BBOX['ymin']} AND {JAPAN_BBOX['ymax']}
              AND addresses[1].country = 'JP'
        ) TO '{output}' (FORMAT parquet, COMPRESSION zstd)
        """
    )
    return con.execute(f"SELECT count(*) FROM '{output}'").fetchone()[0]


def extract_place_registry(output: Path) -> int:
    """GERS の台帳から、日本の範囲にある places の ID の行を取り出す。

    台帳は全テーマの ID が 1 つの表（約 35 億行）にあり、bbox にも id にも統計が無いので全体を読む。
    今のリリースに無い ID は path と bbox が空なので、ここには入らない。
    """
    urls = [row["url"] for row in list_files("registry/")]
    if not urls:
        raise RuntimeError("no file in the GERS registry")
    con = connect_overture()
    # 読む時間の大半は応答待ちなので、コアの数より多く並べて読む
    con.execute("SET threads = 16")
    con.execute(
        f"""
        COPY (
            SELECT id, version, first_seen, last_seen, last_changed
            FROM read_parquet({urls})
            WHERE path LIKE 'theme=places/%'
              AND bbox.xmin BETWEEN {JAPAN_BBOX['xmin']} AND {JAPAN_BBOX['xmax']}
              AND bbox.ymin BETWEEN {JAPAN_BBOX['ymin']} AND {JAPAN_BBOX['ymax']}
            ORDER BY id
        ) TO '{output}' (FORMAT parquet, COMPRESSION zstd)
        """
    )
    return con.execute(f"SELECT count(*) FROM '{output}'").fetchone()[0]


def extract_world_places(
    con: duckdb.DuckDBPyConnection, release: str, sources: dict[str, str], output: Path
) -> int:
    if not sources:
        raise RuntimeError(f"release {release} has no place files")

    # 国コードが無い行も残す。座標は住所ではなく Overture の点から取る。
    return con.execute(
        """
        COPY (
            SELECT
                id,
                addresses[1].country AS country,
                st_x(geometry) AS longitude,
                st_y(geometry) AS latitude,
                names.primary AS name,
                basic_category,
                taxonomy.primary AS taxonomy_primary,
                confidence,
                operating_status,
                brand.names.primary AS brand_name,
                addresses[1].freeform AS address,
                addresses[1].locality AS address_locality,
                addresses[1].region AS address_region,
                addresses[1].postcode AS postal_code,
                websites,
                phones,
                sources,
                $release AS release,
                map_extract_value(map($inputs, $urls), filename) AS source_url
            FROM read_parquet($inputs, hive_partitioning = false, filename = true)
        ) TO $output (FORMAT parquet, COMPRESSION zstd)
        """,
        {"release": release, "inputs": list(sources), "urls": list(sources.values()), "output": str(output)},
    ).fetchone()[0]


def download_world_places(release: str, files: list[dict], output: Path) -> int:
    # 世界表は全行を読む。リモート Parquet への細かい範囲要求を避けるため、
    # 配布ファイルを一時ディレクトリに取得してから必要な列を取り出す。
    with TemporaryDirectory(prefix="overture-world-", dir=output.parent) as directory:
        inputs = {str(Path(directory).resolve() / f"{i}.parquet"): file for i, file in enumerate(files)}

        def fetch_file(item: tuple[str, dict]) -> None:
            path, file = item
            size = download(file["url"], Path(path), user_agent=USER_AGENT, timeout=120)
            if size != file["bytes"]:
                raise RuntimeError(f"expected {file['bytes']} bytes, got {size} from {file['url']}")

        with ThreadPoolExecutor(max_workers=4) as executor:
            list(executor.map(fetch_file, inputs.items()))

        urls = {path: file["url"] for path, file in inputs.items()}
        with connect_overture() as con, replacing(output) as partial:
            return extract_world_places(con, release, urls, partial)


def download_places(release: str) -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    files = list_files(f"release/{release}/theme=places/type=place/")
    write_source_files(files, OUTPUT_DIR / "source_file.parquet")
    rows = extract_places(release, OUTPUT_DIR / "place.parquet")
    logger.info("places: %d rows", rows)
    if rows == 0:
        raise RuntimeError(f"release {release} has no place in Japan")

    registry_rows = extract_place_registry(OUTPUT_DIR / "place_registry.parquet")
    logger.info("places registry: %d rows", registry_rows)
    if registry_rows < rows:
        raise RuntimeError(f"the GERS registry has fewer places ({registry_rows}) than the Japan extract ({rows})")

    world_rows = download_world_places(release, files, OUTPUT_DIR / "place_world.parquet")
    logger.info("places world: %d rows", world_rows)
    if world_rows <= rows:
        raise RuntimeError(f"release {release} has no additional places outside the Japan extract")

