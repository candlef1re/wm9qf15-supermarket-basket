# Supermarket Basket Analytics

A desktop application for the WM9QF-15 supermarket basket coursework. Search, edit and export purchases, explore shopping patterns, and see which products are often bought together. A command-line interface is also available.

## Quick start

1. Clone or download this repository. The [course CSV](supermarket_basket_basic/Supermarket_dataset_PAI.csv) is already included.
2. Open a terminal at the repository root and follow the steps for your platform. Use Python 3.11 or later with Tkinter available.

### Windows (PowerShell)

```powershell
cd supermarket_basket_basic
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe gui.py
```

After setup, double-click [Start Basket Analytics.cmd](supermarket_basket_basic/Start%20Basket%20Analytics.cmd) in File Explorer to open the desktop app.

### macOS or Linux

```bash
cd supermarket_basket_basic
python3 -m venv .venv
./.venv/bin/python -m pip install -r requirements.txt
./.venv/bin/python gui.py
```

On first launch, the app loads the included course CSV automatically and displays the purchase list. Later launches reopen the same SQLite database and retain your changes.

SQLite stores data in `data/baskets.sqlite3` by default. Charts and CSV files go under `output/`. Relative paths are resolved from your working directory. Edit `config.json` to change the defaults. The command-line interface also supports overrides such as `--database data/practice.sqlite3 --output output/practice`.

## Desktop interface

- **Purchases** supports optional member, product and date filters. Type `milk` in the product field, open the dropdown, choose `whole milk`, and select **Search**. Dates use `DD/MM/YYYY` and include both endpoints. Double-click a purchase to edit it. **Export results** saves all matches as CSV across all pages.
- **Statistics** shows summaries for the selected filters. Choose a table from the dropdown and export it to CSV.
- **Related products** compares the top five products by shared basket count and by Lift.
- **Charts** generates three charts for the full dataset. Select a chart to preview or save it as a PNG.

**Change dataset** lets you choose another CSV. It asks for confirmation before replacing existing purchases.

### Upcoming desktop redesign

The redesigned Tkinter interface is in development locally. The setup steps above apply to the current GitHub version.

- **Purchases** lets you browse product suggestions with the keyboard. Type part of a product name and press Down to open the suggestions. Select a purchase row and press Enter to edit it. The search status shows how many records match, and the pager shows the current page.
- **Statistics** puts purchases, members, products and baskets at the top of **Overview** under **All data**. Use **Update statistics** to see a filtered summary below those totals. **Export this table** saves the selected statistics table as CSV.
- **Related products** shows shared-basket and Lift rankings side by side in a wide window and stacks them in a narrow window. It displays the number of baskets analysed and applies a minimum of five shared baskets to the Lift ranking.
- **Charts** previews **Popular products**, **Shopping by month** and **Basket sizes** for the full dataset. Previews resize with the window, and **Save selected image** exports the selected chart as a PNG.
- **Dataset and status** shows when CSV imports and chart generation are running in the background. If an import reports additional messages, use **Import details** to read them.

## Command-line menu

Run `python main.py` from the application directory to use the terminal interface. Its advanced options include showing the example SQL queries and loading an explicit file with `--csv path/to/file.csv`.

| Option | What it does |
| --- | --- |
| 1 | Import or refresh the CSV and show how many rows were rejected, repeated or standardised. |
| 2 | Find purchases by member, product name or keyword, and inclusive date range. Browse 25 results at a time. |
| 3 | Add, update or delete a purchase. Use the purchase ID from option 2. |
| 4 | Show totals, item rankings, member activity, monthly basket counts, basket sizes and common pairs. |
| 5 | Compare the top five related items by shared basket count and by Lift. |
| 6 | Save item frequency, monthly activity and basket size charts as PNGs in `output/charts/`. |
| 7 | Export all matching purchases to `output/cleaned_purchase_records.csv` or summary tables to `output/reports/`. |
| 8 | Show three example SQL queries and their results. |

### Find purchases in the terminal

1. Choose **2**. Enter a member number if you know it, or press Enter to search across all members.
2. Enter a product name, type part of one such as `milk` and choose from the suggestions, or press Enter to include any product. A full name selects that product directly.
3. Enter the start and end dates in `DD/MM/YYYY` format. Leave either date blank for an open-ended range, or enter the same date twice to search one day.
4. In the results, press Enter to see the next 25 purchases when offered, or type **B** to return to the menu. The **Purchase ID** is the number used to edit or delete a record in option **3**.

For example, to see all purchases of whole milk, leave the member and both dates blank and enter `whole milk` at the product prompt.

## Verify the results

With a fresh import, the desktop overview and command-line menu **4** show **38,765 purchases, 3,898 members, 167 items and 14,963 baskets**. In **Related products** or menu **5**, look up `whole milk` with no filters. `other vegetables` ranks first by shared baskets (222), and `brandy` ranks first by Lift (2.166, from 13 shared baskets).

To check the desktop app, search for `whole milk` under **Purchases** with the other filters blank. Use **Next page** to browse and **Export results** to save the 2,502 matching records. Under **Charts**, select **Generate charts** and choose a chart from the list to preview it.

Run the automated tests from `supermarket_basket_basic/` after installing the dependencies.

**Windows (PowerShell)**

```powershell
.\.venv\Scripts\python.exe -m unittest -v
```

**macOS or Linux**

```bash
./.venv/bin/python -m unittest -v
```

The tests use small datasets and cover CSV validation, CRUD, rollback, filters and both rankings.

## How the results are calculated

The program treats all purchases by the same member on the same date as one basket. It keeps repeated purchase lines because the CSV has no receipt ID or quantity. Purchase frequency and basket size count lines. The co-purchase graph counts each pair once per basket. If you filter statistics or command-line charts by item, the program includes the other items in the selected baskets. Purchase searches and exports return only the matching lines.

Menu **5** uses the same member and date filters for both rankings. Lift is `shared baskets × selected baskets / (baskets with the selected item × baskets with the related item)`. Values above 1 indicate that the two items occur together more often than expected from how common they are individually. The Lift ranking requires at least five shared baskets by default. Enter another positive whole number at the prompt to change that threshold for the current lookup. The shared-basket ranking always uses all related items.

## Source files

- [`gui.py`](supermarket_basket_basic/gui.py) provides the desktop interface.
- [`main.py`](supermarket_basket_basic/main.py) runs the menu and handles input and CSV exports.
- [`data.py`](supermarket_basket_basic/data.py) reads and validates `Member_number`, `Date` and `itemDescription`.
- [`database.py`](supermarket_basket_basic/database.py) defines the SQLite schema and handles queries and purchase changes.
- [`analysis.py`](supermarket_basket_basic/analysis.py) calculates basket summaries and ranks the co-purchase graph.
- [`charts.py`](supermarket_basket_basic/charts.py) generates the three charts.
