"""Desktop interface for Supermarket Basket Analytics."""

import csv
import sqlite3
import tkinter as tk
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from tkinter import filedialog, font, messagebox, ttk

from analysis import OVERVIEW_SQL, build_graph, build_report
from charts import save_charts
from data import clean_date, clean_item, clean_member, read_purchases
from database import BasketDatabase
from gui_widgets import (
    BACKGROUND, BORDER, ERROR, MUTED, WHITE, FilterForm, configure_styles,
    display_date, fill_table, filter_scope, make_table, validation_error, wrapping_label,
)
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


OPERATION_ERRORS = (ValueError, OSError, sqlite3.Error, csv.Error, ImportError, tk.TclError)
PURCHASE_FIELDS = ("purchase_id", "basket_id", "member_number", "date", "item")
PURCHASE_HEADERS = ("Purchase ID", "Basket ID", "Member number", "Date", "Product")
CHART_NAMES = ("Popular products", "Shopping by month", "Basket sizes")
SHARED_HEADERS = ("Product", "Shared baskets")
LIFT_HEADERS = (*SHARED_HEADERS, "Lift")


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
        self.chart_source = None
        self.chart_timer = None
        self.chart_hint = "Generate charts to preview the full dataset."
        self.compact = None
        self.database_file = database.connection.execute("PRAGMA database_list").fetchone()[2]
        self.executor = ThreadPoolExecutor(max_workers=1)
        self.job = None
        self.job_timer = None
        self.closing = False
        self.import_details = []
        self.search_status = tk.StringVar(root)
        self.status = tk.StringVar(root, "Ready")
        self.metrics = [tk.StringVar(root, "—") for _ in range(4)]

        root.title("Supermarket Basket Analytics")
        max_width, max_height = root.maxsize()
        width, height = min(1120, max_width - 24), min(760, max_height - 68)
        root.geometry(f"{width}x{height}")
        root.minsize(min(740, width), min(540, height))
        root.configure(background=BACKGROUND)
        root.protocol("WM_DELETE_WINDOW", self.close)
        configure_styles(root)
        body = self.body = ttk.Frame(root, padding=(24, 12, 24, 8))
        body.pack(fill="both", expand=True)
        self.build_header()
        footer = ttk.Frame(body)
        footer.pack(side="bottom", fill="x", pady=(6, 0))
        self.details_button = ttk.Button(footer, text="Import details…", command=self.show_import_details)
        self.status_label = wrapping_label(footer, textvariable=self.status, style="Muted.TLabel")
        self.status_label.pack(side="left", fill="x", expand=True)
        tabs = self.tabs = ttk.Notebook(body)
        tabs.pack(fill="both", expand=True)
        tabs.enable_traversal()
        purchases = self.add_tab(tabs, "Purchases")
        statistics = self.add_tab(tabs, "Statistics")
        related = self.add_tab(tabs, "Related products")
        charts = self.add_tab(tabs, "Charts")
        self.build_purchases(purchases)
        self.build_statistics(statistics)
        self.build_related(related)
        self.build_charts(charts)
        self.body.bind("<Configure>", self.resize)
        root.after_idle(self.purchase_form.product.focus_set)

    def build_header(self):
        header = ttk.Frame(self.body)
        header.pack(fill="x", pady=(0, 12))
        ttk.Label(header, text="Supermarket Basket Analytics", style="Title.TLabel").pack(side="left")
        self.dataset_button = ttk.Button(header, text="Change dataset…", command=self.change_dataset)
        self.dataset_button.pack(side="right")

    def build_metrics(self, parent):
        ttk.Label(parent, text="All data", style="Heading.TLabel").pack(anchor="w", pady=(0, 8))
        strip = ttk.Frame(parent, style="Surface.TFrame")
        strip.pack(fill="x")
        for index, (label, value) in enumerate(zip(("Purchases", "Members", "Products", "Baskets"), self.metrics)):
            strip.columnconfigure(index, weight=1, uniform="metric")
            card = ttk.Frame(strip, style="Surface.TFrame", padding=(14, 7))
            card.grid(row=0, column=index, sticky="ew", padx=(0, 8) if index < 3 else (0, 0))
            ttk.Label(card, text=label, style="Hint.TLabel").pack(anchor="w")
            ttk.Label(card, textvariable=value, style="Metric.TLabel").pack(anchor="w")
        ttk.Separator(parent).pack(fill="x", pady=(8, 12))
        self.average = ttk.Label(parent, style="Surface.TLabel")
        self.average.pack(anchor="w")

    def add_tab(self, notebook, label):
        frame = ttk.Frame(notebook, padding=14, style="Surface.TFrame")
        notebook.add(frame, text=label)
        return frame

    def build_purchases(self, parent):
        self.purchase_form = FilterForm(parent, self.database, self.search, text="Search", clear=self.clear_search)
        self.purchase_form.pack(fill="x")
        ttk.Label(parent, text="Dates: DD/MM/YYYY", style="Hint.TLabel").pack(anchor="w", pady=(4, 12))
        tools = ttk.Frame(parent, style="Surface.TFrame")
        tools.pack(fill="x", pady=(0, 8))
        self.add_button = ttk.Button(tools, text="Add purchase", command=self.edit_purchase)
        self.add_button.pack(side="left")
        self.edit_button = ttk.Button(tools, text="Edit", command=self.edit_selected, state="disabled")
        self.edit_button.pack(side="left", padx=8)
        self.delete_button = ttk.Button(tools, text="Delete…", command=self.delete_purchase, state="disabled")
        self.delete_button.pack(side="left")
        self.purchase_export = ttk.Button(tools, text="Export results…", command=self.export_purchases)
        self.purchase_export.pack(side="right")
        ttk.Label(tools, text="All matches", style="Hint.TLabel").pack(side="right", padx=8)
        wrapping_label(parent, textvariable=self.search_status, style="Hint.TLabel").pack(fill="x", pady=(0, 8))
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
        self.purchases.bind("<Return>", lambda _event: self.edit_selected())

    def build_statistics(self, parent):
        self.report_form = FilterForm(parent, self.database, self.run_report, text="Update statistics")
        self.report_form.pack(fill="x")
        ttk.Label(parent, text="Dates: DD/MM/YYYY", style="Hint.TLabel").pack(anchor="w", pady=(4, 2))
        wrapping_label(parent, text="Includes all items in baskets containing the selected product.",
                       style="Hint.TLabel").pack(fill="x", pady=(0, 12))
        tools = ttk.Frame(parent, style="Surface.TFrame")
        tools.pack(fill="x", pady=(0, 8))
        ttk.Label(tools, text="Statistics table", style="Surface.TLabel").pack(side="left", padx=(0, 8))
        self.report_choice = ttk.Combobox(tools, state="readonly", width=27)
        self.report_choice.pack(side="left")
        self.report_choice.bind("<<ComboboxSelected>>", lambda _event: self.show_report_table())
        self.report_export = ttk.Button(tools, text="Export this table…", command=self.export_report)
        self.report_export.pack(side="right")
        self.report_content = ttk.Frame(parent, style="Surface.TFrame")
        self.report_content.pack(fill="both", expand=True)
        self.overview = ttk.Frame(self.report_content, style="Surface.TFrame")
        self.build_metrics(self.overview)
        self.report_scope = wrapping_label(self.report_content, style="Hint.TLabel")
        self.report_panel, self.report_table = make_table(self.report_content)

    def build_related(self, parent):
        self.related_form = FilterForm(parent, self.database, self.run_related,
                                       text="Find related products", product_first=True)
        self.related_form.pack(fill="x")
        ttk.Label(parent, text="Dates: DD/MM/YYYY", style="Hint.TLabel").pack(anchor="w", pady=(4, 8))
        self.related_status = wrapping_label(parent, style="Hint.TLabel")
        self.related_status.pack(fill="x", pady=(0, 8))
        viewport = ttk.Frame(parent, style="Surface.TFrame")
        viewport.pack(fill="both", expand=True)
        canvas = self.related_canvas = tk.Canvas(viewport, background=WHITE, highlightthickness=0,
                                                 width=1, height=1, takefocus=False)
        canvas.pack(side="left", fill="both", expand=True)
        self.related_scroll = ttk.Scrollbar(viewport, command=canvas.yview)
        canvas.configure(yscrollcommand=self.related_scroll.set)
        tables = self.related_tables = ttk.Frame(canvas, style="Surface.TFrame")
        self.related_window = canvas.create_window(0, 0, window=tables, anchor="nw")
        canvas.bind("<Configure>", lambda _event: self.fit_related_viewport())
        tables.bind("<Configure>", lambda _event: canvas.configure(scrollregion=canvas.bbox("all")))
        self.related_sections = []
        self.related_notes = []
        for title, explanation in (
            ("Most often bought together", "Ranked by the number of shared baskets."),
            ("Highest Lift", "Lift above 1 means the products appear together more often than expected. "
             f"At least {DEFAULT_MINIMUM_LIFT_BASKETS} shared baskets are required."),
        ):
            section = ttk.Frame(tables, style="Surface.TFrame")
            section.columnconfigure(0, weight=1)
            ttk.Label(section, text=title, style="Heading.TLabel").grid(row=0, sticky="w")
            wrapping_label(section, text=explanation, style="Hint.TLabel").grid(row=1, sticky="new", pady=(2, 6))
            note = wrapping_label(section, style="Surface.TLabel")
            panel, table = make_table(section, height=5)
            panel.grid(row=3, sticky="ew")
            self.related_sections.append(section)
            self.related_notes.append(note)
            if len(self.related_sections) == 1:
                self.shared_table = table
            else:
                self.lift_table = table
            table.bind("<FocusIn>", lambda _event, target=section: self.reveal_related_section(target))
            for widget in (section, note, panel, table, *section.winfo_children()):
                widget.bind("<MouseWheel>", self.scroll_related)
                widget.bind("<Button-4>", self.scroll_related)
                widget.bind("<Button-5>", self.scroll_related)
        canvas.bind("<MouseWheel>", self.scroll_related)
        canvas.bind("<Button-4>", self.scroll_related)
        canvas.bind("<Button-5>", self.scroll_related)
        self.layout_related(False)

    def build_charts(self, parent):
        tools = ttk.Frame(parent, style="Surface.TFrame")
        tools.pack(fill="x", pady=(0, 8))
        ttk.Label(tools, text="Chart", style="Surface.TLabel").pack(side="left", padx=(0, 8))
        self.chart_choice = ttk.Combobox(tools, state="readonly", values=CHART_NAMES, width=23)
        self.chart_choice.current(0)
        self.chart_choice.pack(side="left")
        self.chart_choice.bind("<<ComboboxSelected>>", lambda _event: self.do(self.show_chart))
        self.generate_button = ttk.Button(tools, text="Generate charts", style="Primary.TButton",
                                          command=self.generate_charts)
        self.generate_button.pack(side="left", padx=8)
        self.chart_export = ttk.Button(tools, text="Save selected image…", command=self.export_chart, state="disabled")
        self.chart_export.pack(side="right")
        ttk.Label(parent, text="All data", style="Hint.TLabel").pack(anchor="w", pady=(0, 8))
        self.chart_view = tk.Canvas(parent, background=WHITE, highlightbackground=BORDER, highlightthickness=1,
                                    width=1, height=1, takefocus=False)
        self.chart_view.pack(fill="both", expand=True)
        self.chart_view.bind("<Configure>", self.queue_chart)

    def resize(self, event):
        text_width = font.nametofont("TkDefaultFont").measure("Supermarket Basket Analytics")
        compact = event.width < max(950, round(text_width * 4.5))
        if compact == self.compact:
            return
        self.compact = compact
        margin = 12 if compact else 24
        self.body.configure(padding=(margin, 12, margin, 8))
        for tab in self.tabs.tabs():
            self.root.nametowidget(tab).configure(padding=12 if compact else 16)
        for form in (self.purchase_form, self.report_form, self.related_form):
            form.layout(compact)
        self.layout_related(compact)

    def layout_related(self, compact):
        tables = self.related_tables
        tables.columnconfigure(0, weight=1, uniform="related")
        tables.columnconfigure(1, weight=0 if compact else 1, uniform="" if compact else "related")
        tables.rowconfigure(0, weight=1, uniform="related")
        tables.rowconfigure(1, weight=int(compact), uniform="related" if compact else "")
        note_height = font.nametofont("TkDefaultFont").metrics("linespace") * 2 + 8
        for index, section in enumerate(self.related_sections):
            section.rowconfigure(1, minsize=0 if compact else note_height)
            section.grid(row=index if compact else 0, column=0 if compact else index, sticky="nsew",
                         padx=(0, 12 if index == 0 and not compact else 0),
                         pady=(0, 10 if index == 0 and compact else 0))
        if compact:
            self.related_scroll.pack(side="right", fill="y")
        else:
            self.related_scroll.pack_forget()
            self.related_canvas.yview_moveto(0)
        self.fit_related_viewport()

    def fit_related_viewport(self):
        canvas = self.related_canvas
        canvas.itemconfigure(self.related_window, width=canvas.winfo_width(),
                             height=0 if self.compact else canvas.winfo_height())

    def reveal_related_section(self, section):
        if self.compact:
            tables = self.related_tables
            canvas = self.related_canvas
            top = section.winfo_y()
            bottom = top + section.winfo_height()
            start = canvas.canvasy(0)
            if top < start or bottom > start + canvas.winfo_height():
                canvas.yview_moveto(top / max(1, tables.winfo_height()))

    def scroll_related(self, event):
        if self.compact:
            amount = -1 if event.num == 4 or event.delta > 0 else 1
            self.related_canvas.yview_scroll(amount, "units")
            return "break"

    def notify(self, text, *, error=False):
        self.status_label.configure(foreground=ERROR if error else MUTED)
        self.status.set(text)

    def do(self, action):
        try:
            return action()
        except OPERATION_ERRORS as error:
            self.notify(f"Could not complete the action. {error}", error=True)

    def refresh(self, purchase_id=None):
        totals = self.database.basket_query(OVERVIEW_SQL, ALL_BASKETS).fetchone()
        for value, total in zip(self.metrics, totals):
            value.set(f"{total:,}")
        average = totals[-1]
        self.average.configure(text="Average basket size  ·  " +
                               (f"{average:,.2f} purchase records per basket" if average is not None else "—"))
        self.update_purchase_table(purchase_id)
        self.report = build_report(self.database, self.report_filters)
        self.show_report_table()
        self.set_related_tables((), ())
        self.related_status.configure(text="Choose a product to see what shoppers buy with it.")
        if self.chart_paths:
            self.chart_hint = "Purchases changed. Generate charts to update the preview."
        self.chart_paths = ()
        self.chart_source = None
        self.chart_image = None
        self.show_chart()

    def update_purchase_table(self, purchase_id=None):
        while True:
            offset = self.page * PURCHASE_PAGE_SIZE
            rows = self.database.purchase_rows(self.filters, limit=PURCHASE_PAGE_SIZE + 1, offset=offset).fetchall()
            if rows or not self.page:
                break
            self.page -= 1
        visible = [(pid, bid, member, display_date(day), item)
                   for pid, bid, member, day, item in rows[:PURCHASE_PAGE_SIZE]]
        fill_table(self.purchases, PURCHASE_HEADERS, visible, (100, 90, 125, 112, 185),
                   numeric=(0, 1, 2), stretch=(4,))
        for key, row in zip(self.purchases.get_children(), visible):
            if row[0] == purchase_id:
                self.purchases.focus(key)
                self.purchases.selection_set(key)
                self.purchases.see(key)
                break
        self.previous_button.configure(state="normal" if self.page else "disabled")
        self.next_button.configure(state="normal" if len(rows) > PURCHASE_PAGE_SIZE else "disabled")
        self.page_label.configure(text=f"Showing {offset + 1:,}–{offset + len(visible):,}" if visible else "No results")
        self.purchase_export.configure(state="normal" if visible else "disabled")
        hint = filter_scope(self.filters)
        if not visible:
            hint += "  ·  " + ("No matching purchases. Adjust or clear the filters." if any(self.filters)
                              else "No purchases yet. Add a purchase or change the dataset.")
        self.search_status.set(hint)
        self.selection_changed()

    def search(self):
        def apply():
            filters = self.purchase_form.filters()
            if filters is not None:
                self.filters = filters
                self.page = 0
                self.update_purchase_table()

        if not self.job:
            self.do(apply)

    def clear_search(self):
        if not self.job:
            self.purchase_form.reset()
            self.search()

    def turn_page(self, direction):
        button = self.next_button if direction > 0 else self.previous_button
        if self.job or button.instate(["disabled"]):
            return
        self.page += direction
        self.do(self.update_purchase_table)
        if button.instate(["disabled"]) and self.root.focus_get() == button:
            self.purchases.focus_set()
            first = self.purchases.get_children()
            if first:
                self.purchases.focus(first[0])
                self.purchases.selection_set(first[0])

    def selection_changed(self, _event=None):
        state = "normal" if self.purchases.selection() and not self.job else "disabled"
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
        if purchase_id is not None and not self.job:
            self.do(lambda: self.edit_purchase(purchase_id))

    def open_dialog(self, title):
        previous = self.root.focus_get()
        dialog = tk.Toplevel(self.root)
        dialog.withdraw()
        dialog.title(title)
        dialog.transient(self.root)
        dialog.resizable(False, False)
        panel = ttk.Frame(dialog, padding=20, style="Surface.TFrame")
        panel.pack(fill="both", expand=True)

        def dismiss(_event=None):
            dialog.destroy()
            if previous and previous.winfo_exists():
                previous.focus_set()
            return "break"

        dialog.protocol("WM_DELETE_WINDOW", dismiss)
        dialog.bind("<Escape>", dismiss)
        return dialog, panel, dismiss

    def show_dialog(self, dialog, initial_focus):
        dialog.update_idletasks()
        x = self.root.winfo_rootx() + max(0, (self.root.winfo_width() - dialog.winfo_reqwidth()) // 2)
        y = self.root.winfo_rooty() + max(0, (self.root.winfo_height() - dialog.winfo_reqheight()) // 2)
        dialog.geometry(f"+{x}+{y}")
        dialog.deiconify()
        dialog.wait_visibility()
        dialog.grab_set()
        initial_focus.focus_set()

    def confirm(self, title, detail, action, callback):
        dialog, panel, dismiss = self.open_dialog(title)
        ttk.Label(panel, text=detail, wraplength=395, justify="left", style="Surface.TLabel").pack(anchor="w")
        buttons = ttk.Frame(panel, style="Surface.TFrame")
        buttons.pack(anchor="e", pady=(16, 0))
        cancel = ttk.Button(buttons, text="Cancel", command=dismiss)
        cancel.pack(side="left", padx=(0, 8))

        def accept(_event=None):
            dismiss()
            self.do(callback)
            return "break"

        commit = ttk.Button(buttons, text=action, style="Danger.TButton", command=accept)
        commit.pack(side="left")
        cancel.bind("<Return>", dismiss)
        commit.bind("<Return>", accept)
        self.show_dialog(dialog, cancel)

    def edit_purchase(self, purchase_id=None):
        if self.job:
            return
        editing = purchase_id is not None
        details = ("", "", "")
        if editing:
            member, date, product = self.database.purchase_details(purchase_id)
            details = member, display_date(date), product
        dialog, panel, dismiss = self.open_dialog("Edit purchase" if editing else "Add purchase")
        panel.columnconfigure(0, weight=1)
        fields = []
        labels = ("Member number", "Date (DD/MM/YYYY)", "Product")
        for index, (label, initial, cleaner) in enumerate(zip(labels, details, (clean_member, clean_date, clean_item))):
            row = index * 3
            ttk.Label(panel, text=label, style="Surface.TLabel").grid(row=row, sticky="w", pady=(4, 4))
            value = tk.StringVar(dialog, value=initial)
            entry = ttk.Entry(panel, textvariable=value, width=34)
            entry.grid(row=row + 1, sticky="ew", pady=(0, 4))
            hint = ttk.Label(panel, style="Error.TLabel", wraplength=300)
            hint.grid(row=row + 2, sticky="w", pady=(0, 4))
            hint.grid_remove()
            value.trace_add("write", lambda *_args, widget=entry, error=hint: FilterForm.clear_error(widget, error))
            fields.append((entry, value, hint, cleaner))
        failure = ttk.Label(panel, style="Error.TLabel", wraplength=300)
        failure.grid(row=9, sticky="w", pady=(4, 0))
        failure.grid_remove()

        def save(_event=None):
            purchase = []
            for entry, value, hint, cleaner in fields:
                try:
                    purchase.append(cleaner(value.get()))
                except ValueError as error:
                    message = "Enter a valid date in DD/MM/YYYY format." if cleaner is clean_date else str(error)
                    validation_error(entry, hint, message)
                    return "break"
            try:
                if editing:
                    self.database.update_purchase(purchase_id, purchase)
                    saved_id = purchase_id
                else:
                    saved_id = self.database.add_purchase(purchase)
            except OPERATION_ERRORS as error:
                failure.configure(text=f"Could not save the purchase. {error}")
                failure.grid()
                return "break"

            dismiss()

            def update():
                self.refresh(saved_id)
                self.notify("Purchase updated." if editing else "Purchase added.")

            self.do(update)
            return "break"

        buttons = ttk.Frame(panel, style="Surface.TFrame")
        buttons.grid(row=10, sticky="e", pady=(12, 0))
        cancel = ttk.Button(buttons, text="Cancel", command=dismiss)
        cancel.pack(side="left", padx=(0, 8))
        commit = ttk.Button(buttons, text="Save purchase", command=save, style="Primary.TButton")
        commit.pack(side="left")
        cancel.bind("<Return>", dismiss)
        commit.bind("<Return>", save)
        for entry, *_ in fields:
            entry.bind("<Return>", save)
        self.show_dialog(dialog, fields[0][0])

    def delete_purchase(self):
        selected = self.purchases.selection()
        if not selected or self.job:
            return
        purchase_id, _, _, date, product = self.purchases.item(selected[0], "values")

        def remove():
            self.database.delete_purchase(int(purchase_id))
            self.refresh()
            self.purchases.focus_set()
            self.notify("Purchase deleted.")

        self.confirm("Delete purchase?", f"{product}\n{date}  ·  Purchase ID {purchase_id}\n\n"
                     "This purchase will be permanently deleted.", "Delete purchase", remove)
    def run_report(self):
        def update():
            filters = self.report_form.filters()
            if filters is not None:
                self.report = build_report(self.database, filters)
                self.report_filters = filters
                self.show_report_table()
        if not self.job:
            self.do(update)

    def show_report_table(self):
        index = max(0, self.report_choice.current())
        self.report_choice.configure(values=[title for title, _, _ in self.report])
        self.report_choice.current(index)
        title, fields, rows = self.report[index]
        self.overview.pack_forget()
        self.report_panel.pack_forget()
        self.report_scope.pack_forget()
        if title == "Overview":
            self.overview.pack(fill="x")
            if not any(self.report_filters):
                return
            scope = "Filtered results  ·  " + filter_scope(self.report_filters)
            self.report_scope.pack(fill="x", pady=(12, 8))
        else:
            scope = filter_scope(self.report_filters)
            self.report_scope.pack(fill="x", pady=(0, 8))
        if not rows or (title == "Overview" and not rows[0][0]):
            scope += "  ·  No results for this table. Adjust the filters."
        self.report_scope.configure(text=scope)
        self.report_panel.pack(fill="both", expand=True)
        labels = {"item": "Product", "item_1": "First product", "item_2": "Second product"}
        headers = [labels.get(field, field.replace("_", " ").capitalize()) for field in fields]
        stretch = tuple(i for i, field in enumerate(fields) if field.startswith("item"))
        numeric = tuple(i for i, field in enumerate(fields) if i not in stretch and field != "month")
        display = [tuple("—" if value is None else f"{value:,}" if isinstance(value, (int, float)) else value
                         for value in row) for row in rows]
        fill_table(self.report_table, headers, display, [135] * len(fields), numeric=numeric, stretch=stretch)

    def set_related_tables(self, shared, lift, *, queried=False):
        fill_table(self.shared_table, SHARED_HEADERS, shared, (175, 120), numeric=(1,), stretch=(0,))
        fill_table(self.lift_table, LIFT_HEADERS, lift, (175, 120, 65), numeric=(1, 2), stretch=(0,))
        for note in self.related_notes:
            note.grid_remove()
        if queried and not shared:
            note = self.related_notes[0]
            note.configure(text="No products were bought together in this selection.")
            note.grid(row=2, sticky="ew", pady=(0, 6))
        if queried and shared and not lift:
            note = self.related_notes[1]
            note.configure(text=f"No pair reached {DEFAULT_MINIMUM_LIFT_BASKETS} shared baskets.")
            note.grid(row=2, sticky="ew", pady=(0, 6))

    def run_related(self):
        def update():
            filters = self.related_form.filters()
            if filters is None:
                return
            member, product, start, end = filters
            graph = build_graph(self.database, (member, "", start, end))
            shared = graph.recommendations(product, limit=5)
            lift = graph.lift_recommendations(product, limit=5, minimum_shared=DEFAULT_MINIMUM_LIFT_BASKETS)
            self.set_related_tables(shared, [(item, count, f"{score:.3f}") for item, count, score in lift],
                                    queried=True)
            self.related_status.configure(
                text=f"{filter_scope(filters)}  ·  {graph.basket_count:,} baskets analysed"
            )
        if not self.job:
            self.do(update)

    def generate_charts(self):
        def ready(paths):
            self.chart_paths = paths
            self.chart_source = None
            self.notify("Three charts generated.")

        self.start_job("Generating charts…", lambda db: save_charts(db, ALL_BASKETS, self.output / "charts"),
                       ready, "Could not generate charts. Check the dataset and try again.")

    def queue_chart(self, _event=None):
        if self.chart_timer is not None:
            self.root.after_cancel(self.chart_timer)
        self.chart_timer = self.root.after(80, self.render_chart)

    def render_chart(self):
        self.chart_timer = None
        self.do(self.show_chart)

    def show_chart(self):
        self.chart_view.delete("all")
        self.chart_export.state(["disabled"])
        width = self.chart_view.winfo_width()
        height = self.chart_view.winfo_height()
        if not self.chart_paths:
            self.chart_view.create_text(width // 2, height // 2, text=self.chart_hint, fill=MUTED,
                                        width=max(1, width - 24), justify="center")
            return
        if width <= 1 or height <= 1:
            return

        from PIL import Image, ImageOps, ImageTk

        path = self.chart_paths[self.chart_choice.current()]
        if self.chart_source != path:
            with Image.open(path) as source:
                self.original_chart = source.copy()
            self.chart_source = path
        preview = ImageOps.contain(self.original_chart, (max(1, width - 12), max(1, height - 12)),
                                   Image.Resampling.LANCZOS)
        self.chart_image = ImageTk.PhotoImage(preview, master=self.root)
        self.chart_view.create_image(width // 2, height // 2, image=self.chart_image)
        if not self.job:
            self.chart_export.state(["!disabled"])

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
                self.notify(f"All matching purchases exported to {Path(path).name}.")
            self.do(save)

    def export_report(self):
        title, fields, rows = self.report[self.report_choice.current()]
        path = self.save_path(f"{title.lower().replace(' ', '_')}.csv", ".csv")
        if path:
            def save():
                write_csv(Path(path), fields, rows)
                self.notify(f"Statistics exported to {Path(path).name}.")
            self.do(save)

    def export_chart(self):
        if not self.chart_paths:
            self.notify("Generate charts before saving an image.")
            return
        source = self.chart_paths[self.chart_choice.current()]
        path = self.save_path(source.name, ".png")
        if path:
            def save():
                Path(path).write_bytes(source.read_bytes())
                self.notify(f"Chart saved to {Path(path).name}.")
            self.do(save)

    def change_dataset(self):
        if self.job:
            return
        path = filedialog.askopenfilename(parent=self.root, filetypes=[("CSV files", "*.csv")])
        if not path:
            return
        self.confirm("Change dataset?", f"{Path(path).name}\n\n"
                     "Importing this CSV replaces all existing purchases, including manual edits.",
                     "Replace dataset", lambda: self.import_dataset(path))

    def import_dataset(self, path):
        def ready(messages):
            self.filters = ALL_BASKETS
            self.report_filters = ALL_BASKETS
            self.page = 0
            for form in (self.purchase_form, self.report_form, self.related_form):
                form.reset()
            self.report_choice.current(0)
            self.refresh()
            self.show_import_result(messages)

        self.start_job(f"Importing {Path(path).name}…", lambda db: store_dataset(db, read_purchases(path)),
                       ready, "Could not import this CSV. Check the file and try again.")

    def show_import_result(self, messages):
        if messages:
            self.notify(messages[0])
            self.import_details = messages[1:]
            self.details_button.pack_forget()
            if self.import_details:
                self.details_button.pack(side="right", padx=(8, 0))

    def show_import_details(self):
        dialog, panel, dismiss = self.open_dialog("Import details")
        ttk.Label(panel, text="\n".join(self.import_details), wraplength=430, justify="left",
                  style="Surface.TLabel").pack(anchor="w")
        close = ttk.Button(panel, text="Close", command=dismiss)
        close.pack(anchor="e", pady=(12, 0))
        close.bind("<Return>", dismiss)
        self.show_dialog(dialog, close)

    def start_job(self, status, task, success, error_message):
        if self.job:
            return
        self.notify(status)
        buttons = (self.dataset_button, self.add_button, self.generate_button, self.report_export,
                   self.purchase_form.submit, self.report_form.submit, self.related_form.submit,
                   self.next_button, self.previous_button, self.edit_button, self.delete_button,
                   self.purchase_export, self.chart_export)
        enabled = [button for button in buttons if button.instate(["!disabled"])]
        for button in enabled:
            button.state(["disabled"])

        def run():
            database = BasketDatabase(self.database_file)
            try:
                return task(database)
            finally:
                database.close()

        def run_in_memory(job):
            try:
                job.set_result(task(self.database))
            except Exception as error:
                job.set_exception(error)

        def finish():
            self.job_timer = None
            if not self.job.done():
                self.job_timer = self.root.after(60, finish)
                return
            job, self.job = self.job, None
            if self.closing:
                self.close()
                return
            for button in enabled:
                button.state(["!disabled"])
            self.selection_changed()
            try:
                success(job.result())
            except OPERATION_ERRORS as error:
                self.notify(f"{error_message} {error}", error=True)
            self.do(self.show_chart)

        if self.database_file:
            self.job = self.executor.submit(run)
        else:
            self.job = Future()
            self.root.after_idle(run_in_memory, self.job)
        self.job_timer = self.root.after(60, finish)

    def close(self):
        if self.job and not self.job.done():
            self.closing = True
            self.notify("Finishing the current operation before closing…")
            return
        for timer in (self.chart_timer, self.job_timer):
            if timer is not None:
                self.root.after_cancel(timer)
        self.executor.shutdown()
        self.root.destroy()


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
        app.refresh()
        root.deiconify()
        if not database.has_purchase_history():
            def ready(messages):
                app.refresh()
                app.show_import_result(messages)

            app.start_job("Loading the course dataset…", load_initial_dataset, ready,
                          "Could not load the dataset. Use Change dataset to try again.")
        root.mainloop()
    finally:
        database.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
