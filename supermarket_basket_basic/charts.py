"""Save three PNG charts using the same SQL as the text report."""

from datetime import date

from analysis import BASKET_SIZES_SQL, MONTHLY_BASKETS_SQL, TOP_ITEMS_SQL


def save_charts(database, filters, folder):
    from matplotlib.figure import Figure

    with database.connection:
        database.connection.execute("BEGIN")
        top_items = database.basket_query(TOP_ITEMS_SQL, filters).fetchall()
        monthly_baskets = database.basket_query(MONTHLY_BASKETS_SQL, filters).fetchall()
        basket_sizes = database.basket_query(BASKET_SIZES_SQL, filters).fetchall()

    if not top_items:
        raise ValueError("No baskets match these filters.")

    folder.mkdir(parents=True, exist_ok=True)

    figure = Figure(figsize=(9, 5), layout="constrained")
    axis = figure.subplots()
    axis.barh([row[0] for row in top_items], [row[1] for row in top_items])
    axis.invert_yaxis()
    axis.set_title("Most frequently purchased items")
    axis.set_xlabel("Purchase records")
    top_items_path = folder / "top_items.png"
    figure.savefig(top_items_path)

    figure = Figure(figsize=(9, 5), layout="constrained")
    axis = figure.subplots()
    months = [date.fromisoformat(f"{row[0]}-01") for row in monthly_baskets]
    counts = [row[1] for row in monthly_baskets]
    axis.plot(months, counts, marker="o")
    axis.set_title("Shopping baskets by month")
    axis.set_xlabel("Month")
    axis.set_ylabel("Number of baskets")
    monthly_path = folder / "monthly_baskets.png"
    figure.savefig(monthly_path)

    figure = Figure(figsize=(9, 5), layout="constrained")
    axis = figure.subplots()
    sizes = [row[0] for row in basket_sizes]
    counts = [row[1] for row in basket_sizes]
    axis.bar(sizes, counts)
    axis.set_xticks(sizes)
    axis.set_title("Basket size distribution")
    axis.set_xlabel("Purchase records per basket")
    axis.set_ylabel("Number of baskets")
    sizes_path = folder / "basket_sizes.png"
    figure.savefig(sizes_path)

    return top_items_path, monthly_path, sizes_path
