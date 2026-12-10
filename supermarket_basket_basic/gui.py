"""Desktop interface for Supermarket Basket Analytics."""

import csv
import sqlite3
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from analysis import OVERVIEW_SQL, build_graph, build_report
from charts import save_charts
from data import clean_date, clean_item, clean_member, clean_purchase, read_purchases
from database import BasketDatabase
from main import (
    ALL_BASKETS,
    CONFIG_PATH,
    DEFAULT_MINIMUM_LIFT_BASKETS,
    PURCHASE_PAGE_SIZE,
    load_config,
    load_initial_dataset,
    store_dataset,
    write_csv,
)


BACKGROUND = "#edf2f6"
INK = "#142d42"
MUTED = "#536b7e"
ACCENT = "#087e79"
WHITE = "#ffffff"
OPERATION_ERRORS = (ValueError, OSError, sqlite3.Error, csv.Error, ImportError, tk.TclError)
PURCHASE_FIELDS = ("purchase_id", "basket_id", "member_number", "date", "item")
PURCHASE_HEADERS = ("Purchase ID", "Basket ID", "Member", "Date", "Product")
CHART_NAMES = ("Popular products", "Shopping by month", "Basket sizes")


def configure_styles(root):
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", font=("Segoe UI", 10), foreground=INK, background=BACKGROUND)
    style.configure("Surface.TFrame", background=WHITE)
    style.configure("Surface.TLabel", background=WHITE)
    style.configure("Field.TLabel", background=WHITE, foreground=MUTED, font=("Segoe UI", 9, "bold"))
    style.configure("Metric.TLabel", background=WHITE, font=("Segoe UI", 23, "bold"))
    style.configure("TButton", padding=(11, 6))
    style.configure("Primary.TButton", background=ACCENT, foreground=WHITE)
    style.map("Primary.TButton", background=[("disabled", "#a2b9b9"), ("active", "#06645f")])
    style.configure("TNotebook", borderwidth=0)
    style.configure("TNotebook.Tab", padding=(18, 9))
    style.map("TNotebook.Tab", background=[("selected", WHITE)], foreground=[("selected", ACCENT)])
    style.configure("Treeview", background=WHITE, fieldbackground=WHITE, rowheight=28, borderwidth=0)
    style.configure("Treeview.Heading", background="#e4ecf2", foreground=INK, font=("Segoe UI", 9, "bold"))
    style.map("Treeview", background=[("selected", "#cceced")], foreground=[("selected", INK)])


def make_table(parent, height=9):
    panel = ttk.Frame(parent, style="Surface.TFrame")
    panel.columnconfigure(0, weight=1)
    panel.rowconfigure(0, weight=1)
    table = ttk.Treeview(panel, show="headings", height=height, selectmode="browse")
    table.grid(row=0, column=0, sticky="nsew")
    scroll = ttk.Scrollbar(panel, orient="vertical", command=table.yview)
    scroll.grid(row=0, column=1, sticky="ns")
    table.configure(yscrollcommand=scroll.set)
    table.tag_configure("alternate", background="#f3f7fa")
    return panel, table


def fill_table(table, headers, rows, widths=None):
    table.delete(*table.get_children())
    columns = tuple(str(index) for index in range(len(headers)))
    table.configure(columns=columns)
    for index, (column, label) in enumerate(zip(columns, headers)):
        table.heading(column, text=label)
        table.column(column, width=widths[index] if widths else 135, anchor="w")
    for index, row in enumerate(rows):
        table.insert("", "end", values=row, tags=("alternate",) if index % 2 else ())


