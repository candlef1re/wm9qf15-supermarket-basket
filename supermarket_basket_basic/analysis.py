"""Calculate SQL summaries and rank items in a co-purchase graph."""

from collections import Counter
from itertools import combinations


OVERVIEW_SQL = """
SELECT COUNT(line.id) AS purchase_records,
       COUNT(DISTINCT b.member_number) AS members,
       COUNT(DISTINCT line.item) AS items,
       COUNT(DISTINCT b.id) AS baskets,
       ROUND(1.0 * COUNT(line.id) / NULLIF(COUNT(DISTINCT b.id), 0), 2)
           AS average_basket_size
FROM selected_baskets AS b
JOIN basket_items AS line ON line.basket_id = b.id
"""

ITEM_COUNTS_SQL = """
SELECT line.item, COUNT(*) AS purchases
FROM selected_baskets AS b
JOIN basket_items AS line ON line.basket_id = b.id
GROUP BY line.item
"""

TOP_ITEMS_SQL = ITEM_COUNTS_SQL + "ORDER BY purchases DESC, item LIMIT 10"
LEAST_ITEMS_SQL = ITEM_COUNTS_SQL + "ORDER BY purchases ASC, item LIMIT 10"

ACTIVE_MEMBERS_SQL = """
SELECT b.member_number,
       COUNT(DISTINCT b.id) AS baskets,
       COUNT(line.id) AS purchases
FROM selected_baskets AS b
JOIN basket_items AS line ON line.basket_id = b.id
GROUP BY b.member_number
ORDER BY baskets DESC, purchases DESC, b.member_number
LIMIT 10
"""

MONTHLY_BASKETS_SQL = """
SELECT substr(purchased_on, 1, 7) AS month, COUNT(*) AS baskets
FROM selected_baskets
GROUP BY month
ORDER BY month
"""

BASKET_SIZES_SQL = """
SELECT size AS records_per_basket, COUNT(*) AS baskets
FROM (
    SELECT COUNT(line.id) AS size
    FROM selected_baskets AS b
    JOIN basket_items AS line ON line.basket_id = b.id
    GROUP BY b.id
)
GROUP BY size
ORDER BY size
"""

REPORT_QUERIES = (
    ("Overview", OVERVIEW_SQL),
    ("Most purchased items", TOP_ITEMS_SQL),
    ("Least purchased items", LEAST_ITEMS_SQL),
    ("Most active members", ACTIVE_MEMBERS_SQL),
    ("Monthly basket counts", MONTHLY_BASKETS_SQL),
    ("Basket size distribution", BASKET_SIZES_SQL),
)


class CoPurchaseGraph:
    def __init__(self):
        self.neighbours = {}
        self.basket_count = 0
        self.item_basket_counts = Counter()

    def add_basket(self, items):
        unique_items = set(items)
        self.basket_count += 1
        self.item_basket_counts.update(unique_items)

        for item in unique_items:
            if item not in self.neighbours:
                self.neighbours[item] = {}

        for first, second in combinations(unique_items, 2):
            weight = self.neighbours[first].get(second, 0) + 1
            self.neighbours[first][second] = weight
            self.neighbours[second][first] = weight

    def recommendations(self, item, limit):
        neighbours = self.neighbours.get(item, {})
        ranked = list(neighbours.items())
        ranked.sort(key=lambda row: (-row[1], row[0]))
        return ranked[:limit]

    def lift_recommendations(self, item, limit, minimum_shared):
        item_count = self.item_basket_counts[item]
        ranked = []
        for related_item, shared in self.neighbours.get(item, {}).items():
            if shared >= minimum_shared:
                related_count = self.item_basket_counts[related_item]
                lift = shared * self.basket_count / (item_count * related_count)
                ranked.append((related_item, shared, lift))

        ranked.sort(key=lambda row: (-row[2], -row[1], row[0]))
        return ranked[:limit]

    def common_pairs(self, limit):
        pairs = []

        for first, neighbours in self.neighbours.items():
            for second, weight in neighbours.items():
                if first < second:
                    pairs.append((first, second, weight))

        pairs.sort(key=lambda row: (-row[2], row[0], row[1]))
        return pairs[:limit]


def build_graph(database, filters):
    cursor = database.basket_query(
        """
        SELECT b.id, line.item
        FROM selected_baskets AS b
        JOIN basket_items AS line ON line.basket_id = b.id
        ORDER BY b.id
        """,
        filters,
    )

    graph = CoPurchaseGraph()
    current_basket = None
    items = []

    for basket_id, item in cursor:
        if current_basket is not None and basket_id != current_basket:
            graph.add_basket(items)
            items = []

        current_basket = basket_id
        items.append(item)

    if items:
        graph.add_basket(items)

    return graph


def build_report(database, filters):
    report = []

    with database.connection:
        database.connection.execute("BEGIN")

        for title, sql in REPORT_QUERIES:
            cursor = database.basket_query(sql, filters)
            columns = [column[0] for column in cursor.description]
            report.append((title, columns, cursor.fetchall()))

        graph = build_graph(database, filters)

    columns = ("item_1", "item_2", "shared_baskets")
    report.append(("Common item pairs", columns, graph.common_pairs(10)))
    return report
