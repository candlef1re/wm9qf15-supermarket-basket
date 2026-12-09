"""Run the supermarket basket application from a terminal."""

import argparse
import csv
import json
import sqlite3
from pathlib import Path

from analysis import (
    MONTHLY_BASKETS_SQL,
    OVERVIEW_SQL,
    TOP_ITEMS_SQL,
    build_graph,
    build_report,
)
from charts import save_charts
from data import clean_date, clean_item, clean_member, clean_purchase, read_purchases
from database import BasketDatabase


CONFIG_PATH = Path(__file__).with_name("config.json")
ALL_BASKETS = ("", "", "", "")
DEFAULT_MINIMUM_LIFT_BASKETS = 5
MENU = """
1. Import or refresh the course CSV
2. Search purchase records
3. Add, update or delete a purchase
4. Show basket statistics
5. Find items bought together
6. Save three charts
7. Export purchase records or statistics
8. Show example SQL queries
0. Exit
"""


def load_config(path):
    try:
        settings = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        settings = {}

    if not isinstance(settings, dict):
        raise ValueError("The configuration must be a JSON object.")

    defaults = {"database": "data/baskets.sqlite3", "output": "output"}
    paths = {}
    for key, default_path in defaults.items():
        value = settings.get(key, default_path)
        if not isinstance(value, str) or not value.strip() or "\0" in value:
            raise ValueError(f'The "{key}" setting must be a non-empty file system path.')
        paths[key] = Path(value)

    return paths


def ask_filters(include_item=True):
    print("Press Enter to skip a filter.")
    member = input("Member number: ").strip()
    item = ""

    if include_item:
        item = input("Exact item name: ").strip()

    start = input("From date (inclusive): ").strip()
    end = input("To date (inclusive): ").strip()

    if member:
        member = clean_member(member)

    if item:
        item = clean_item(item)

    if start:
        start = clean_date(start)

    if end:
        end = clean_date(end)

    if start and end and start > end:
        raise ValueError("The start date must be on or before the end date.")

    return member, item, start, end


def print_table(columns, rows):
    if not rows:
        print("No results.")
        return

    print(" | ".join(columns))

    for row in rows:
        print(" | ".join(str(value) for value in row))


def import_csv(database, path):
    purchases, rejected, repeated, standardised = read_purchases(path)

    if database.has_purchases():
        answer = input("Replace all existing purchases, including manual edits? [y/N] ")

        if answer.strip().lower() != "y":
            print("Import cancelled.")
            return

    database.replace_purchases(purchases)
    print(f"Imported {len(purchases)} purchase records. Rejected {len(rejected)} rows.")
    print(f"Retained {repeated} repeated rows and standardised {standardised} item names.")

    for line_number, reason in rejected[:5]:
        print(f"CSV line {line_number}: {reason}")


def show_purchases(database):
    cursor = database.purchase_rows(ask_filters())
    columns = [column[0] for column in cursor.description]
    rows = cursor.fetchmany(26)
    cursor.close()

    print_table(columns, rows[:25])

    if len(rows) > 25:
        print("Showing the first 25 records. Use option 7 to export all matching records.")


def ask_purchase(existing=None):
    if existing is None:
        member = input("Member number: ")
        date = input("Date: ")
        item = input("Item: ")
    else:
        old_member, old_date, old_item = existing
        member = input(f"Member number [{old_member}]: ").strip() or old_member
        date = input(f"Date [{old_date}]: ").strip() or old_date
        item = input(f"Item [{old_item}]: ").strip() or old_item

    return clean_purchase(member, date, item)


def edit_purchases(database):
    action = input("A add / U update / D delete / Enter to return: ").strip().lower()

    if not action:
        return

    if action == "a":
        purchase_id = database.add_purchase(ask_purchase())
        print(f"Added purchase {purchase_id}.")
        return

    if action not in ("u", "d"):
        raise ValueError("Choose A, U or D.")

    entered_id = input("Purchase ID from option 2: ").strip()

    if not entered_id.isascii() or not entered_id.isdecimal():
        raise ValueError("Enter a positive whole number for the purchase ID.")

    purchase_id = int(entered_id)

    if not 1 <= purchase_id <= 2**63 - 1:
        raise ValueError("Purchase ID is outside SQLite's integer range.")

    existing = database.purchase_details(purchase_id)

    if action == "u":
        database.update_purchase(purchase_id, ask_purchase(existing))
        print(f"Updated purchase {purchase_id}.")
    else:
        answer = input(f"Delete purchase {purchase_id} ({existing[2]})? [y/N] ")

        if answer.strip().lower() == "y":
            database.delete_purchase(purchase_id)
            print(f"Deleted purchase {purchase_id}.")


def show_statistics(database):
    print("Statistics include all items in each selected basket.")
    filters = ask_filters()

    for title, columns, rows in build_report(database, filters):
        print(f"\n{title}")
        print_table(columns, rows)


