"""Read and clean purchase records from the course CSV."""

import csv
from datetime import datetime


REQUIRED_COLUMNS = ("Member_number", "Date", "itemDescription")
DATE_FORMATS = ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y")


def clean_member(value):
    member = value.strip()

    if not member.isascii() or not member.isdecimal():
        raise ValueError("Member number must contain digits only.")

    return member


def clean_date(value):
    for date_format in DATE_FORMATS:
        try:
            return datetime.strptime(value.strip(), date_format).date().isoformat()
        except ValueError:
            continue

    raise ValueError("Enter a valid date in YYYY-MM-DD, DD-MM-YYYY or DD/MM/YYYY format.")


def clean_item(value):
    item = " ".join(value.split()).casefold()

    if not item:
        raise ValueError("Item name cannot be empty.")

    return item


def clean_purchase(member, date, item):
    return clean_member(member), clean_date(date), clean_item(item)


def read_purchases(path):
    purchases = []
    seen = set()
    rejected = []
    repeated_rows = 0
    standardised_names = 0

    with open(path, encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source, strict=True)
        columns = reader.fieldnames or []

        for column in REQUIRED_COLUMNS:
            if column not in columns:
                raise ValueError(f"Missing CSV column: {column}")
            if columns.count(column) > 1:
                raise ValueError(f"Duplicate CSV column: {column}")

        for row in reader:
            if None in row or None in row.values():
                rejected.append((reader.line_num, "Wrong number of fields."))
                continue

            try:
                purchase = clean_purchase(
                    row["Member_number"],
                    row["Date"],
                    row["itemDescription"],
                )
            except ValueError as error:
                rejected.append((reader.line_num, str(error)))
                continue

            if purchase in seen:
                repeated_rows += 1

            if purchase[2] != row["itemDescription"]:
                standardised_names += 1

            seen.add(purchase)

            purchases.append(purchase)

    if not purchases:
        raise ValueError(f"No valid purchases found. Rejected {len(rejected)} rows.")

    return purchases, rejected, repeated_rows, standardised_names
