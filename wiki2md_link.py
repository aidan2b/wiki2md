#!/usr/bin/env python3
"""wiki2md_link.py - Tag a saved note with [[links]] to existing vault notes.

Scans a Markdown note (e.g. a wiki2md article saved into an Obsidian vault)
and wraps the first occurrence of any existing root-note title in [[links]].
Deterministic replacement for a manual auto-labeling pass:

- matching is title-driven: the vault's root-note titles are tokenized and
  looked up as word-aligned spans in the note, longest match wins. This
  supports multi-word titles with lowercase connectors, Unicode letters, and
  internal punctuation ("Council on Foreign Relations", "José Martí",
  "Barnes & Noble", "Star Wars: The Empire Strikes Back");
- titles must start with a capital letter or digit, which avoids linking
  ordinary lowercase words; lowercase connectors and punctuation inside the
  title are fine;
- trailing sentence punctuation and possessives stay outside the link
  ("Time's" -> [[Time]]'s);
- links each title at most once per note, and never re-links a title that is
  already linked somewhere in the note;
- skips headings and tag lines (lines starting with #), footnote definitions
  (lines starting with [^), existing [[...]] links, URLs, and the note's own
  title.

Location-aware rules (configured in linker_rules.json next to this script):

- notes tagged with a geo tag (#location, #country, #state, #land, #water) are
  never linked inside a multi-word proper noun: "Palestine Hotel", "Children's
  Hope India" and "Washington Post" do NOT link Palestine/India/Washington.
  The full title appearing verbatim still links normally.
- a bare city mention links to an existing "City, Region" or "City, Country"
  #location note via a display alias: [[City, Region|City]]. Ambiguous bare
  prefixes (e.g. Springfield -> 5 notes) are skipped; the explicit full form
  "Springfield, Oregon" still links exactly.
- titles in the denylist are never auto-linked (e.g. "King" -> King.com, the
  Swedish game studio, not a person's surname).

Stdlib-only; any Python 3.9+ interpreter runs it.

Usage:
    python3 wiki2md_link.py <note.md> <vault-root> [--dry-run] [--quiet]
"""

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Optional

# A token is a Unicode letter/digit run with optional internal punctuation
# (., &, hyphen/dashes), or a single non-whitespace symbol. Apostrophes are
# deliberately separate tokens so a possessive suffix can remain outside a
# link ("Time's" -> [[Time]]'s).
_TOKEN = re.compile(r"[^\W_]+(?:[.,&\-–—][^\W_]+)*|[^\w\s]|_", re.UNICODE)

# Punctuation that the original capitalized-word candidate regex treated as
# part of a word. Used to skip the rest of a proper-name phrase after a match.
_WORD_PUNCT = set(".,'’&-–—")

# Spans the linker must never touch: existing wiki links and URLs.
_PROTECTED = re.compile(r"\[\[[^\]]*\]\]|https?://\S+")

# Existing link targets, so an already-linked title is never linked again.
_EXISTING_LINK = re.compile(r"\[\[([^\]|]+)(?:\|[^]]*)?\]\]")

_DEFAULT_RULES = {
    # Any of these tags in a note's first line marks it as a geographic title.
    "geo_tags": ["#location", "#country", "#state", "#land", "#water"],
    # Only these notes supply "City, Region" display aliases.
    "combo_tags": ["#location"],
    # Separator between city name and qualifier in combo note titles.
    "combo_separator": ", ",
    # Never auto-link these titles (hand-curated homonym hazards).
    "denylist": ["King"],
}


def load_rules() -> dict:
    """Load rule overrides from linker_rules.json next to the script."""
    rules = dict(_DEFAULT_RULES)
    path = Path(__file__).parent / "linker_rules.json"
    if path.exists():
        with path.open(encoding="utf-8") as f:
            rules.update(json.load(f))
    return rules


def tokenize(text: str) -> list[tuple[str, int, int]]:
    """Return (token, start, end) spans for title/note matching."""
    return [(m.group(0), m.start(), m.end()) for m in _TOKEN.finditer(text)]


def token_key(text: str) -> tuple[str, ...]:
    """Return the match key for a title or alias."""
    return tuple(m.group(0) for m in _TOKEN.finditer(text))