class FilterForm(ttk.Frame):
    def __init__(self, parent, database, action, *, product_required=False):
        super().__init__(parent, padding=(14, 10), style="Surface.TFrame")
        self.database = database
        self.product_required = product_required
        self.values = [tk.StringVar(self) for _ in range(4)]
        captions = ("Member number", "Product" if product_required else "Product (optional)",
                    "From · DD/MM/YYYY", "To · DD/MM/YYYY")
        for index, (caption, value) in enumerate(zip(captions, self.values)):
            self.columnconfigure(index, weight=2 if index == 1 else 1)
            ttk.Label(self, text=caption, style="Field.TLabel").grid(row=0, column=index, sticky="w", padx=(0, 10))
            if index == 1:
                self.product = ttk.Combobox(self, textvariable=value, width=23, postcommand=self.update_products)
                field = self.product
            else:
                field = ttk.Entry(self, textvariable=value, width=13)
            field.grid(row=1, column=index, sticky="ew", padx=(0, 10), pady=(4, 0))
            field.bind("<Return>", lambda _event: action())
        self.submit = ttk.Button(self, text="Find related products" if product_required else "Search",
                                 style="Primary.TButton", command=action)
        self.submit.grid(row=1, column=4, sticky="e", pady=(4, 0))

    def update_products(self):
        keyword = self.values[1].get().strip()
        names = self.database.matching_item_names(clean_item(keyword) if keyword else "", limit=200)
        self.product.configure(values=names)
        return names

    def filters(self):
        member, item, start, end = (value.get().strip() for value in self.values)
        member = clean_member(member) if member else ""
        start = clean_date(start) if start else ""
        end = clean_date(end) if end else ""
        if start and end and start > end:
            raise ValueError("The end date must be on or after the start date.")
        if self.product_required and not item:
            raise ValueError("Choose a product or type part of its name.")
        if item:
            item = clean_item(item)
            matches = self.update_products()
            if not matches:
                raise ValueError(f'No product name contains “{item}”. Try another word.')
            if item != matches[0]:
                if len(matches) > 1:
                    self.product.focus_set()
                    self.product.event_generate("<Down>")
                    raise ValueError("Choose a product from the list, or type more of its name.")
                item = matches[0]
            self.values[1].set(item)
        return member, item, start, end


