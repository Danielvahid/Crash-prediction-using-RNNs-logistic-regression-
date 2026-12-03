import argparse
import csv
import shutil
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

DATA_URL = "https://data.dft.gov.uk/road-accidents-safety-data"
YEARS = (2024, 2025)
AREAS = {"guildford": "E07000209", "lancaster": "E07000121"}
SEVERITIES = {"fatal": 1, "serious": 2, "slight": 3}
TABLES = {
    "collision": (
        "collision_index", "collision_year", "date", "time",
        "local_authority_ons_district", "collision_severity",
        "latitude", "longitude",
    ),
    "vehicle": ("collision_index", "vehicle_reference", "vehicle_type"),
    "casualty": ("collision_index", "casualty_reference", "casualty_severity"),
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS collision (
    collision_index TEXT PRIMARY KEY,
    collision_year INTEGER NOT NULL,
    date TEXT, time TEXT, local_authority_ons_district TEXT,
    collision_severity INTEGER, latitude REAL, longitude REAL
);
CREATE TABLE IF NOT EXISTS vehicle (
    collision_index TEXT REFERENCES collision ON DELETE CASCADE,
    vehicle_reference INTEGER, vehicle_type INTEGER,
    PRIMARY KEY (collision_index, vehicle_reference)
);
CREATE TABLE IF NOT EXISTS casualty (
    collision_index TEXT REFERENCES collision ON DELETE CASCADE,
    casualty_reference INTEGER, casualty_severity INTEGER,
    PRIMARY KEY (collision_index, casualty_reference)
);
CREATE INDEX IF NOT EXISTS collision_year_area
ON collision (collision_year, local_authority_ons_district);
"""


def download(year, table, data_dir):
    data_dir.mkdir(parents=True, exist_ok=True)
    filename = f"dft-road-casualty-statistics-{table}-{year}.csv"
    path = data_dir / filename
    if path.exists():
        return path

    print(f"Downloading {table} data for {year}...", file=sys.stderr)
    with NamedTemporaryFile(dir=data_dir, delete=False) as output:
        temporary_path = Path(output.name)
    try:
        with urlopen(f"{DATA_URL}/{filename}", timeout=60) as response:
            with temporary_path.open("wb") as output:
                shutil.copyfileobj(response, output)
        temporary_path.replace(path)
    finally:
        temporary_path.unlink(missing_ok=True)
    return path


def csv_rows(path, columns, expected_year=None):
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        missing = set(columns) - set(reader.fieldnames or ())
        if missing:
            raise ValueError(f"{path.name} lacks columns: {', '.join(sorted(missing))}")
        for row in reader:
            if expected_year is not None and row["collision_year"] != str(expected_year):
                raise ValueError(f"{path.name}, line {reader.line_num}: expected year {expected_year}.")
            yield tuple(row[column] or None for column in columns)


def import_year(database, year, data_dir):
    files = {table: download(year, table, data_dir) for table in TABLES}
    database.executescript(SCHEMA)
    with database:
        database.execute("DELETE FROM collision WHERE collision_year = ?", (year,))
        for table, columns in TABLES.items():
            placeholders = ", ".join("?" for _ in columns)
            database.executemany(
                f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({placeholders})",
                csv_rows(files[table], columns, year if table == "collision" else None),
            )
        count = database.execute(
            "SELECT COUNT(*) FROM collision WHERE collision_year = ?", (year,)
        ).fetchone()[0]
        if not count:
            raise ValueError(f"The collision file for {year} is empty.")
    print(f"Imported {count:,} collisions for {year}.")


def collision_filter(args, area):
    conditions = ["c.collision_year = ?"]
    parameters = [args.year]
    if area:
        conditions.append("c.local_authority_ons_district = ?")
        parameters.append(AREAS.get(area.lower(), area.upper()))
    if args.severity:
        conditions.append("c.collision_severity = ?")
        parameters.append(SEVERITIES[args.severity])
    if args.cyclists:
        conditions.append(
            """EXISTS (
                SELECT 1 FROM vehicle v
                WHERE v.collision_index = c.collision_index AND v.vehicle_type = 1
            )"""
        )
    return " AND ".join(conditions), parameters


def summarize(database, args):
    counts_by_area = {}
    for area in args.areas or [None]:
        where, parameters = collision_filter(args, area)
        rows = database.execute(
            f"""SELECT CASE WHEN substr(c.time, 1, 2) BETWEEN '00' AND '23'
                           THEN substr(c.time, 1, 2) ELSE 'Unknown' END AS hour,
                       COUNT(*) AS collisions
                FROM collision c
                WHERE {where}
                GROUP BY hour""",
            parameters,
        )
        counts_by_area[area or "Great Britain"] = dict(rows)

    labels = list(counts_by_area)
    width = max(14, *(len(label) + 2 for label in labels))
    print(f"{'Hour':<10}" + "".join(f"{label:>{width}}" for label in labels))
    hours = [f"{hour:02d}" for hour in range(24)]
    if any("Unknown" in counts for counts in counts_by_area.values()):
        hours.append("Unknown")
    for hour in hours:
        print(f"{hour:<10}" + "".join(
            f"{counts.get(hour, 0):>{width},}" for counts in counts_by_area.values()
        ))
    print(f"{'Total':<10}" + "".join(
        f"{sum(counts.values()):>{width},}" for counts in counts_by_area.values()
    ))


def export(database, args):
    where, parameters = collision_filter(args, args.area)
    rows = database.execute(
        f"""SELECT c.*, (SELECT COUNT(*) FROM casualty a
                         WHERE a.collision_index = c.collision_index) AS casualties
            FROM collision c
            WHERE {where}
            ORDER BY c.collision_index""",
        parameters,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", newline="", encoding="utf-8") as output:
        writer = csv.writer(output)
        writer.writerow(column[0] for column in rows.description)
        writer.writerows(rows)
    print(f"Exported collision records to {args.output}.")


def parse_args():
    parser = argparse.ArgumentParser(description="Explore reported road collisions in Great Britain.")
    parser.add_argument("--db", type=Path, default=Path("data/roadwatch.sqlite3"))
    commands = parser.add_subparsers(dest="command", required=True)

    load = commands.add_parser("import", help="Download and load official STATS19 CSVs")
    load.add_argument("--year", type=int, choices=YEARS, required=True)
    load.add_argument("--data-dir", type=Path, default=Path("data/raw"))

    summary = commands.add_parser("summary", help="Show hourly collision counts")
    summary.add_argument("--areas", nargs="+", metavar="AREA")
    report = commands.add_parser("export", help="Write matching collision records to CSV")
    report.add_argument("--area")
    report.add_argument("--output", type=Path, required=True)
    for command in (summary, report):
        command.add_argument("--year", type=int, choices=YEARS, required=True)
        command.add_argument("--severity", choices=SEVERITIES)
        command.add_argument("--cyclists", action="store_true", help="Include collisions involving a pedal cycle")
    return parser.parse_args()


def main():
    args = parse_args()
    try:
        if args.command == "import":
            args.db.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(args.db)) as database:
                database.execute("PRAGMA foreign_keys = ON")
                import_year(database, args.year, args.data_dir)
        else:
            if not args.db.is_file():
                raise ValueError(f"Import {args.year} before querying it.")
            database_uri = f"{args.db.resolve().as_uri()}?mode=ro"
            with closing(sqlite3.connect(database_uri, uri=True)) as database:
                imported = database.execute(
                    "SELECT 1 FROM collision WHERE collision_year = ? LIMIT 1",
                    (args.year,),
                ).fetchone()
                if not imported:
                    raise ValueError(f"Import {args.year} before querying it.")
                if args.command == "summary":
                    summarize(database, args)
                else:
                    export(database, args)
    except (OSError, ValueError, sqlite3.Error) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