def is_capitalized_word(token: str) -> bool:
    """Whether a token starts like a proper-name word for geo guards."""
    if not token:
        return False
    first = token[0]
    return first.isupper() or first.isdigit()


def start_allowed(tokens: list[tuple[str, int, int]], i: int, n: int) -> bool:
    """Whether a title may start at this token.

    Preserve the original conservative rule: a title must start with a capital
    letter or digit. Lowercase connectors and punctuation are supported inside
    the title, but a lowercase-leading note title is not auto-linked.
    """
    return is_capitalized_word(tokens[i][0])


def skip_phrase_tail(tokens: list[tuple[str, int, int]], i: int, pos: int) -> int:
    """Return the token index past the rest of a capitalized phrase.

    This preserves the original linker's one-match-per-capitalized-run
    behavior: after linking "United States" in "United States Congress", the
    scanner does not then link "Congress" from the same phrase. Lowercase
    words and standalone punctuation end the phrase. ``pos`` is only used to
    detect attached punctuation; the caller's output offset is not changed.
    """
    tail_end = pos
    while i < len(tokens):
        token, start, end = tokens[i]
        if is_capitalized_word(token):
            tail_end = end
            i += 1
            continue
        if token in _WORD_PUNCT and start == tail_end:
            tail_end = end
            i += 1
            continue
        break
    return i


def ends_in_capitalized_word(tokens: list[tuple[str, int, int]], end_i: int) -> bool:
    """Whether the token before end_i belongs to a capitalized word unit."""
    if end_i <= 0:
        return False
    first = end_i - 1
    while first > 0 and tokens[first - 1][2] == tokens[first][1]:
        first -= 1
    return is_capitalized_word(tokens[first][0])


def geo_allowed(tokens: list[tuple[str, int, int]], i: int, n: int,
                segment: str) -> bool:
    """Apply the proper-noun guard for geographic titles."""
    if i > 0 and is_capitalized_word(tokens[i - 1][0]):
        return False
    end = i + n
    if end < len(tokens) and is_capitalized_word(tokens[end][0]):
        between = segment[tokens[end - 1][2]:tokens[end][1]]
        if "," not in between:
            return False
    return True


def select_exact(candidates: list[str], display: str) -> Optional[str]:
    """Choose among titles that share a token key."""
    if display in candidates:
        return display
    if len(candidates) == 1:
        return candidates[0]
    return None


def select_alias(entries: list[tuple[str, str]], display: str) -> Optional[str]:
    """Choose an alias target, preferring an exact alias-string match."""
    exact = [title for alias, title in entries if alias == display]
    targets = sorted(set(exact or [title for _, title in entries]))
    if len(targets) == 1:
        return targets[0]
    return None


class Index:
    """Vault root-note titles, their tag classes, and city->combo aliases."""

    def __init__(self, vault: Path, own_stem: str, rules: dict):
        self.titles: set[str] = set()
        first_lines: dict[str, str] = {}
        for path in vault.glob("*.md"):
            self.titles.add(path.stem)
            try:
                with path.open(encoding="utf-8") as f:
                    first_lines[path.stem] = f.readline()
            except OSError:
                first_lines[path.stem] = ""
        self.titles.discard(own_stem)

        self.geo = {
            t for t in self.titles
            if any(tag in first_lines.get(t, "") for tag in rules["geo_tags"])
        }
        self.deny = set(rules["denylist"])

        # Bare-city -> unique "City, Region" #location note. Ambiguous prefixes
        # (Springfield, Birmingham, ...) are deliberately left unresolved.
        self.aliases: dict[str, str] = {}
        ambiguous: set[str] = set()
        sep = rules["combo_separator"]
        combo_tags = rules["combo_tags"]
        for title in self.titles:
            if not any(tag in first_lines.get(title, "") for tag in combo_tags):
                continue
            if sep not in title:
                continue
            bare = title.split(sep, 1)[0]
            if bare in ambiguous:
                continue
            if bare in self.aliases:
                del self.aliases[bare]
                ambiguous.add(bare)
            else:
                self.aliases[bare] = title

        # Title-driven token index. Token keys let the matcher handle spaces,
        # punctuation, Unicode, and lowercase connectors without relying on
        # capitalized-phrase candidate extraction.
        self.title_tokens: dict[str, tuple[str, ...]] = {}
        self.token_titles: dict[tuple[str, ...], list[str]] = {}
        for title in sorted(self.titles):
            key = token_key(title)
            if not key:
                continue
            self.title_tokens[title] = key
            self.token_titles.setdefault(key, []).append(title)

        self.token_aliases: dict[tuple[str, ...], list[tuple[str, str]]] = {}
        for alias, title in self.aliases.items():
            key = token_key(alias)
            if key:
                self.token_aliases.setdefault(key, []).append((alias, title))

        self.token_prefixes: set[tuple[str, ...]] = set()
        for key in list(self.token_titles) + list(self.token_aliases):
            for size in range(1, len(key) + 1):
                self.token_prefixes.add(key[:size])
        self.max_tokens = max(
            (len(key) for key in list(self.token_titles) + list(self.token_aliases)),
            default=0,
        )


