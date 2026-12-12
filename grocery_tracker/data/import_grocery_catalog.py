"""Build an offline barcode index from official product-data downloads."""

from __future__ import annotations

import csv
import gzip
import sqlite3
import tempfile
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, TextIO

import typer

app = typer.Typer(help="Import offline grocery product catalogs.")
csv.field_size_limit(2_000_000)


@contextmanager
def text_rows(path: Path, member: str | None = None) -> Iterator[TextIO]:
    """Open a CSV or TSV stream without extracting its archive.

    Parameters
    ----------
    path : Path
        Plain, gzip, or ZIP source file.
    member : str | None
        ZIP member basename, when reading USDA data.

    Yields
    ------
    TextIO
        Decoded source stream.
    """
    if member is not None:
        with zipfile.ZipFile(path) as archive:
            matches = [name for name in archive.namelist() if Path(name).name == member]
            if len(matches) != 1:
                raise ValueError(f"Expected one {member} in {path}")
            with archive.open(matches[0]) as binary:
                import io

                with io.TextIOWrapper(binary, encoding="utf-8-sig", newline="") as text:
                    yield text
    elif path.suffix == ".gz":
        with gzip.open(path, "rt", encoding="utf-8-sig", newline="") as text:
            yield text
    else:
        with path.open(encoding="utf-8-sig", newline="") as text:
            yield text


def import_off(connection: sqlite3.Connection, path: Path) -> int:
    """Stream the Open Food Facts tab-separated export into the index.

    Parameters
    ----------
    connection : sqlite3.Connection
        Staging catalog database.
    path : Path
        Official CSV/TSV or gzip download.

    Returns
    -------
    int
        Number of accepted product rows.
    """
    count = 0
    with text_rows(path) as source:
        reader = csv.DictReader(source, delimiter="\t")
        if not {"code", "product_name"}.issubset(reader.fieldnames or []):
            raise ValueError("Open Food Facts export needs code and product_name")
        for row in reader:
            code = (row.get("code") or "").strip()
            name = (row.get("product_name") or "").strip()
            if not code.isdigit() or not name:
                continue
            connection.execute(
                "INSERT OR REPLACE INTO products VALUES (?, "
                "'open_food_facts', ?, ?, ?, ?, ?)",
                (
                    code,
                    name[:250],
                    (row.get("abbreviated_product_name") or "")[:150],
                    (row.get("generic_name") or "")[:150],
                    (row.get("brands") or "")[:150],
                    (row.get("quantity") or "")[:80],
                ),
            )
            count += 1
            if count % 10_000 == 0:
                connection.commit()
    connection.commit()
    return count


def import_usda(connection: sqlite3.Connection, path: Path) -> int:
    """Join USDA branded foods with descriptions inside a local staging DB.

    Parameters
    ----------
    connection : sqlite3.Connection
        Staging catalog database.
    path : Path
        Official branded-food CSV ZIP.

    Returns
    -------
    int
        Number of accepted branded product rows.
    """
    connection.execute("CREATE TABLE food_names (fdc_id TEXT PRIMARY KEY, name TEXT)")
    with text_rows(path, "food.csv") as source:
        reader = csv.DictReader(source)
        if not {"fdc_id", "description"}.issubset(reader.fieldnames or []):
            raise ValueError("USDA food.csv needs fdc_id and description")
        for row in reader:
            connection.execute(
                "INSERT OR REPLACE INTO food_names VALUES (?, ?)",
                ((row.get("fdc_id") or ""), (row.get("description") or "")[:250]),
            )
    connection.commit()
    count = 0
    with text_rows(path, "branded_food.csv") as source:
        reader = csv.DictReader(source)
        if not {"fdc_id", "gtin_upc"}.issubset(reader.fieldnames or []):
            raise ValueError("USDA branded_food.csv needs fdc_id and gtin_upc")
        for row in reader:
            code = (row.get("gtin_upc") or "").strip()
            if not code.isdigit():
                continue
            found = connection.execute(
                "SELECT name FROM food_names WHERE fdc_id = ?", (row.get("fdc_id"),)
            ).fetchone()
            if not found or not found[0]:
                continue
            connection.execute(
                "INSERT OR REPLACE INTO products VALUES (?, 'usda', ?, '', '', ?, ?)",
                (
                    code,
                    found[0],
                    (row.get("brand_name") or row.get("brand_owner") or "")[:150],
                    (row.get("package_weight") or "")[:80],
                ),
            )
            count += 1
            if count % 10_000 == 0:
                connection.commit()
    connection.execute("DROP TABLE food_names")
    connection.commit()
    return count


def build_catalog(
    data_dir: Path, off: Path | None, usda: Path | None
) -> dict[str, int]:
    """Atomically replace the local catalog after successful imports.

    Parameters
    ----------
    data_dir : Path
        Persistent Grocery Tracker data directory.
    off : Path | None
        Open Food Facts export.
    usda : Path | None
        USDA branded CSV ZIP.

    Returns
    -------
    dict[str, int]
        Imported row counts by source.
    """
    if off is None and usda is None:
        raise ValueError("Supply at least one catalog download")
    data_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=data_dir, prefix="catalog-import-") as work:
        staging = Path(work) / "catalog.sqlite"
        with sqlite3.connect(staging) as connection:
            connection.execute(
                "CREATE TABLE products (code TEXT NOT NULL, source TEXT NOT NULL, "
                "name TEXT NOT NULL, short_name TEXT NOT NULL, "
                "generic_name TEXT NOT NULL, brand TEXT NOT NULL, "
                "quantity TEXT NOT NULL, PRIMARY KEY (code, source))"
            )
            counts = {
                "open_food_facts": import_off(connection, off) if off else 0,
                "usda": import_usda(connection, usda) if usda else 0,
            }
        staging.replace(data_dir / "catalog.sqlite")
    return counts


@app.command()
def main(
    data_dir: Annotated[
        Path, typer.Option(help="Persistent Grocery Tracker data directory.")
    ],
    off: Annotated[
        Path | None, typer.Option(help="Open Food Facts CSV/TSV gzip file.")
    ] = None,
    usda: Annotated[
        Path | None, typer.Option(help="USDA Branded CSV ZIP file.")
    ] = None,
) -> None:
    """Create a local index without connecting the app to the Internet.

    Parameters
    ----------
    data_dir : Path
        Persistent data directory.
    off : Path | None
        Open Food Facts download.
    usda : Path | None
        USDA branded download.
    """
    import json

    typer.echo(json.dumps(build_catalog(data_dir, off, usda), sort_keys=True))


if __name__ == "__main__":
    app()
