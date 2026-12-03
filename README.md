# RoadWatch GB

Explore police-reported road collisions across Great Britain from the terminal. RoadWatch imports real collision, vehicle, and casualty records into SQLite, compares hourly collision counts, and exports filtered records to CSV.

## Run in VS Code

Open this folder in VS Code, then open **Terminal → New Terminal**. You need Python 3.10 or later. The project uses Python's standard library.

```sh
python roadwatch.py import --year 2025
python roadwatch.py summary --year 2025 --areas Guildford Lancaster --cyclists
python roadwatch.py export --year 2025 --area Guildford --severity serious --output reports/guildford.csv
```

On Windows, use `py` if your terminal uses the Python launcher. On macOS or Linux, use `python3` if needed.

The first import downloads about 50 MB for the chosen year. Raw files are cached in `data/raw/` and SQLite data is stored in `data/roadwatch.sqlite3`. You can import both 2024 and 2025 into the same database. Importing a year again replaces that year's records in one transaction.

Omit `--areas` for a Great Britain summary. For another area, pass its ONS local authority code. The built-in area names refer to the Guildford and Lancaster districts. `--cyclists` includes collisions involving at least one pedal cycle and counts each collision once. `--severity` accepts `fatal`, `serious`, or `slight`. Export creates a new file and includes the recorded casualty count per collision.

## Data source

The [Department for Transport STATS19 release](https://www.gov.uk/government/statistical-data-sets/road-safety-open-data) covers police-reported personal-injury collisions on public roads. This project reports collision counts. Comparing risk across districts would also require exposure data such as journeys or distance travelled.

The source CSVs, local database, and generated reports are excluded from Git. The import command regenerates the database from the published files.
