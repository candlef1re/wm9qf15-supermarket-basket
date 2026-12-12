"""Shared Tk widgets, styles and formatting for the desktop interface."""

import tkinter as tk
from datetime import date
from tkinter import font, ttk

from data import clean_date, clean_item, clean_member


BACKGROUND = "#F5F7F8"
WHITE = "#FFFFFF"
INK = "#18262D"
MUTED = "#51616B"
BORDER = "#DCE4E7"
FIELD_BORDER = "#788A92"
ACCENT = "#0B6F69"
HOVER = "#095A55"
SELECTED = "#D9F0ED"
ERROR = "#A12634"


def configure_styles(root):
    available = font.families(root)
    family = "Segoe UI" if "Segoe UI" in available else font.nametofont("TkDefaultFont").actual("family")
    font.nametofont("TkDefaultFont", root=root).configure(family=family, size=10)
    root.bind_class("TButton", "<Return>", lambda event: event.widget.invoke())
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", font=(family, 10), background=BACKGROUND, foreground=INK)
    style.configure("Surface.TFrame", background=WHITE)
    style.configure("Surface.TLabel", background=WHITE)
    style.configure("Title.TLabel", font=(family, 19, "bold"))
    style.configure("Heading.TLabel", background=WHITE, font=(family, 12, "bold"))
    style.configure("Muted.TLabel", foreground=MUTED)
    style.configure("Hint.TLabel", background=WHITE, foreground=MUTED)
    style.configure("Error.TLabel", background=WHITE, foreground=ERROR)
    style.configure("Metric.TLabel", background=WHITE, font=(family, 22, "bold"))
    style.configure("TButton", padding=(10, 5), background=WHITE, bordercolor=FIELD_BORDER,
                    lightcolor=WHITE, darkcolor=WHITE, focuscolor=ACCENT, focusthickness=2)
    style.map("TButton", background=[("disabled", BACKGROUND), ("pressed", SELECTED), ("active", "#EEF5F4")],
              foreground=[("disabled", MUTED)], bordercolor=[("focus", ACCENT)])
    for name, color, hover, pressed in (
        ("Primary", ACCENT, HOVER, "#064642"),
        ("Danger", ERROR, "#85202B", "#681922"),
    ):
        background = [("disabled", BACKGROUND), ("pressed", pressed), ("active", hover)]
        style.configure(f"{name}.TButton", background=color, foreground=WHITE, bordercolor=color,
                        lightcolor=color, darkcolor=color, focuscolor=WHITE)
        style.map(f"{name}.TButton", background=background, lightcolor=background, darkcolor=background,
                  foreground=[("disabled", MUTED)], bordercolor=[("focus", INK)])
    for name in ("TEntry", "TCombobox"):
        style.configure(name, padding=(7, 5), fieldbackground=WHITE, bordercolor=FIELD_BORDER,
                        lightcolor=WHITE, darkcolor=WHITE)
        style.map(name, bordercolor=[("invalid", ERROR), ("focus", ACCENT)],
                  fieldbackground=[("disabled", BACKGROUND), ("readonly", WHITE)])
    style.configure("TNotebook", borderwidth=1, bordercolor=BORDER, lightcolor=BORDER, darkcolor=BORDER)
    style.configure("TNotebook.Tab", padding=(14, 8), focuscolor=ACCENT, focusthickness=2,
                    bordercolor=BORDER, lightcolor=BORDER, darkcolor=BORDER)
    style.map("TNotebook.Tab", background=[("selected", WHITE), ("active", SELECTED)],
              foreground=[("selected", HOVER)])
    style.configure("Treeview", background=WHITE, fieldbackground=WHITE,
                    rowheight=font.Font(root=root, family=family, size=10).metrics("linespace") + 10,
                    borderwidth=1, bordercolor=BORDER)
    style.configure("Treeview.Heading", background=BACKGROUND, foreground=INK,
                    font=(family, 10, "bold"), padding=(6, 5),
                    bordercolor=BORDER, lightcolor=BACKGROUND, darkcolor=BACKGROUND, relief="flat")
    style.map("Treeview", background=[("selected", SELECTED)], foreground=[("selected", INK)],
              bordercolor=[("focus", ACCENT)])


def wrapping_label(parent, **options):
    label = ttk.Label(parent, **options)
    label.bind("<Configure>", lambda event: label.configure(wraplength=max(1, event.width - 4)))
    return label


def make_table(parent, height=9):
    panel = ttk.Frame(parent, style="Surface.TFrame")
    panel.columnconfigure(0, weight=1)
    panel.rowconfigure(0, weight=1)
    table = ttk.Treeview(panel, show="headings", height=height, selectmode="browse")
    table.grid(row=0, column=0, sticky="nsew")
    vertical = ttk.Scrollbar(panel, orient="vertical", command=table.yview)
    horizontal = ttk.Scrollbar(panel, orient="horizontal", command=table.xview)
    vertical.grid(row=0, column=1, sticky="ns")
    horizontal.grid(row=1, column=0, sticky="ew")

    def scroll_range(scrollbar, first, last):
        scrollbar.set(first, last)
        if float(first) == 0 and float(last) == 1:
            scrollbar.grid_remove()
        else:
            scrollbar.grid()

    table.configure(yscrollcommand=lambda first, last: scroll_range(vertical, first, last),
                    xscrollcommand=lambda first, last: scroll_range(horizontal, first, last))
    table.tag_configure("alternate", background=BACKGROUND)
    return panel, table