def covered_by_linked(tokens: list[tuple[str, int, int]], i: int, n: int,
                      index: Index, linked: set[str]) -> bool:
    """Whether a longer already-linked title covers this token span."""
    if not linked:
        return False
    display_len = tokens[i + n - 1][2] - tokens[i][1]
    for longer in linked:
        if len(longer) <= display_len:
            continue
        key = index.title_tokens.get(longer)
        if not key or len(key) < n:
            continue
        width = len(key)
        first = max(0, i - width + 1)
        last = min(i, len(tokens) - width)
        for start in range(first, last + 1):
            if start + width < i + n:
                continue
            if tuple(token[0] for token in tokens[start:start + width]) == key:
                return True
    return False


def match_at(tokens: list[tuple[str, int, int]], i: int, segment: str,
             index: Index, linked: set[str]):
    """Return the longest match starting at token i, or None.

    Result: (title, offset_in_segment, display, end_offset, exact).
    """
    if index.max_tokens <= 0:
        return None
    best = None  # (token_count, exact, title, display, end_offset)
    key_parts: list[str] = []
    max_n = min(index.max_tokens, len(tokens) - i)
    for n in range(1, max_n + 1):
        key_parts.append(tokens[i + n - 1][0])
        key = tuple(key_parts)
        if key not in index.token_prefixes:
            break
        display = segment[tokens[i][1]:tokens[i + n - 1][2]]
        if len(display) < 2:
            continue
        if not start_allowed(tokens, i, n):
            continue

        exact_candidates = index.token_titles.get(key)
        if exact_candidates is not None:
            title = select_exact(exact_candidates, display)
            if title is None:
                continue
            if title in linked or title in index.deny:
                continue
            if title in index.geo and not geo_allowed(tokens, i, n, segment):
                continue
            if covered_by_linked(tokens, i, n, index, linked):
                continue
            best = (n, True, title, display, tokens[i + n - 1][2])
            continue

        alias_entries = index.token_aliases.get(key)
        if alias_entries:
            title = select_alias(alias_entries, display)
            if title is None:
                continue
            if title in linked or title in index.deny:
                continue
            if title in index.geo and not geo_allowed(tokens, i, n, segment):
                continue
            if covered_by_linked(tokens, i, n, index, linked):
                continue
            best = (n, False, title, display, tokens[i + n - 1][2])

    if best is None:
        return None
    n, exact, title, display, end_offset = best
    return title, tokens[i][1], display, end_offset, exact


def match_title(raw: str, index: Index, linked: set[str]):
    """Return (title, offset_in_raw, display) for the best match in raw.

    Longest character span wins; exact title matches outrank alias matches of
    the same length.
    """
    tokens = tokenize(raw)
    best = None  # ((display_length, exact), title, offset, display)
    for i in range(len(tokens)):
        result = match_at(tokens, i, raw, index, linked)
        if result is None:
            continue
        title, offset, display, _end, exact = result
        key = (len(display), exact)
        if best is None or key > best[0]:
            best = (key, title, offset, display)
    if best is None:
        return None
    _, title, offset, display = best
    return title, offset, display


