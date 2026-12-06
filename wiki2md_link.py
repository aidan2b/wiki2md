#!/usr/bin/env python3
"""wiki2md_link.py - Tag a saved note with [[links]] to existing vault notes.

Scans a Markdown note (e.g. a wiki2md article saved into an Obsidian vault)
and wraps the first occurrence of any existing root-note title in [[links]].
Deterministic replacement for a manual auto-labeling pass:

- candidate mentions are maximal runs of capitalized words; a title matches
  any word-aligned sub-span of a candidate, longest match wins, so
  "October 2026, Forbes" links Forbes and "Forbes. According" links Forbes;
- trailing sentence punctuation and possessives are stripped before matching
  ("Time's" -> Time);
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

# A "word" inside a candidate mention: starts with a capital letter or digit,
# then letters/digits/apostrophes/ampersands/internal punctuation.
_WORD = re.compile(r"[A-Z0-9][A-Za-z0-9'’&.,\-–—]*")
_CANDIDATE = re.compile(r"(?<![\w])" + _WORD.pattern + r"(?:[ \t]+" + _WORD.pattern + r")*")

# Spans the linker must never touch: existing wiki links and URLs.
_PROTECTED = re.compile(r"\[\[[^\]]*\]\]|https?://\S+")

# Existing link targets, so an already-linked title is never linked again.
_EXISTING_LINK = re.compile(r"\[\[([^\]|]+)(?:\|[^]]*)?\]\]")

_TRAILING = ".,;:!?'’"
_TRAILING_POSS = ("'s", "’s")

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


def match_title(raw: str, index: Index, linked: set[str]):
    """Return (title, offset_in_raw, display) for the best match in raw.

    Longest word-aligned sub-span wins; exact title matches outrank alias
    matches of the same length.
    """
    words = [(m.start(), m.end()) for m in _WORD.finditer(raw)]
    best = None  # (key, offset, title, display)
    for i in range(len(words)):
        for j in range(i, len(words)):
            sub = raw[words[i][0]:words[j][1]]
            stripped = sub.rstrip(_TRAILING)
            for candidate in (stripped, *(stripped[: -len(s)]
                                          for s in _TRAILING_POSS
                                          if stripped.endswith(s))):
                if len(candidate) < 2:
                    continue
                exact = candidate in index.titles
                alias = index.aliases.get(candidate) if not exact else None
                if not exact and not alias:
                    continue
                title = candidate if exact else alias
                if title in linked or title in index.deny:
                    continue
                if title in index.geo:
                    # Geo titles must start the capitalized run and must not
                    # be followed by another capitalized word without a comma:
                    # "Palestine Hotel" / "Washington Post" / "Hope India" are
                    # phrases, not links to the country/state note.
                    if i != 0:
                        continue
                    if j + 1 < len(words):
                        between = raw[words[j][1]:words[j + 1][0]]
                        if "," not in between:
                            continue
                key = (len(candidate), exact)
                if best is None or key > best[0]:
                    best = (key, words[i][0], title, candidate)
    if best is None:
        return None
    _, offset, title, display = best

    # Skip when a longer already-linked title covers this candidate at word
    # boundaries: "Sun Microsystems" is linked, so a repeated mention must
    # not fall back to linking "Sun" inside it. Apostrophes are ignored so
    # variants like "Sun Microsystem's" are still recognised as covered.
    norm_raw = raw.replace("'", "").replace("’", "")
    for longer in linked:
        if len(longer) <= len(display):
            continue
        norm_longer = longer.replace("'", "").replace("’", "")
        idx = norm_raw.find(norm_longer)
        while idx != -1:
            end = idx + len(norm_longer)
            before_ok = idx == 0 or not (norm_raw[idx - 1].isalnum() or norm_raw[idx - 1] in "'’")
            after_ok = end == len(norm_raw) or not (norm_raw[end].isalnum() or norm_raw[end] in "'’")
            if before_ok and after_ok:
                return None
            idx = norm_raw.find(norm_longer, idx + 1)
    return title, offset, display


def link_segment(segment: str, index: Index, linked: set[str],
                 added: list[str], aliases_used: list[str]) -> str:
    out: list[str] = []
    pos = 0
    for m in _CANDIDATE.finditer(segment):
        result = match_title(m.group(0), index, linked)
        if result is None:
            continue
        title, offset, display = result
        linked.add(title)
        added.append(title)
        if title != display:
            aliases_used.append(f"{display}→{title}")
        raw = m.group(0)
        out.append(segment[pos:m.start()])
        out.append(raw[:offset])
        out.append(f"[[{title}|{display}]]" if title != display else f"[[{title}]]")
        out.append(raw[offset + len(display):])  # trailing punctuation, possessive, rest
        pos = m.end()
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