def fill_table(table, headers, rows, widths, *, numeric=(), stretch=()):
    table.delete(*table.get_children())
    columns = tuple(str(index) for index in range(len(headers)))
    table.configure(columns=columns)
    face = font.Font(root=table, font=ttk.Style(table).lookup("Treeview", "font"))
    for index, (column, label, width) in enumerate(zip(columns, headers, widths)):
        table.heading(column, text=label, anchor="w")
        minimum = max(width, face.measure(label) + 24)
        if index in stretch:
            minimum = max(minimum, max((face.measure(str(row[index])) + 24 for row in rows), default=0))
        table.column(column, minwidth=minimum, width=minimum, stretch=index in stretch,
                     anchor="e" if index in numeric else "w")
    for index, row in enumerate(rows):
        table.insert("", "end", values=row, tags=("alternate",) if index % 2 else ())


def display_date(value):
    return date.fromisoformat(value).strftime("%d/%m/%Y")


def filter_scope(filters):
    member, product, start, end = filters
    parts = []
    if product:
        parts.append(f"Product: {product}")
    if member:
        parts.append(f"Member: {member}")
    if start:
        parts.append(f"From {display_date(start)}")
    if end:
        parts.append(f"Through {display_date(end)}")
    return "  ·  ".join(parts) if parts else "All data"


def validation_error(entry, label, message):
    entry.state(["invalid"])
    label.configure(text=message)
    label.grid()
    entry.focus_set()


class FilterForm(ttk.Frame):
    def __init__(self, parent, database, action, *, text, product_first=False, clear=None):
        super().__init__(parent, style="Surface.TFrame")
        self.database = database
        self.product_required = product_first
        self.fields = {}
        order = ("product", "member", "start", "end") if product_first else ("member", "product", "start", "end")
        captions = {"member": "Member number", "product": "Product", "start": "From", "end": "To"}

        for name in order:
            field = ttk.Frame(self, padding=(0, 0, 8, 0), style="Surface.TFrame")
            field.columnconfigure(0, weight=1)
            caption = captions[name]
            if name == "product" and product_first:
                caption = "Product (required)"
            ttk.Label(field, text=caption, style="Surface.TLabel").grid(sticky="w", pady=(0, 4))
            value = tk.StringVar(self)
            if name == "product":
                entry = ttk.Combobox(field, width=19, textvariable=value, postcommand=self.update_products)
                self.product = entry
            else:
                entry = ttk.Entry(field, width=12, textvariable=value)
            entry.grid(row=1, column=0, sticky="ew")
            error = wrapping_label(field, style="Error.TLabel")
            error.grid(row=2, column=0, sticky="ew", pady=(4, 0))
            error.grid_remove()
            value.trace_add("write", lambda *_args, widget=entry, label=error: self.clear_error(widget, label))
            entry.bind("<Return>", lambda _event: self.submit_with_keyboard())
            self.fields[name] = (field, entry, value, error)

        self.actions = ttk.Frame(self, style="Surface.TFrame")
        self.submit = ttk.Button(self.actions, text=text, command=action, style="Primary.TButton")
        self.submit.pack(side="left")
        if clear:
            ttk.Button(self.actions, text="Clear filters", command=clear).pack(side="left", padx=(8, 0))
        self.layout(False)

    def layout(self, compact):
        for column in range(5):
            self.columnconfigure(column, weight=0)
        for index, (name, (field, *_)) in enumerate(self.fields.items()):
            row, column = divmod(index, 2) if compact else (0, index)
            self.columnconfigure(column, weight=2 if name == "product" and not compact else 1)
            field.grid(row=row, column=column, columnspan=2 if compact and index == 1 else 1,
                       sticky="new", pady=(0, 8) if compact and row == 0 else 0)
        caption_height = self.fields["member"][0].winfo_children()[0].winfo_reqheight()
        self.actions.grid(row=int(compact), column=2 if compact else 4, sticky="nw",
                          pady=(caption_height + 4, 0))

    def submit_with_keyboard(self):
        self.submit.invoke()
        return "break"

    def update_products(self):
        keyword = self.product.get().strip()
        matches = self.database.matching_item_names(clean_item(keyword) if keyword else "", limit=200)
        self.product.configure(values=matches)
        return matches

    @staticmethod
    def clear_error(entry, label):
        entry.state(["!invalid"])
        label.grid_remove()

    def reset(self):
        for _field, _entry, value, _error in self.fields.values():
            value.set("")

    def filters(self):
        for _field, entry, _value, error in self.fields.values():
            self.clear_error(entry, error)
        values = {name: value.get().strip() for name, (_, _, value, _) in self.fields.items()}
        for name in ("member", "start", "end"):
            if not values[name]:
                continue
            try:
                cleaner = clean_member if name == "member" else clean_date
                values[name] = cleaner(values[name])
            except ValueError as error:
                message = str(error) if name == "member" else "Enter a valid date in DD/MM/YYYY format."
                return self.fail(name, message)
        if values["start"] and values["end"] and values["start"] > values["end"]:
            return self.fail("end", "Use the start date or a later date.")
        if self.product_required and not values["product"]:
            return self.fail("product", "Enter a product name or keyword.")
        if values["product"]:
            item = clean_item(values["product"])
            matches = self.update_products()
            if not matches:
                return self.fail("product", "No matching products. Try a different keyword.")
            if item not in matches:
                if len(matches) != 1:
                    return self.fail("product", "Choose a suggestion or type more of the name.")
                item = matches[0]
            self.product.set(item)
            values["product"] = item
        for name in ("start", "end"):
            if values[name]:
                self.fields[name][2].set(display_date(values[name]))
        return tuple(values[name] for name in ("member", "product", "start", "end"))

    def fail(self, name, message):
        _field, entry, _value, error = self.fields[name]
        validation_error(entry, error, message)
        return None