def link_segment(segment: str, index: Index, linked: set[str],
                 added: list[str], aliases_used: list[str]) -> str:
    tokens = tokenize(segment)
    out: list[str] = []
    pos = 0
    i = 0
    while i < len(tokens):
        if not is_capitalized_word(tokens[i][0]):
            i += 1
            continue

        # Evaluate the whole capitalized phrase before choosing a match. This
        # preserves the original longest-match-per-phrase behavior: in
        # "Time, The New Yorker" the longer New Yorker title wins over Time.
        run_end = skip_phrase_tail(tokens, i, tokens[i][1])
        best = None  # ((display_length, exact), title, offset, display, end, start)
        for start in range(i, run_end):
            if not is_capitalized_word(tokens[start][0]):
                continue
            result = match_at(tokens, start, segment, index, linked)
            if result is None:
                continue
            title, offset, display, end_offset, exact = result
            key = (len(display), exact)
            if best is None or key > best[0]:
                best = (key, title, offset, display, end_offset, start)

        if best is None:
            i = run_end
            continue

        _key, title, offset, display, end_offset, start = best
        linked.add(title)
        added.append(title)
        if title != display:
            aliases_used.append(f"{display}→{title}")
        out.append(segment[pos:offset])
        out.append(f"[[{title}|{display}]]" if title != display else f"[[{title}]]")
        pos = end_offset

        i = start
        while i < len(tokens) and tokens[i][1] < pos:
            i += 1
        if ends_in_capitalized_word(tokens, i):
            i = skip_phrase_tail(tokens, i, pos)
    out.append(segment[pos:])
    return "".join(out)


def link_line(line: str, index: Index, linked: set[str]) -> tuple[str, list[str], list[str]]:
    """Link first-mention titles in one unprotected line."""
    added: list[str] = []
    aliases_used: list[str] = []
    out: list[str] = []
    pos = 0
    for m in _PROTECTED.finditer(line):
        out.append(link_segment(line[pos:m.start()], index, linked, added, aliases_used))
        out.append(m.group(0))  # existing link / URL: never touched
        pos = m.end()
    out.append(link_segment(line[pos:], index, linked, added, aliases_used))
    return "".join(out), added, aliases_used


def link_note(note: Path, vault: Path, dry_run: bool, quiet: bool, rules: dict) -> int:
    if not note.is_file():
        print(f"Error: note not found: {note}", file=sys.stderr)
        return 1
    if not vault.is_dir():
        print(f"Error: vault root not found: {vault}", file=sys.stderr)
        return 1

    index = Index(vault, note.stem, rules)
    text = note.read_text(encoding="utf-8")

    # Titles already linked anywhere in the note stay linked-once.
    linked = {t for t in _EXISTING_LINK.findall(text) if t in index.titles}

    out_lines: list[str] = []
    added: list[str] = []
    aliases_used: list[str] = []
    for line in text.split("\n"):
        if line.startswith("#") or line.startswith("[^"):
            out_lines.append(line)  # headings, tag lines, footnote defs
            continue
        linked_line, line_added, line_aliases = link_line(line, index, linked)
        out_lines.append(linked_line)
        added.extend(line_added)
        aliases_used.extend(line_aliases)

    if not quiet:
        if added:
            report = f"Linked {len(added)} title(s): {', '.join(added)}"
            if aliases_used:
                report += f" | aliases: {', '.join(aliases_used)}"
            print(report)
        else:
            print("No new links to add.")

    if not dry_run and added:
        note.write_text("\n".join(out_lines), encoding="utf-8")
        if not quiet:
            print(f"Updated: {note}")
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Tag a saved note with [[links]] to existing vault root notes."
    )
    parser.add_argument("note", help="Path to the Markdown note to link.")
    parser.add_argument("vault", help="Path to the Obsidian vault root (root notes).")
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Report what would be linked without writing the file.",
    )
    parser.add_argument("--quiet", action="store_true", help="Suppress output.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    # Obsidian Shell Commands can inject backslash escapes into prompt-filled
    # variables (e.g. "Nicholas J\. Spykman"); mirror wiki2md.py's handling so
    # palette-invoked paths resolve against real filenames.
    note = Path(args.note.replace("\\", ""))
    vault = Path(args.vault.replace("\\", ""))
    sys.exit(link_note(note, vault, args.dry_run, args.quiet, load_rules()))


if __name__ == "__main__":
    main()