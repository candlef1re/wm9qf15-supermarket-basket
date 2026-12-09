# Supermarket Basket Analytics

A Python command-line application for the WM9QF-15 supermarket basket coursework. It imports the course dataset into SQLite, lets you search and edit purchases, and produces basket summaries, charts and related-item rankings.

## Quick start

1. Clone or download this repository and open a terminal at its root.
2. Copy the course file `Supermarket_dataset_PAI.csv` into `supermarket_basket_basic/`. You can also keep it elsewhere and pass its full path to `--csv`.
3. Run the following commands with Python 3.11 or later.

```text
cd supermarket_basket_basic
python -m venv .venv
```

On Windows (PowerShell):

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py --csv Supermarket_dataset_PAI.csv
```

On macOS or Linux, use `python3` to create the virtual environment if `python` is unavailable, then run:

```bash
./.venv/bin/python -m pip install -r requirements.txt
./.venv/bin/python main.py --csv Supermarket_dataset_PAI.csv
```

The menu opens after import. Use **1** to import from a different path, **4** to check the dataset totals, or **0** to exit. On later runs, omit `--csv` to reopen the existing database. The app asks before replacing purchases, including manual edits.

SQLite stores data in `data/baskets.sqlite3` by default. Charts and CSV files go under `output/`. Relative paths are resolved from your working directory. Edit `config.json` to change the defaults, or pass `--database data/practice.sqlite3 --output output/practice` for a single run.

## Menu

| Option | What it does |
| --- | --- |
| 1 | Import or refresh the CSV and show how many rows were rejected, repeated or standardised. |
| 2 | Search by member, exact item name and inclusive date range. Shows up to 25 records. |
| 3 | Add, update or delete a purchase. Use the purchase ID from option 2. |
| 4 | Show totals, item rankings, member activity, monthly basket counts, basket sizes and common pairs. |
| 5 | Compare the top five related items by shared basket count and by Lift. |
| 6 | Save item frequency, monthly activity and basket size charts as PNGs in `output/charts/`. |
| 7 | Export all matching purchases to `output/cleaned_purchase_records.csv` or summary tables to `output/reports/`. |
| 8 | Show three example SQL queries and their results. |

## Verify the results

With a fresh import and all filters blank, menu **4** should report **38,765 purchases, 3,898 members, 167 items and 14,963 baskets**. In menu **5**, enter `whole milk` and accept the default Lift minimum. `other vegetables` should rank first by shared baskets (222), and `brandy` should rank first by Lift (2.166, from 13 shared baskets).

From `supermarket_basket_basic/`, run `python -m unittest -v` with your virtual environment active, or replace `python` with the virtual environment's Python executable from the quick start. The tests use small datasets and cover CSV validation, CRUD, rollback, filters and both rankings.

## How the results are calculated

The program treats all purchases by the same member on the same date as one basket. It keeps repeated purchase lines because the CSV has no receipt ID or quantity. Purchase frequency and basket size count lines. The co-purchase graph counts each pair once per basket. If you filter statistics or charts by item, the program includes the other items in the selected baskets. Purchase searches and exports return only the matching lines.

Menu **5** uses the same member and date filters for both rankings. Lift is `shared baskets × selected baskets / (baskets with the selected item × baskets with the related item)`. Values above 1 indicate that the two items occur together more often than expected from how common they are individually. The Lift ranking requires at least five shared baskets by default. Enter another positive whole number at the prompt to change that threshold for the current lookup. The shared-basket ranking always uses all related items.

## Source files

- [`main.py`](supermarket_basket_basic/main.py) runs the menu and handles input and CSV exports.
- [`data.py`](supermarket_basket_basic/data.py) reads and validates `Member_number`, `Date` and `itemDescription`.
- [`database.py`](supermarket_basket_basic/database.py) defines the SQLite schema and handles queries and purchase changes.
- [`analysis.py`](supermarket_basket_basic/analysis.py) calculates basket summaries and ranks the co-purchase graph.
- [`charts.py`](supermarket_basket_basic/charts.py) generates the three charts.
