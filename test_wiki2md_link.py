#!/usr/bin/env python3
"""Regression tests for wiki2md_link.py (stdlib unittest)."""

import tempfile
import unittest
from pathlib import Path

from wiki2md_link import Index, link_line, link_note, tokenize

RULES = {
    "geo_tags": ["#location", "#country", "#state", "#land", "#water"],
    "combo_tags": ["#location"],
    "combo_separator": ", ",
    "denylist": ["King"],
}


class LinkerTest(unittest.TestCase):
    def make_index(self, titles, first_lines=None):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        vault = Path(tmp.name)
        first_lines = first_lines or {}
        for title in titles:
            (vault / f"{title}.md").write_text(
                first_lines.get(title, "#test\n"), encoding="utf-8"
            )
        return vault, Index(vault, "Sample", RULES)

    def link(self, text, titles, first_lines=None):
        _vault, index = self.make_index(titles, first_lines)
        return link_line(text, index, set())

    def test_tokenize_unicode_and_punctuation(self):
        self.assertEqual(
            [token for token, _start, _end in tokenize("José Martí")],
            ["José", "Martí"],
        )
        self.assertEqual(
            [token for token, _start, _end in tokenize("Barnes & Noble")],
            ["Barnes", "&", "Noble"],
        )
        self.assertEqual(
            [token for token, _start, _end in tokenize("U.S. Department")],
            ["U.S", ".", "Department"],
        )

    def test_multiword_lowercase_connectors(self):
        titles = [
            "Council on Foreign Relations",
            "University of California, Los Angeles",
            "1986 United States bombing of Libya",
        ]
        for title in titles:
            with self.subTest(title=title):
                linked, added, _aliases = self.link(
                    f"{title} is discussed here.", titles
                )
                self.assertEqual(linked, f"[[{title}]] is discussed here.")
                self.assertEqual(added, [title])

    def test_multiword_punctuation_and_unicode(self):
        titles = [
            "Barnes & Noble",
            "Star Wars: The Empire Strikes Back",
            "José Martí",
            "AT&T",
            "U.S. Department of Justice",
            "19th of April Movement (M-19)",
        ]
        for title in titles:
            with self.subTest(title=title):
                linked, added, _aliases = self.link(
                    f"{title} is discussed here.", titles
                )
                self.assertEqual(linked, f"[[{title}]] is discussed here.")
                self.assertEqual(added, [title])

    def test_longest_match_wins(self):
        linked, added, _aliases = self.link(
            "New York City", ["New York", "New York City"]
        )
        self.assertEqual(linked, "[[New York City]]")
        self.assertEqual(added, ["New York City"])

    def test_link_once_per_note(self):
        linked, added, _aliases = self.link(
            "New York City and New York City", ["New York City"]
        )
        self.assertEqual(linked, "[[New York City]] and New York City")
        self.assertEqual(added, ["New York City"])

    def test_possessive_and_trailing_punctuation_stay_outside(self):
        for text, expected in [
            ("Time's", "[[Time]]'s"),
            ("Time,", "[[Time]],"),
            ("Time.", "[[Time]]."),
        ]:
            with self.subTest(text=text):
                linked, added, _aliases = self.link(text, ["Time"])
                self.assertEqual(linked, expected)
                self.assertEqual(added, ["Time"])

    def test_single_lowercase_title_is_not_linked(self):
        linked, added, _aliases = self.link("iPhone", ["iPhone"])
        self.assertEqual(linked, "iPhone")
        self.assertEqual(added, [])

    def test_lowercase_start_title_is_not_linked(self):
        linked, added, _aliases = self.link(
            "coup d'état", ["coup d'état"]
        )
        self.assertEqual(linked, "coup d'état")
        self.assertEqual(added, [])

    def test_common_lowercase_phrase_is_not_linked(self):
        linked, added, _aliases = self.link("order of", ["order of"])
        self.assertEqual(linked, "order of")
        self.assertEqual(added, [])

    def test_only_one_match_per_capitalized_phrase(self):
        linked, added, _aliases = self.link(
            "United States Congress", ["United States", "Congress"]
        )
        self.assertEqual(linked, "[[United States]] Congress")
        self.assertEqual(added, ["United States"])

    def test_longest_match_wins_across_phrase(self):
        linked, added, _aliases = self.link(
            "Time, The New Yorker, The New York Review of Books, and Politics",
            ["Time", "The New Yorker", "The New York Review of Books"],
        )
        self.assertEqual(
            linked,
            "Time, The New Yorker, [[The New York Review of Books]], and Politics",
        )
        self.assertEqual(added, ["The New York Review of Books"])

    def test_geo_guard_blocks_partial_proper_nouns(self):
        titles = ["Palestine", "India"]
        first_lines = {"Palestine": "#location\n", "India": "#location\n"}
        for text in ["Palestine Hotel", "Children's Hope India"]:
            with self.subTest(text=text):
                linked, added, _aliases = self.link(text, titles, first_lines)
                self.assertEqual(linked, text)
                self.assertEqual(added, [])

    def test_geo_guard_allows_standalone_and_full_title(self):
        linked, added, _aliases = self.link(
            "India", ["India"], {"India": "#location\n"}
        )
        self.assertEqual(linked, "[[India]]")
        self.assertEqual(added, ["India"])

        linked, added, _aliases = self.link(
            "Palestine Hotel",
            ["Palestine", "Palestine Hotel"],
            {"Palestine": "#location\n", "Palestine Hotel": "#location\n"},
        )
        self.assertEqual(linked, "[[Palestine Hotel]]")
        self.assertEqual(added, ["Palestine Hotel"])

    def test_unique_city_alias(self):
        linked, added, aliases = self.link(
            "Springfield",
            ["Springfield, Oregon"],
            {"Springfield, Oregon": "#location\n"},
        )
        self.assertEqual(linked, "[[Springfield, Oregon|Springfield]]")
        self.assertEqual(added, ["Springfield, Oregon"])
        self.assertEqual(aliases, ["Springfield→Springfield, Oregon"])

    def test_ambiguous_city_alias_is_skipped(self):
        linked, added, _aliases = self.link(
            "Springfield",
            ["Springfield, Oregon", "Springfield, Illinois"],
            {
                "Springfield, Oregon": "#location\n",
                "Springfield, Illinois": "#location\n",
            },
        )
        self.assertEqual(linked, "Springfield")
        self.assertEqual(added, [])

    def test_denylist(self):
        linked, added, _aliases = self.link("King", ["King"])
        self.assertEqual(linked, "King")
        self.assertEqual(added, [])

    def test_existing_links_and_urls_are_protected(self):
        text = "See [[New York City]] and https://example.com/New_York_City."
        linked, added, _aliases = self.link(
            text, ["New York City", "Example"]
        )
        self.assertEqual(linked, text)
        self.assertEqual(added, [])

    def test_longer_existing_link_covers_shorter_title(self):
        vault, _index = self.make_index(["Sun", "Sun Microsystems"])
        note = vault / "Sample.md"
        note.write_text(
            "[[Sun Microsystems]]\nSun Microsystems and Sun", encoding="utf-8"
        )
        result = link_note(note, vault, False, True, RULES)
        self.assertEqual(result, 0)
        self.assertEqual(
            note.read_text(encoding="utf-8"),
            "[[Sun Microsystems]]\nSun Microsystems and [[Sun]]",
        )

    def test_link_note_skips_headings_tags_and_footnotes(self):
        vault, _index = self.make_index(["New York City"])
        note = vault / "Sample.md"
        note.write_text(
            "# New York City\n"
            "#tag New York City\n"
            "[^1]: New York City\n"
            "New York City\n",
            encoding="utf-8",
        )
        result = link_note(note, vault, False, True, RULES)
        self.assertEqual(result, 0)
        self.assertEqual(
            note.read_text(encoding="utf-8"),
            "# New York City\n"
            "#tag New York City\n"
            "[^1]: New York City\n"
            "[[New York City]]\n",
        )


if __name__ == "__main__":
    unittest.main()
