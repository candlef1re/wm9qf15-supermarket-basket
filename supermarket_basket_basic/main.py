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
COURSE_CSV = Path(__file__).with_name("Supermarket_dataset_PAI.csv")
ALL_BASKETS = ("", "", "", "")
DEFAULT_MINIMUM_LIFT_BASKETS = 5
PURCHASE_PAGE_SIZE = 25
MENU = """
Supermarket Basket Analytics

Purchases
  1. Load or replace data from a CSV
  2. Find purchases by member, product or date
  3. Add, edit or delete a purchase

Analysis and exports
  4. See what members buy and when they shop
  5. Find products often bought together
  6. Save charts as images
  7. Export purchases or summaries to CSV
  8. View and run example SQL queries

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


def ask_optional_value(prompt, clean):
    while True:
        value = input(prompt).strip()
        if not value:
            return ""
        try:
            return clean(value)
        except ValueError as error:
            print(str(error))


def ask_product(database, allow_skip=True):
    blank_action = "any product" if allow_skip else "go back"
    while True:
        value = input(f"Product name or keyword (e.g. milk, Enter for {blank_action}): ").strip()
        if not value:
            return ""
        keyword = clean_item(value)
        matches = database.matching_item_names(keyword, limit=11)
        if not matches:
            print(f'No products contain "{keyword}". Try a shorter keyword.')
        elif matches[0] == keyword:
            return keyword
        else:
            options = {str(index): name for index, name in enumerate(matches[:10], start=1)}
            print(f'Products matching "{keyword}":')
            for number, name in options.items():
                print(f"  {number}. {name}")
            if len(matches) > len(options):
                print("More products match. Use a longer keyword to narrow the list.")

            while True:
                choice = input(
                    f"Choose a product [1-{len(options)}], or press Enter to try another keyword: "
                ).strip()
                if not choice:
                    break
                if choice in options:
                    return options[choice]
                print("Enter one of the numbers shown above.")


def ask_filters(database, include_item=True):
    print("Fill in any filters you want to combine. Press Enter to skip a filter.")
    print("Dates include both endpoints. For a single day, enter the same date twice.")
    member = ask_optional_value("Member number (digits only, Enter for any): ", clean_member)
    item = ask_product(database) if include_item else ""
    start = ask_optional_value("From date (DD/MM/YYYY, Enter for no start date): ", clean_date)
    while True:
        end = ask_optional_value("To date (DD/MM/YYYY, Enter for no end date): ", clean_date)
        if start and end and start > end:
            print(f"The end date must be on or after {start}. Try the end date again.")
        else:
            return member, item, start, end


def print_table(columns, rows):
    if not rows:
        print("No results.")
        return

    print(" | ".join(columns))

    for row in rows:
        print(" | ".join(str(value) for value in row))


def store_dataset(database, dataset, *, only_if_unused=False):
    purchases, rejected, repeated, standardised = dataset
    if not database.replace_purchases(purchases, only_if_unused=only_if_unused):
        return []

    return [
        f"Imported {len(purchases)} purchase records. Rejected {len(rejected)} rows.",
        f"Retained {repeated} repeated rows and standardised {standardised} item names.",
        *(f"CSV line {number}: {reason}" for number, reason in rejected[:5]),
    ]


def load_initial_dataset(database):
    if database.has_purchase_history():
        return []
    if not COURSE_CSV.is_file():
        return [f"Place {COURSE_CSV.name} next to main.py and restart to load it automatically."]
    return store_dataset(database, read_purchases(COURSE_CSV), only_if_unused=True)


def import_csv(database, path):
    dataset = read_purchases(path)
    if database.has_purchases():
        answer = input("Replace all existing purchases, including manual edits? [y/N] ")

        if answer.strip().lower() != "y":
            print("Import cancelled.")
            return

    for message in store_dataset(database, dataset):
        print(message)


def show_purchases(database):
    print("\nFind purchases")
    member, item, start, end = filters = ask_filters(database)
    print(
        f"Searching for member {member or '(any)'}, product {item or '(any)'}, "
        f"from {start or '(any date)'} to {end or '(any date)'}."
    )
    cursor = database.purchase_rows(filters)
    try:
        rows = cursor.fetchmany(PURCHASE_PAGE_SIZE + 1)
        if not rows:
            print("No purchases match these filters. Try option 2 again with fewer filters.")
            return

        print("Use the Purchase ID in option 3 to edit or delete a record.")
        shown = 0
        while rows:
            page = rows[:PURCHASE_PAGE_SIZE]
            print(f"\nMatching purchases {shown + 1}-{shown + len(page)}")
            print_table(("Purchase ID", "Basket ID", "Member number", "Purchase date", "Product"), page)
            if len(rows) <= PURCHASE_PAGE_SIZE:
                print("End of results.")
                return

            while True:
                choice = input("Enter = next 25, B = back to the main menu: ").strip().lower()
                if choice == "b":
                    return
                if not choice:
                    break
                print("Press Enter for the next page or type B to go back.")
            shown += len(page)
            rows = rows[PURCHASE_PAGE_SIZE:] + cursor.fetchmany(PURCHASE_PAGE_SIZE)
    finally:
        cursor.close()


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
    filters = ask_filters(database)

    for title, columns, rows in build_report(database, filters):
        print(f"\n{title}")
        print_table(columns, rows)


def recommend_items(database):
    print("\nFind products bought together")
    item = ask_product(database, allow_skip=False)
    if not item:
        return
    filters = ask_filters(database, include_item=False)
    print("Lift compares how often two products are bought together with how often that would be expected.")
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

def export_csv(database, output_folder):
    action = input("R purchase records / A statistics / Enter to return: ").strip().lower()

    if not action:
        return

    if action == "r":
        cursor = database.purchase_rows(ask_filters(database))
        columns = [column[0] for column in cursor.description]

        try:
            path = output_folder / "cleaned_purchase_records.csv"
            write_csv(path, columns, cursor)
        finally:
            cursor.close()
        print(f"Saved {path}")
    elif action == "a":
        for title, columns, rows in build_report(database, ask_filters(database)):
            filename = title.lower().replace(" ", "_") + ".csv"
            path = output_folder / "reports" / filename
            write_csv(path, columns, rows)
            print(f"Saved {path}")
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
        try:
            print(MENU)
            has_purchases = database.has_purchases()
            if not has_purchases:
                print("No purchases in this database. Choose 1 if you want to load a CSV.")
            choice = input("Enter a menu number (0-8): ").strip()
            if choice == "0":
                return
            elif choice == "1":
                has_default_csv = COURSE_CSV.is_file()
                if has_default_csv:
                    prompt = f"Paste a CSV file path or press Enter to use {COURSE_CSV.name}: "
                else:
                    prompt = "Paste the path to your course CSV, or press Enter to go back: "
                path = input(prompt).strip().strip('"')
                if path or has_default_csv:
                    import_csv(database, Path(path) if path else COURSE_CSV)
            elif not has_purchases and choice in ("2", "4", "5", "6", "7", "8"):
                print("Choose 1 to load purchases before using this option.")
            elif choice == "2":
                show_purchases(database)
            elif choice == "3":
                edit_purchases(database)
            elif choice == "4":
                show_statistics(database)
            elif choice == "5":
                recommend_items(database)
            elif choice == "6":
                filters = ask_filters(database)

                for path in save_charts(database, filters, output_folder / "charts"):
                    print(f"Saved {path}")
            elif choice == "7":
                export_csv(database, output_folder)
            elif choice == "8":
                show_sql_examples(database)
            else:
                print("Enter a number from 0 to 8.")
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
        try:
            if args.csv:
                import_csv(database, args.csv)
            else:
                for message in load_initial_dataset(database):
                    print(message)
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
