import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from pipelines.places import download_world_places


class TestWorldPlaces(unittest.TestCase):
    def test_staged_files_keep_source_urls_and_country(self):
        with TemporaryDirectory() as directory, duckdb.connect() as con:
            root = Path(directory)
            con.execute("INSTALL spatial")
            con.execute("LOAD spatial")
            files = []
            for country, place_id in (("JP", "tokyo"), ("TW", "taipei"), (None, "unknown")):
                source = root / f"{place_id}.parquet"
                con.execute(
                    """
                    COPY (
                        SELECT $id AS id, st_point(135, 35) AS geometry,
                            [{'country': $country::varchar, 'freeform': '', 'locality': '',
                              'region': '', 'postcode': ''}] AS addresses,
                            {'primary': $id} AS names, 'restaurant' AS basic_category,
                            {'primary': 'restaurant'} AS taxonomy, 1.0 AS confidence,
                            'open' AS operating_status, {'names': {'primary': ''}} AS brand,
                            []::varchar[] AS websites, []::varchar[] AS phones,
                            [{'dataset': 'test'}] AS sources
                    ) TO $output (FORMAT parquet)
                    """,
                    {"id": place_id, "country": country, "output": str(source)},
                )
                files.append({"url": source.as_uri(), "bytes": source.stat().st_size})

            output = root / "world.parquet"
            release = "2026-11-18.0"
            self.assertEqual(download_world_places(release, files, output), 3)
            rows = con.execute(
                "SELECT id, country, release, source_url FROM read_parquet(?)", [str(output)]
            ).fetchall()
            self.assertCountEqual(rows, [
                ("tokyo", "JP", release, files[0]["url"]),
                ("taipei", "TW", release, files[1]["url"]),
                ("unknown", None, release, files[2]["url"]),
            ])

            with self.assertRaisesRegex(RuntimeError, "expected .* bytes"):
                download_world_places(release, [files[0] | {"bytes": 0}], output)
            self.assertEqual(con.execute("SELECT count(*) FROM read_parquet(?)", [str(output)]).fetchone()[0], 3)
            self.assertFalse(list(root.glob("overture-world-*")))
