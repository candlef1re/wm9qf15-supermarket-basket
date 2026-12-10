"""Check data cleaning, menu inputs, basket analytics, and database changes."""

import sqlite3
import unittest
from pathlib import Path
from unittest.mock import mock_open, patch

from analysis import OVERVIEW_SQL, CoPurchaseGraph, build_graph
from data import clean_date, clean_item, clean_member, read_purchases
from database import BasketDatabase
from main import ask_filters, ask_purchase, load_config, recommend_items, show_purchases


class BasketTests(unittest.TestCase):
    def setUp(self):
        self.database = BasketDatabase(":memory:")
        self.addCleanup(self.database.close)

        self.purchases = [
            ("001", "2024-02-01", "milk"),
            ("001", "2024-02-01", "milk"),
            ("001", "2024-02-01", "bread"),
            ("002", "2024-02-01", "milk"),
            ("002", "2024-02-01", "bread"),
        ]
        self.database.replace_purchases(self.purchases)
        self.all_baskets = ("", "", "", "")

    def test_shared_count_uses_baskets(self):
        graph = build_graph(self.database, self.all_baskets)
        self.assertEqual(graph.recommendations("milk", 5), [("bread", 2)])

    def test_item_filter_keeps_other_items_in_analytics(self):
        filters = ("001", "milk", "2024-02-01", "2024-02-01")
        rows = self.database.purchase_rows(filters).fetchall()
        overview = self.database.basket_query(OVERVIEW_SQL, filters).fetchone()

        self.assertEqual(len(rows), 2)
        self.assertEqual(overview, (3, 1, 2, 1, 3.0))

    def test_recommendation_comparison_uses_the_same_filtered_baskets(self):
        self.database.add_purchase(("003", "2024-02-02", "bread"))
        self.database.add_purchase(("004", "2024-02-02", "rice"))
        inputs = ["milk", "", "", "2024-02-01", "2"]
        with patch("builtins.input", side_effect=inputs), patch("builtins.print") as output:
            recommend_items(self.database)

        output.assert_any_call("\nRelated items for milk across 2 selected baskets")
        output.assert_any_call("bread | 2")
        output.assert_any_call("bread | 2 | 1.000")

    def test_lift_threshold_does_not_remove_shared_count_results(self):
        inputs = ["milk", "", "", "", ""]
        with patch("builtins.input", side_effect=inputs), patch("builtins.print") as output:
            recommend_items(self.database)

        output.assert_any_call("bread | 2")
        output.assert_any_call("\nTop 5 by Lift (at least 5 shared baskets)")
        output.assert_any_call("No related items meet the Lift minimum.")

    def test_moving_and_deleting_purchase_removes_empty_baskets(self):
        purchase_id = self.database.add_purchase(("003", "2024-02-02", "cake"))
        self.database.update_purchase(purchase_id, ("001", "2024-02-01", "cake"))
        self.assertEqual(self.database.purchase_details(purchase_id), ("001", "2024-02-01", "cake"))

        self.database.delete_purchase(purchase_id)
        overview = self.database.basket_query(OVERVIEW_SQL, self.all_baskets).fetchone()
        basket_count = self.database.connection.execute("SELECT COUNT(*) FROM baskets").fetchone()

        self.assertEqual(overview, (5, 2, 2, 2, 2.5))
        self.assertEqual(basket_count, (2,))

    def test_failed_refresh_keeps_existing_records(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.database.replace_purchases([("001", "2024-02-01", None)])

        rows = self.database.purchase_rows(self.all_baskets).fetchall()
        self.assertEqual(len(rows), len(self.purchases))

    def test_automatic_import_leaves_a_previously_used_database_empty(self):
        for purchase_id, *_ in self.database.purchase_rows(self.all_baskets).fetchall():
            self.database.delete_purchase(purchase_id)

        self.assertFalse(self.database.replace_purchases(self.purchases, only_if_unused=True))
        self.assertFalse(self.database.has_purchases())

    def test_purchase_search_retries_an_unknown_keyword_and_selects_a_suggestion(self):
        self.database.add_purchase(("001", "2024-02-01", "whole wheat"))
        self.database.add_purchase(("002", "2024-02-01", "whole milk"))
        inputs = ["002", "tea", "whole", "9", "1", "01/02/2024", "01/02/2024"]
        with patch("builtins.input", side_effect=inputs), patch("builtins.print") as output:
            show_purchases(self.database)

        output.assert_any_call('No products contain "tea". Try a shorter keyword.')
        output.assert_any_call("  1. whole milk")
        output.assert_any_call("  2. whole wheat")
        output.assert_any_call("Enter one of the numbers shown above.")
        output.assert_any_call("7 | 2 | 002 | 2024-02-01 | whole milk")

    def test_purchase_search_pages_without_skipping_or_repeating_rows(self):
        self.database.replace_purchases([("001", "2024-02-01", "milk")] * 51)
        rows = self.database.purchase_rows(self.all_baskets).fetchall()
        inputs = ["", "", "", "", "", ""]
        with patch("builtins.input", side_effect=inputs), patch("builtins.print") as output:
            show_purchases(self.database)

        output.assert_any_call("\nMatching purchases 26-50")
        output.assert_any_call("\nMatching purchases 51-51")
        printed_rows = [call.args[0] for call in output.call_args_list if " | 001 | " in call.args[0]]
        self.assertEqual(printed_rows, [" | ".join(map(str, row)) for row in rows])


class DataCleaningTests(unittest.TestCase):
    def test_clean_date_normalises_supported_formats(self):
        for date in ("2024-02-29", "29-02-2024", "29/02/2024"):
            with self.subTest(date=date):
                self.assertEqual(clean_date(date), "2024-02-29")

    def test_clean_date_rejects_an_invalid_leap_day(self):
        with self.assertRaises(ValueError):
            clean_date("29/02/2023")

    def test_clean_member_preserves_leading_zeros(self):
        self.assertEqual(clean_member(" 001 "), "001")

    def test_clean_member_rejects_letters(self):
        with self.assertRaises(ValueError):
            clean_member("00A1")

    def test_clean_item_normalises_case_and_spacing(self):
        self.assertEqual(clean_item("  Whole   Milk "), "whole milk")

    def test_clean_item_rejects_a_blank_name(self):
        with self.assertRaises(ValueError):
            clean_item("   ")


class CsvImportTests(unittest.TestCase):
    def test_read_purchases_rejects_duplicate_required_columns(self):
        sample = (
            "Member_number,Date,itemDescription,itemDescription\n"
            "001,2024-02-01,milk,bread\n"
        )

        with patch("builtins.open", mock_open(read_data=sample)):
            with self.assertRaisesRegex(ValueError, "Duplicate CSV column: itemDescription"):
                read_purchases("sample.csv")

    def test_read_purchases_keeps_valid_repeated_rows(self):
        sample = (
            "Member_number,Date,itemDescription\n"
            "001,2024-02-01,Milk\n"
            "001,01/02/2024,milk\n"
        )

        with patch("builtins.open", mock_open(read_data=sample)):
            purchases, rejected, repeated, standardised = read_purchases("sample.csv")

        expected_purchase = ("001", "2024-02-01", "milk")
        self.assertEqual(purchases, [expected_purchase, expected_purchase])
        self.assertEqual(rejected, [])
        self.assertEqual(repeated, 1)
        self.assertEqual(standardised, 1)


class CoPurchaseGraphTests(unittest.TestCase):
    def test_recommendations_sort_by_weight_then_name_and_apply_limit(self):
        graph = CoPurchaseGraph()
        graph.add_basket(["milk", "bread"])
        graph.add_basket(["milk", "banana"])
        graph.add_basket(["milk", "yogurt"])
        graph.add_basket(["milk", "yogurt"])

        self.assertEqual(graph.recommendations("milk", limit=2), [("yogurt", 2), ("banana", 1)])

    def test_lift_uses_distinct_basket_counts_and_applies_an_inclusive_minimum(self):
        graph = CoPurchaseGraph()
        for items in (
            ["milk", "bread", "yogurt", "yogurt"],
            ["milk", "bread", "yogurt"],
            ["milk", "bread", "rare item"],
            ["bread"],
            ["bread"],
            ["bread"],
            ["rice"],
            ["rice"],
        ):
            graph.add_basket(items)

        self.assertEqual(graph.recommendations("milk", 5), [("bread", 3), ("yogurt", 2), ("rare item", 1)])
        self.assertEqual(
            graph.lift_recommendations("milk", limit=5, minimum_shared=2),
            [("yogurt", 2, 8 / 3), ("bread", 3, 4 / 3)],
        )
        self.assertEqual(graph.lift_recommendations("milk", limit=1, minimum_shared=1), [("yogurt", 2, 8 / 3)])

    def test_recommendations_are_empty_without_neighbours(self):
        graph = CoPurchaseGraph()
        graph.add_basket(["milk", "bread"])
        graph.add_basket(["rice"])

        self.assertEqual(graph.recommendations("tea", limit=5), [])
        self.assertEqual(graph.recommendations("rice", limit=5), [])
        self.assertEqual(graph.lift_recommendations("tea", limit=5, minimum_shared=1), [])
        self.assertEqual(graph.lift_recommendations("rice", limit=5, minimum_shared=1), [])

    def test_common_pairs_lists_each_pair_once(self):
        graph = CoPurchaseGraph()
        graph.add_basket(["milk", "bread"])
        graph.add_basket(["bread", "milk"])

        self.assertEqual(graph.common_pairs(limit=5), [("bread", "milk", 2)])


class ConfigurationTests(unittest.TestCase):
    def test_load_config_reads_output_and_fills_missing_database_path(self):
        with patch.object(Path, "read_text", return_value='{"output": "reports/custom"}'):
            paths = load_config(Path("config.json"))

        self.assertEqual(paths["database"], Path("data/baskets.sqlite3"))
        self.assertEqual(paths["output"], Path("reports/custom"))

    def test_load_config_uses_defaults_when_file_is_missing(self):
        with patch.object(Path, "read_text", side_effect=FileNotFoundError):
            paths = load_config(Path("config.json"))

        self.assertEqual(paths["database"], Path("data/baskets.sqlite3"))
        self.assertEqual(paths["output"], Path("output"))

    def test_load_config_rejects_a_blank_output_path(self):
        with patch.object(Path, "read_text", return_value='{"output": "   "}'):
            with self.assertRaisesRegex(ValueError, "output"):
                load_config(Path("config.json"))


class MenuInputTests(unittest.TestCase):
    def test_ask_filters_treats_blank_inputs_as_skipped(self):
        with patch("builtins.input", side_effect=["", " ", "", ""]), patch("builtins.print"):
            filters = ask_filters(None)

        self.assertEqual(filters, ("", "", "", ""))

    def test_ask_filters_can_skip_the_item_prompt(self):
        inputs = [" 001 ", "01/02/2024", "29-02-2024"]
        with patch("builtins.input", side_effect=inputs), patch("builtins.print"):
            filters = ask_filters(None, include_item=False)

        self.assertEqual(filters, ("001", "", "2024-02-01", "2024-02-29"))

    def test_ask_filters_retries_invalid_member_and_reversed_date_range(self):
        inputs = ["abc", "001", "", "02/02/2024", "2024-02-01", "03/02/2024"]
        with patch("builtins.input", side_effect=inputs), patch("builtins.print") as output:
            filters = ask_filters(None)

        output.assert_any_call("Member number must contain digits only.")
        output.assert_any_call("The end date must be on or after 2024-02-02. Try the end date again.")
        self.assertEqual(filters, ("001", "", "2024-02-02", "2024-02-03"))

    def test_ask_purchase_keeps_unchanged_fields_when_editing(self):
        existing = ("001", "2024-02-01", "milk")
        with patch("builtins.input", side_effect=["", " ", "  Whole   Wheat "]):
            purchase = ask_purchase(existing)

        self.assertEqual(purchase, ("001", "2024-02-01", "whole wheat"))


if __name__ == "__main__":
    unittest.main()
