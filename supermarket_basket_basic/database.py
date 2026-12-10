import sqlite3


SCHEMA = """
CREATE TABLE IF NOT EXISTS members (
    member_number TEXT PRIMARY KEY NOT NULL
);

CREATE TABLE IF NOT EXISTS items (
    description TEXT PRIMARY KEY NOT NULL
);

CREATE TABLE IF NOT EXISTS baskets (
    id INTEGER PRIMARY KEY,
    member_number TEXT NOT NULL REFERENCES members(member_number),
    purchased_on TEXT NOT NULL,
    UNIQUE (member_number, purchased_on)
);

CREATE TABLE IF NOT EXISTS basket_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    basket_id INTEGER NOT NULL REFERENCES baskets(id),
    item TEXT NOT NULL REFERENCES items(description)
);

CREATE INDEX IF NOT EXISTS baskets_by_date ON baskets(purchased_on);
CREATE INDEX IF NOT EXISTS purchases_by_basket ON basket_items(basket_id, item);
CREATE INDEX IF NOT EXISTS purchases_by_item ON basket_items(item, basket_id);
"""


class BasketDatabase:
    def __init__(self, path):
        self.connection = sqlite3.connect(path)

        try:
            self.connection.execute("PRAGMA foreign_keys = ON")
            self.connection.executescript(SCHEMA)
        except sqlite3.Error:
            self.connection.close()
            raise

    def close(self):
        self.connection.close()

    def has_purchases(self):
        cursor = self.connection.execute("SELECT 1 FROM basket_items LIMIT 1")
        return cursor.fetchone() is not None

    def has_purchase_history(self):
        # SQLite keeps the AUTOINCREMENT counter after purchases are deleted.
        cursor = self.connection.execute(
            "SELECT 1 FROM sqlite_sequence WHERE name = 'basket_items'"
        )
        return cursor.fetchone() is not None

    def replace_purchases(self, purchases, *, only_if_unused=False):
        if not purchases:
            raise ValueError("A refresh needs at least one valid purchase.")

        with self.connection:
            if only_if_unused:
                self.connection.execute("BEGIN IMMEDIATE")
                if self.has_purchase_history():
                    return False

            self.connection.execute("DELETE FROM basket_items")
            self.connection.execute("DELETE FROM baskets")
            self.connection.execute("DELETE FROM items")
            self.connection.execute("DELETE FROM members")

            for purchase in purchases:
                self._insert_purchase(purchase)

        return True

    def _get_or_create_basket(self, member, date, item):
        self.connection.execute(
            "INSERT OR IGNORE INTO members (member_number) VALUES (?)",
            (member,),
        )
        self.connection.execute(
            "INSERT OR IGNORE INTO items (description) VALUES (?)",
            (item,),
        )
        self.connection.execute(
            "INSERT OR IGNORE INTO baskets (member_number, purchased_on) VALUES (?, ?)",
            (member, date),
        )

        cursor = self.connection.execute(
            "SELECT id FROM baskets WHERE member_number = ? AND purchased_on = ?",
            (member, date),
        )
        return cursor.fetchone()[0]

    def _insert_purchase(self, purchase):
        member, date, item = purchase
        basket_id = self._get_or_create_basket(member, date, item)

        cursor = self.connection.execute(
            "INSERT INTO basket_items (basket_id, item) VALUES (?, ?)",
            (basket_id, item),
        )
        return cursor.lastrowid

    def add_purchase(self, purchase):
        with self.connection:
            return self._insert_purchase(purchase)

    def _basket_for_purchase(self, purchase_id):
        cursor = self.connection.execute(
            "SELECT basket_id FROM basket_items WHERE id = ?",
            (purchase_id,),
        )
        row = cursor.fetchone()

        if row is None:
            raise ValueError(f"Purchase {purchase_id} does not exist.")

        return row[0]

    def _remove_empty_basket(self, basket_id):
        self.connection.execute(
            """
            DELETE FROM baskets
            WHERE id = ?
              AND NOT EXISTS (
                  SELECT 1 FROM basket_items WHERE basket_id = baskets.id
              )
            """,
            (basket_id,),
        )

    def update_purchase(self, purchase_id, purchase):
        member, date, item = purchase

        with self.connection:
            self.connection.execute("BEGIN IMMEDIATE")
            old_basket_id = self._basket_for_purchase(purchase_id)
            new_basket_id = self._get_or_create_basket(member, date, item)

            self.connection.execute(
                "UPDATE basket_items SET basket_id = ?, item = ? WHERE id = ?",
                (new_basket_id, item, purchase_id),
            )
            self._remove_empty_basket(old_basket_id)

    def delete_purchase(self, purchase_id):
        with self.connection:
            self.connection.execute("BEGIN IMMEDIATE")
            basket_id = self._basket_for_purchase(purchase_id)

            self.connection.execute(
                "DELETE FROM basket_items WHERE id = ?",
                (purchase_id,),
            )
            self._remove_empty_basket(basket_id)

    def basket_query(self, sql, filters, parameters=None):
        member, item, start, end = filters
        conditions = []
        values = {"item": item}
        if parameters:
            values.update(parameters)

        if member:
            conditions.append("b.member_number = :member")
            values["member"] = member

        if start:
            conditions.append("b.purchased_on >= :start")
            values["start"] = start

        if end:
            conditions.append("b.purchased_on <= :end")
            values["end"] = end

        if item:
            conditions.append(
                """
                EXISTS (
                    SELECT 1 FROM basket_items AS found
                    WHERE found.basket_id = b.id AND found.item = :item
                )
                """
            )

        basket_sql = "SELECT b.* FROM baskets AS b"

        if conditions:
            basket_sql += " WHERE " + " AND ".join(conditions)

        full_sql = f"WITH selected_baskets AS ({basket_sql})\n{sql}"
        return self.connection.execute(full_sql, values)

    def purchase_rows(self, filters, *, limit=None, offset=0):
        return self.basket_query(
            """
            SELECT line.id AS purchase_id, b.id AS basket_id, b.member_number,
                   b.purchased_on AS date, line.item
            FROM selected_baskets AS b
            JOIN basket_items AS line ON line.basket_id = b.id
            WHERE (:item = '' OR line.item = :item)
            ORDER BY b.purchased_on, b.member_number, line.id
            LIMIT :limit OFFSET :offset
            """,
            filters,
            {"limit": -1 if limit is None else limit, "offset": offset},
        )

    def matching_item_names(self, keyword, limit):
        rows = self.connection.execute(
            """
            SELECT description FROM items
            WHERE instr(description, :keyword) > 0
              AND EXISTS (
                  SELECT 1 FROM basket_items WHERE item = items.description
              )
            ORDER BY (description = :keyword) DESC, description
            LIMIT :limit
            """,
            {"keyword": keyword, "limit": limit},
        )
        return [name for (name,) in rows]

    def purchase_details(self, purchase_id):
        cursor = self.connection.execute(
            """
            SELECT b.member_number, b.purchased_on, line.item
            FROM basket_items AS line
            JOIN baskets AS b ON b.id = line.basket_id
            WHERE line.id = ?
            """,
            (purchase_id,),
        )
        row = cursor.fetchone()

        if row is None:
            raise ValueError(f"Purchase {purchase_id} does not exist.")

        return row