class BasketApp:
    def __init__(self, root, database, output):
        self.root = root
        self.database = database
        self.output = output
        self.filters = ALL_BASKETS
        self.report_filters = ALL_BASKETS
        self.page = 0
        self.report = []
        self.chart_paths = ()
        self.search_status = tk.StringVar(root)
        self.status = tk.StringVar(root)
        self.metrics = [tk.StringVar(root, "—") for _ in range(4)]

        root.title("Supermarket Basket Analytics")
        root.geometry("1120x760")
        root.minsize(900, 640)
        root.configure(background=BACKGROUND)
        configure_styles(root)
        self.build_header()
        body = ttk.Frame(root, padding=(20, 14, 20, 10))
        body.pack(fill="both", expand=True)
        self.build_metrics(body)
        ttk.Label(body, textvariable=self.status, foreground=MUTED).pack(side="bottom", anchor="w", pady=(6, 0))
        tabs = ttk.Notebook(body)
        tabs.pack(fill="both", expand=True, pady=(14, 0))
        purchases = self.add_tab(tabs, "Purchases")
        statistics = self.add_tab(tabs, "Statistics")
        related = self.add_tab(tabs, "Related products")
        charts = self.add_tab(tabs, "Charts")
        self.build_purchases(purchases)
        self.build_statistics(statistics)
        self.build_related(related)
        self.build_charts(charts)

    def build_header(self):
        header = tk.Frame(self.root, bg=INK, padx=22, pady=14)
        header.pack(fill="x")
        ttk.Button(header, text="Change dataset…", command=self.change_dataset).pack(side="right", pady=3)
        tk.Label(header, text="Supermarket Basket Analytics", bg=INK, fg=WHITE,
                 font=("Segoe UI", 22, "bold")).pack(anchor="w")

    def build_metrics(self, parent):
        strip = ttk.Frame(parent)
        strip.pack(fill="x")
        for index, (label, value) in enumerate(zip(("PURCHASES", "MEMBERS", "PRODUCTS", "BASKETS"), self.metrics)):
            strip.columnconfigure(index, weight=1, uniform="metric")
            card = ttk.Frame(strip, style="Surface.TFrame", padding=(14, 7))
            card.grid(row=0, column=index, sticky="ew", padx=(0, 8) if index < 3 else (0, 0))
            ttk.Label(card, text=label, style="Field.TLabel").pack(anchor="w")
            ttk.Label(card, textvariable=value, style="Metric.TLabel").pack(anchor="w")

    def add_tab(self, notebook, label):
        frame = ttk.Frame(notebook, padding=14, style="Surface.TFrame")
        notebook.add(frame, text=label)
        return frame

    def build_purchases(self, parent):
        self.purchase_form = FilterForm(parent, self.database, self.search)
        self.purchase_form.configure(padding=(0, 0, 0, 6))
        self.purchase_form.pack(fill="x")
        ttk.Label(parent, textvariable=self.search_status, style="Surface.TLabel",
                  foreground=MUTED).pack(fill="x", pady=(1, 8))
        tools = ttk.Frame(parent, style="Surface.TFrame")
        tools.pack(fill="x", pady=(0, 8))
        ttk.Button(tools, text="Clear filters", command=self.clear_search).pack(side="left")
        ttk.Button(tools, text="Export results…", command=self.export_purchases).pack(side="right")
        ttk.Button(tools, text="Add purchase", command=self.edit_purchase,
                   style="Primary.TButton").pack(side="right", padx=6)
        self.delete_button = ttk.Button(tools, text="Delete", command=self.delete_purchase, state="disabled")
        self.delete_button.pack(side="right")
        self.edit_button = ttk.Button(tools, text="Edit", command=self.edit_selected, state="disabled")
        self.edit_button.pack(side="right", padx=6)
        pages = ttk.Frame(parent, style="Surface.TFrame")
        pages.pack(side="bottom", fill="x", pady=(9, 0))
        self.next_button = ttk.Button(pages, text="Next page", command=lambda: self.turn_page(1))
        self.next_button.pack(side="right")
        self.previous_button = ttk.Button(pages, text="Previous page", command=lambda: self.turn_page(-1))
        self.previous_button.pack(side="right", padx=6)
        self.page_label = ttk.Label(pages, style="Surface.TLabel")
        self.page_label.pack(side="left")
        table_panel, self.purchases = make_table(parent)
        table_panel.pack(fill="both", expand=True)
        self.purchases.bind("<<TreeviewSelect>>", self.selection_changed)
        self.purchases.bind("<Double-1>", self.open_clicked_purchase)

    def build_statistics(self, parent):
        self.report_form = FilterForm(parent, self.database, self.run_report)
        self.report_form.configure(padding=0)
        self.report_form.submit.configure(text="Update statistics")
        self.report_form.pack(fill="x")
        ttk.Label(parent, text="A product filter includes every item in baskets containing that product.",
                  style="Surface.TLabel", foreground=MUTED).pack(anchor="w", pady=(6, 10))
        tools = ttk.Frame(parent, style="Surface.TFrame")
        tools.pack(fill="x", pady=(0, 8))
        ttk.Label(tools, text="Show", style="Surface.TLabel").pack(side="left", padx=(0, 8))
        self.report_choice = ttk.Combobox(tools, state="readonly", width=33)
        self.report_choice.pack(side="left")
        self.report_choice.bind("<<ComboboxSelected>>", lambda _event: self.show_report_table())
        ttk.Button(tools, text="Export this table…", command=self.export_report).pack(side="right")
        panel, self.report_table = make_table(parent)
        panel.pack(fill="both", expand=True)

    def build_related(self, parent):
        self.related_form = FilterForm(parent, self.database, self.run_related, product_required=True)
        self.related_form.configure(padding=0)
        self.related_form.pack(fill="x")
        self.related_status = ttk.Label(parent, text="Choose a product to see what shoppers buy alongside it.",
                                        style="Surface.TLabel", foreground=MUTED)
        self.related_status.pack(anchor="w", pady=(8, 12))
        tables = ttk.Frame(parent, style="Surface.TFrame")
        tables.pack(fill="both", expand=True)
        for side, title, explanation in (
            (0, "Most often bought together", "Ranked by the number of shared baskets"),
            (1, "Stronger associations", "Ranked by Lift, with at least five shared baskets"),
        ):
            tables.columnconfigure(side, weight=1, uniform="related")
            section = ttk.Frame(tables, style="Surface.TFrame")
            section.grid(row=0, column=side, sticky="nsew", padx=(0, 12) if side == 0 else (0, 0))
            ttk.Label(section, text=title, style="Field.TLabel").pack(anchor="w")
            ttk.Label(section, text=explanation, style="Surface.TLabel", foreground=MUTED).pack(anchor="w", pady=(2, 8))
            panel, table = make_table(section, height=5)
            panel.pack(fill="x")
            if side == 0:
                self.shared_table = table
            else:
                self.lift_table = table
        fill_table(self.shared_table, ("Product", "Shared baskets"), ())
        fill_table(self.lift_table, ("Product", "Shared baskets", "Lift"), ())

    def build_charts(self, parent):
        tools = ttk.Frame(parent, style="Surface.TFrame")
        tools.pack(fill="x", pady=(0, 8))
        self.chart_choice = ttk.Combobox(tools, state="readonly", values=CHART_NAMES, width=27)
        self.chart_choice.current(0)
        self.chart_choice.pack(side="left")
        self.chart_choice.bind("<<ComboboxSelected>>", lambda _event: self.do(self.show_chart))
        ttk.Button(tools, text="Generate charts", style="Primary.TButton",
                   command=lambda: self.do(self.generate_charts)).pack(side="left", padx=8)
        ttk.Button(tools, text="Save selected image…", command=self.export_chart).pack(side="right")
        self.chart_view = tk.Canvas(parent, background=WHITE, highlightthickness=0)
        self.chart_view.pack(fill="both", expand=True)
        self.chart_view.bind("<Configure>", lambda _event: self.do(self.show_chart))

    def do(self, action):
        try:
            return action()
        except OPERATION_ERRORS as error:
            self.status.set(str(error))

    def refresh(self):
        totals = self.database.basket_query(OVERVIEW_SQL, ALL_BASKETS).fetchone()
        for value, total in zip(self.metrics, totals):
            value.set(f"{total:,}")
        self.update_purchase_table()
        self.report = build_report(self.database, self.report_filters)
        self.show_report_table()
        fill_table(self.shared_table, ("Product", "Shared baskets"), ())
        fill_table(self.lift_table, ("Product", "Shared baskets", "Lift"), ())
        self.related_status.configure(text="Choose a product to see what shoppers buy alongside it.")
        self.chart_paths = ()
        self.chart_source = None
        self.show_chart()

    def update_purchase_table(self):
        offset = self.page * PURCHASE_PAGE_SIZE
        rows = self.database.purchase_rows(self.filters, limit=PURCHASE_PAGE_SIZE + 1, offset=offset).fetchall()
        if not rows and self.page:
            self.page -= 1
            return self.update_purchase_table()
        visible = rows[:PURCHASE_PAGE_SIZE]
        fill_table(self.purchases, PURCHASE_HEADERS, visible, (100, 90, 100, 120, 270))
        self.previous_button.configure(state="normal" if self.page else "disabled")
        self.next_button.configure(state="normal" if len(rows) > PURCHASE_PAGE_SIZE else "disabled")
        self.page_label.configure(text=f"Showing {offset + 1:,}–{offset + len(visible):,}" if visible else "No results")
        if visible:
            hint = "Leave filters blank to see all purchases. Type a product keyword or open the list."
        elif any(self.filters):
            hint = "No purchases match these filters. Clear a filter or check the date range."
        else:
            hint = "No purchases in this database. You can add a purchase or change the dataset."
        self.search_status.set(hint)
        self.selection_changed()

    def search(self):
        def apply():
            self.filters = self.purchase_form.filters()
            self.page = 0
            self.update_purchase_table()
            self.status.set("")

        self.do(apply)

    def clear_search(self):
        for value in self.purchase_form.values:
            value.set("")
        self.search()

    def turn_page(self, direction):
        self.page += direction
        self.do(self.update_purchase_table)

    def selection_changed(self, _event=None):
        state = "normal" if self.purchases.selection() else "disabled"
        self.edit_button.configure(state=state)
        self.delete_button.configure(state=state)

    def selected_purchase(self):
        selected = self.purchases.selection()
        return int(self.purchases.item(selected[0], "values")[0]) if selected else None

    def open_clicked_purchase(self, event):
        row = self.purchases.identify_row(event.y)
        if row:
            self.purchases.selection_set(row)
            self.edit_selected()

    def edit_selected(self):
        purchase_id = self.selected_purchase()
        if purchase_id is not None:
            self.do(lambda: self.edit_purchase(purchase_id))

    def edit_purchase(self, purchase_id=None):
        editing = purchase_id is not None
        details = self.database.purchase_details(purchase_id) if editing else ("", "", "")
        dialog = tk.Toplevel(self.root)
        dialog.title("Edit purchase" if editing else "Add purchase")
        dialog.transient(self.root)
        dialog.resizable(False, False)
        panel = ttk.Frame(dialog, padding=18)
        panel.pack(fill="both", expand=True)
        values = [tk.StringVar(dialog, value) for value in details]
        for index, (label, value) in enumerate(zip(("Member number", "Date (DD/MM/YYYY)", "Product"), values)):
            ttk.Label(panel, text=label).grid(row=index, column=0, sticky="w", padx=(0, 12), pady=5)
            field = ttk.Entry(panel, textvariable=value, width=29)
            field.grid(row=index, column=1, sticky="ew", pady=5)
            if index == 0:
                first_field = field
        error_label = ttk.Label(panel, foreground="#a12634", wraplength=340)
        error_label.grid(row=3, columnspan=2, sticky="w", pady=5)

        def save():
            try:
                purchase = clean_purchase(*(value.get() for value in values))
                if editing:
                    self.database.update_purchase(purchase_id, purchase)
                else:
                    self.database.add_purchase(purchase)
            except OPERATION_ERRORS as error:
                error_label.configure(text=str(error))
                return
            dialog.destroy()

            def update():
                self.refresh()
                self.status.set("Purchase updated." if editing else "Purchase added.")

            self.do(update)

        buttons = ttk.Frame(panel)
        buttons.grid(row=4, columnspan=2, sticky="e")
        ttk.Button(buttons, text="Cancel", command=dialog.destroy).pack(side="left", padx=5)
        ttk.Button(buttons, text="Save purchase", command=save, style="Primary.TButton").pack(side="left")
        dialog.bind("<Return>", lambda _event: save())
        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        dialog.grab_set()
        first_field.focus_set()

    def delete_purchase(self):
        purchase_id = self.selected_purchase()
        if purchase_id is None:
            return
        if messagebox.askyesno("Delete purchase", f"Permanently delete purchase {purchase_id}?", parent=self.root):
            def remove():
                self.database.delete_purchase(purchase_id)
                self.refresh()
                self.status.set("Purchase deleted.")
            self.do(remove)

    def run_report(self):
        def update():
            filters = self.report_form.filters()
            self.report = build_report(self.database, filters)
            self.report_filters = filters
            self.show_report_table()
            self.status.set("Statistics updated.")
        self.do(update)

    def show_report_table(self):
        index = max(0, self.report_choice.current())
        self.report_choice.configure(values=[title for title, _, _ in self.report])
        self.report_choice.current(index)
        _, fields, rows = self.report[index]
        fill_table(self.report_table, [field.replace("_", " ").capitalize() for field in fields], rows)

    def run_related(self):
        def update():
            member, product, start, end = self.related_form.filters()
            graph = build_graph(self.database, (member, "", start, end))
            shared = graph.recommendations(product, limit=5)
            lift = graph.lift_recommendations(product, limit=5, minimum_shared=DEFAULT_MINIMUM_LIFT_BASKETS)
            fill_table(self.shared_table, ("Product", "Shared baskets"), shared)
            fill_table(self.lift_table, ("Product", "Shared baskets", "Lift"),
                       [(item, count, f"{score:.3f}") for item, count, score in lift])
            self.related_status.configure(
                text=f"{product.capitalize()} · {graph.basket_count:,} baskets searched"
                if shared else "No products were bought with this item in the selected baskets."
            )
            self.status.set("")
        self.do(update)

    def generate_charts(self):
        self.chart_paths = save_charts(self.database, ALL_BASKETS, self.output / "charts")
        self.chart_source = None
        self.show_chart()
        self.status.set(f"Three charts saved to {self.chart_paths[0].parent.resolve()}")

    def show_chart(self):
        self.chart_view.delete("all")
        width = self.chart_view.winfo_width()
        height = self.chart_view.winfo_height()
        if not self.chart_paths:
            self.chart_view.create_text(width // 2, height // 2, text="Generate charts to preview the full dataset.",
                                        fill=MUTED, font=("Segoe UI", 11))
            return
        if width <= 1 or height <= 1:
            return

        from PIL import Image, ImageOps, ImageTk

        path = self.chart_paths[self.chart_choice.current()]
        if self.chart_source != path:
            with Image.open(path) as source:
                self.original_chart = source.copy()
            self.chart_source = path
        preview = ImageOps.contain(self.original_chart, (width, height), Image.Resampling.LANCZOS)
        self.chart_image = ImageTk.PhotoImage(preview, master=self.root)
        self.chart_view.create_image(width // 2, height // 2, image=self.chart_image)

    def save_path(self, name, suffix):
        return filedialog.asksaveasfilename(
            parent=self.root, initialfile=name, initialdir=self.output if self.output.is_dir() else None,
            defaultextension=suffix, filetypes=[("CSV files" if suffix == ".csv" else "PNG images", f"*{suffix}")],
        )

    def export_purchases(self):
        path = self.save_path("purchase_records.csv", ".csv")
        if path:
            def save():
                cursor = self.database.purchase_rows(self.filters)
                try:
                    write_csv(Path(path), PURCHASE_FIELDS, cursor)
                finally:
                    cursor.close()
                self.status.set(f"Purchase results saved to {path}")
            self.do(save)

    def export_report(self):
        title, fields, rows = self.report[self.report_choice.current()]
        path = self.save_path(f"{title.lower().replace(' ', '_')}.csv", ".csv")
        if path:
            def save():
                write_csv(Path(path), fields, rows)
                self.status.set(f"Statistics saved to {path}")
            self.do(save)

    def export_chart(self):
        if not self.chart_paths:
            self.status.set("Generate charts before saving an image.")
            return
        source = self.chart_paths[self.chart_choice.current()]
        path = self.save_path(source.name, ".png")
        if path:
            def save():
                Path(path).write_bytes(source.read_bytes())
                self.status.set(f"Chart saved to {path}")
            self.do(save)

    def change_dataset(self):
        path = filedialog.askopenfilename(parent=self.root, filetypes=[("CSV files", "*.csv")])
        if not path:
            return
        if self.database.has_purchases() and not messagebox.askyesno(
            "Replace purchases?", "This will replace all purchases, including manual edits. Continue?",
            parent=self.root,
        ):
            return

        def load():
            messages = store_dataset(self.database, read_purchases(path))
            self.filters = ALL_BASKETS
            self.report_filters = ALL_BASKETS
            self.page = 0
            for form in (self.purchase_form, self.report_form, self.related_form):
                for value in form.values:
                    value.set("")
            self.refresh()
            self.status.set(messages[0])
        self.do(load)


def main():
    root = tk.Tk()
    root.withdraw()
    try:
        paths = load_config(CONFIG_PATH)
        paths["database"].parent.mkdir(parents=True, exist_ok=True)
        database = BasketDatabase(paths["database"])
    except OPERATION_ERRORS as error:
        messagebox.showerror("Could not open Supermarket Basket Analytics", str(error), parent=root)
        root.destroy()
        return 1

    try:
        app = BasketApp(root, database, paths["output"])
        try:
            messages = load_initial_dataset(database)
            if messages:
                app.status.set(messages[0])
        except OPERATION_ERRORS as error:
            app.status.set(f"Could not load the dataset. Use Change dataset to try again. {error}")
        app.refresh()
        root.deiconify()
        root.mainloop()
    finally:
        database.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
