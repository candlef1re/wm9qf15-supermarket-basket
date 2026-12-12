"""Save three PNG charts using the same SQL as the text report."""

from datetime import date

from analysis import BASKET_SIZES_SQL, MONTHLY_BASKETS_SQL, TOP_ITEMS_SQL


INK = "#18262D"
MUTED = "#51616B"
GRID = "#DCE4E7"
ACCENT = "#0B6F69"


def make_plot(title, *, grid_axis):
    from matplotlib.figure import Figure

    figure = Figure(figsize=(10, 5.5), layout="constrained", facecolor="white")
    axis = figure.subplots()
    axis.set_title(title, loc="left", color=INK, fontsize=16, fontweight="bold", pad=14)
    axis.set_axisbelow(True)
    axis.grid(axis=grid_axis, color=GRID, linewidth=0.8)
    axis.spines[["top", "right", "left", "bottom"]].set_visible(False)
    axis.tick_params(axis="both", colors=MUTED, length=0, pad=6, labelsize=10)
    return figure, axis


def save_charts(database, filters, folder):
    from matplotlib.dates import AutoDateLocator, ConciseDateFormatter
    from matplotlib.ticker import MaxNLocator, StrMethodFormatter

    with database.connection:
        database.connection.execute("BEGIN")
        top_items = database.basket_query(TOP_ITEMS_SQL, filters).fetchall()
        monthly_baskets = database.basket_query(MONTHLY_BASKETS_SQL, filters).fetchall()
        basket_sizes = database.basket_query(BASKET_SIZES_SQL, filters).fetchall()

    if not top_items:
        raise ValueError("No baskets match these filters.")

    folder.mkdir(parents=True, exist_ok=True)

    figure, axis = make_plot("Most frequently purchased products", grid_axis="x")
    axis.barh([row[0] for row in top_items], [row[1] for row in top_items], color=ACCENT, height=0.65)
    axis.invert_yaxis()
    axis.set_xlabel("Purchase records", color=INK)
    axis.xaxis.set_major_locator(MaxNLocator(nbins=7, integer=True))
    axis.xaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
    top_items_path = folder / "top_items.png"
    figure.savefig(top_items_path, dpi=150)

    figure, axis = make_plot("Shopping baskets by month", grid_axis="y")
    months = [date.fromisoformat(f"{row[0]}-01") for row in monthly_baskets]
    counts = [row[1] for row in monthly_baskets]
    axis.plot(months, counts, color=ACCENT, linewidth=2, marker="o", markersize=4)
    axis.set_xlabel("Month", color=INK)
    axis.set_ylabel("Number of baskets", color=INK)
    if len(months) == 1:
        axis.set_xticks(months, [months[0].strftime("%b %Y")])
    else:
        locator = AutoDateLocator(minticks=3, maxticks=8)
        axis.xaxis.set_major_locator(locator)
        axis.xaxis.set_major_formatter(ConciseDateFormatter(locator))
    axis.yaxis.set_major_locator(MaxNLocator(integer=True))
    axis.yaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
    monthly_path = folder / "monthly_baskets.png"
    figure.savefig(monthly_path, dpi=150)

    figure, axis = make_plot("Basket size distribution", grid_axis="y")
    sizes = [row[0] for row in basket_sizes]
    counts = [row[1] for row in basket_sizes]
    axis.bar(sizes, counts, color=ACCENT, width=0.72)
    if len(sizes) <= 16:
        axis.set_xticks(sizes)
    else:
        axis.xaxis.set_major_locator(MaxNLocator(nbins=12, integer=True))
    axis.set_xlabel("Purchase records per basket", color=INK)
    axis.set_ylabel("Number of baskets", color=INK)
    axis.yaxis.set_major_locator(MaxNLocator(integer=True))
    axis.yaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
    sizes_path = folder / "basket_sizes.png"
    figure.savefig(sizes_path, dpi=150)

    return top_items_path, monthly_path, sizes_path