def recommend_items(database):
    item = clean_item(input("Item to look up: "))
    filters = ask_filters(include_item=False)
    entered_minimum = input(
        f"Minimum shared baskets for Lift [{DEFAULT_MINIMUM_LIFT_BASKETS}]: "
    ).strip()
    if entered_minimum and (not entered_minimum.isascii() or not entered_minimum.isdecimal()):
        raise ValueError("Enter a positive whole number for the Lift minimum.")
    minimum_shared = int(entered_minimum or DEFAULT_MINIMUM_LIFT_BASKETS)
    if minimum_shared < 1:
        raise ValueError("Enter a positive whole number for the Lift minimum.")

    graph = build_graph(database, filters)
    recommendations = graph.recommendations(item, limit=5)
    if not recommendations:
        print("No related items found in the selected baskets.")
        return

    print(f"\nRelated items for {item} across {graph.basket_count} selected baskets")
    print("\nTop 5 by shared baskets")
    print_table(("related_item", "shared_baskets"), recommendations)

    print(f"\nTop 5 by Lift (at least {minimum_shared} shared baskets)")
    lift_rows = graph.lift_recommendations(item, limit=5, minimum_shared=minimum_shared)
    if lift_rows:
        print_table(
            ("related_item", "shared_baskets", "lift"),
            [(name, shared, f"{lift:.3f}") for name, shared, lift in lift_rows],
        )
    else:
        print("No related items meet the Lift minimum.")


def write_csv(path, columns, rows):
    path.parent.mkdir(parents=True, exist_ok=True)

    with path.open("w", encoding="utf-8-sig", newline="") as output:
        writer = csv.writer(output)
        writer.writerow(columns)
        writer.writerows(rows)

    print(f"Saved {path}")


def export_csv(database, output_folder):
    action = input("R purchase records / A statistics / Enter to return: ").strip().lower()

    if not action:
        return

    if action == "r":
        cursor = database.purchase_rows(ask_filters())
        columns = [column[0] for column in cursor.description]

        try:
            write_csv(output_folder / "cleaned_purchase_records.csv", columns, cursor)
        finally:
            cursor.close()
    elif action == "a":
        for title, columns, rows in build_report(database, ask_filters()):
            filename = title.lower().replace(" ", "_") + ".csv"
            write_csv(output_folder / "reports" / filename, columns, rows)
    else:
        raise ValueError("Choose R or A.")


def show_sql_examples(database):
    examples = (
        ("Overview", OVERVIEW_SQL),
        ("Top 10 items", TOP_ITEMS_SQL),
        ("Monthly basket counts", MONTHLY_BASKETS_SQL),
    )

    for title, sql in examples:
        cursor = database.basket_query(sql, ALL_BASKETS)
        columns = [column[0] for column in cursor.description]

        print(f"\n{title}\n")
        print("WITH selected_baskets AS (SELECT b.* FROM baskets AS b)")
        print(sql.strip() + ";\n")
        print_table(columns, cursor.fetchall())


def run_menu(database, output_folder):
    while True:
        print(MENU)
        choice = input("Selection: ").strip()

        try:
            if choice == "0":
                return
            elif choice == "1":
                path = input("Course CSV path: ").strip().strip('"')

                if not path:
                    raise ValueError("Enter the path to the course CSV.")

                import_csv(database, Path(path))
            elif choice == "2":
                show_purchases(database)
            elif choice == "3":
                edit_purchases(database)
            elif choice == "4":
                show_statistics(database)
            elif choice == "5":
                recommend_items(database)
            elif choice == "6":
                filters = ask_filters()

                for path in save_charts(database, filters, output_folder / "charts"):
                    print(f"Saved {path}")
            elif choice == "7":
                export_csv(database, output_folder)
            elif choice == "8":
                show_sql_examples(database)
            else:
                print("Choose a listed option.")
        except (ValueError, OSError, sqlite3.Error, csv.Error, ImportError) as error:
            print(f"Could not complete the operation: {error}")


def main():
    parser = argparse.ArgumentParser(description="Supermarket Basket Analytics")
    parser.add_argument("--csv", type=Path, help="Import a CSV when the app starts")
    parser.add_argument("--database", type=Path, help="Override the database path from config.json")
    parser.add_argument("--output", type=Path, help="Override the output folder from config.json")
    args = parser.parse_args()

    try:
        paths = load_config(CONFIG_PATH)
    except (OSError, ValueError) as error:
        print(f"Could not read {CONFIG_PATH.name}: {error}")
        return 1

    database_path = args.database or paths["database"]
    output_folder = args.output or paths["output"]

    try:
        database_path.parent.mkdir(parents=True, exist_ok=True)
        database = BasketDatabase(database_path)
    except (OSError, sqlite3.Error) as error:
        print(f"Could not open the database: {error}")
        return 1

    try:
        if args.csv:
            try:
                import_csv(database, args.csv)
            except (ValueError, OSError, sqlite3.Error, csv.Error) as error:
                print(f"Could not import the CSV: {error}")

        run_menu(database, output_folder)
    except (EOFError, KeyboardInterrupt):
        print("\nApplication closed.")
    finally:
        database.close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
