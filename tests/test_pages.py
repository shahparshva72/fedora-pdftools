import unittest

from pdftools.pages import PageRangeError, parse_groups, parse_pages


class ParsePages(unittest.TestCase):
    def test_ranges_singles_and_open_ends(self):
        self.assertEqual(parse_pages("1-3, 5, 8-", 10), [0, 1, 2, 4, 7, 8, 9])
        self.assertEqual(parse_pages("-2", 10), [0, 1])

    def test_keeps_order_and_counts_backwards(self):
        self.assertEqual(parse_pages("3,1,2", 5), [2, 0, 1])
        self.assertEqual(parse_pages("4-2", 5), [3, 2, 1])

    def test_empty(self):
        self.assertEqual(parse_pages("  ", 3), [0, 1, 2])
        with self.assertRaises(PageRangeError):
            parse_pages("", 3, empty_means_all=False)

    def test_groups(self):
        self.assertEqual(parse_groups("1-2, 3-", 4), [[0, 1], [2, 3]])

    def test_rejects_bad_input(self):
        for spec in ("0", "11", "2-11", "a", "1-2-3", "-"):
            with self.assertRaises(PageRangeError, msg=spec):
                parse_pages(spec, 10)
