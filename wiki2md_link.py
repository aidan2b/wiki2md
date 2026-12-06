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

Stdlib-only; any Python 3.9+ interpreter runs it.

Usage:
    python3 wiki2md_link.py <note.md> <vault-root> [--dry-run] [--quiet]
"""

import argparse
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
_EXISTING_LINK = re.compile(r"\[\[([^\]|]+)(?:\|[^\]]*)?\]\]")

_TRAILING = ".,;:!?'’"
_TRAILING_POSS = ("'s", "’s")


def load_titles(vault: Path, own_stem: str) -> set[str]:
    """Root-note titles in the vault, excluding the note's own title."""
    titles = {p.stem for p in vault.glob("*.md")}
    titles.discard(own_stem)
    return titles


def match_title(raw: str, titles: set[str], linked: set[str]):
    """Longest existing-note title matching a word-aligned sub-span of the
    candidate mention. Returns (title, offset_within_raw) or None."""
    words = [(m.start(), m.end()) for m in _WORD.finditer(raw)]
    best = None  # (length, offset, title)
    for i in range(len(words)):
        for j in range(i, len(words)):
            sub = raw[words[i][0]:words[j][1]]
            stripped = sub.rstrip(_TRAILING)
            for candidate in (stripped, *(stripped[: -len(s)]
                                          for s in _TRAILING_POSS
                                          if stripped.endswith(s))):
                if (len(candidate) >= 2 and candidate in titles
                        and candidate not in linked
                        and (best is None or len(candidate) > best[0])):
                    best = (len(candidate), words[i][0], candidate)
    if best is None:
        return None
    length, offset, title = best
    # Skip when a longer already-linked title covers this candidate at word
    # boundaries: "Sun Microsystems" is linked, so a repeated mention must
    # not fall back to linking "Sun" inside it. Apostrophes are ignored so
    # variants like "Sun Microsystem's" are still recognised as covered.
    norm_raw = raw.replace("'", "").replace("’", "")
    for longer in linked:
        if len(longer) <= length:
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
    return title, offset


def link_segment(segment: str, titles: set[str], linked: set[str],
                 added: list[str]) -> str:
    out: list[str] = []
    pos = 0
    for m in _CANDIDATE.finditer(segment):
        result = match_title(m.group(0), titles, linked)
        if result is None:
            continue
        title, offset = result
        linked.add(title)
        added.append(title)
        raw = m.group(0)
        out.append(segment[pos:m.start()])
        out.append(raw[:offset])  # text before the match, e.g. "October 2026, "
        out.append(f"[[{title}]]")
        out.append(raw[offset + len(title):])  # trailing punctuation, possessive, rest
        pos = m.end()
    out.append(segment[pos:])
    return "".join(out)


def link_line(line: str, titles: set[str], linked: set[str]) -> tuple[str, list[str]]:
    """Link first-mention titles in one unprotected line."""
    added: list[str] = []
    out: list[str] = []
    pos = 0
    for m in _PROTECTED.finditer(line):
        out.append(link_segment(line[pos:m.start()], titles, linked, added))
        out.append(m.group(0))  # existing link / URL: never touched
        pos = m.end()
    out.append(link_segment(line[pos:], titles, linked, added))
    return "".join(out), added


def link_note(note: Path, vault: Path, dry_run: bool, quiet: bool) -> int:
    if not note.is_file():
        print(f"Error: note not found: {note}", file=sys.stderr)
        return 1
    if not vault.is_dir():
        print(f"Error: vault root not found: {vault}", file=sys.stderr)
        return 1

    titles = load_titles(vault, note.stem)
    text = note.read_text(encoding="utf-8")

    # Titles already linked anywhere in the note stay linked-once.
    linked = {t for t in _EXISTING_LINK.findall(text) if t in titles}

    out_lines: list[str] = []
    added: list[str] = []
    for line in text.split("\n"):
        if line.startswith("#") or line.startswith("[^"):
            out_lines.append(line)  # headings, tag lines, footnote defs
            continue
        linked_line, line_added = link_line(line, titles, linked)
        out_lines.append(linked_line)
        added.extend(line_added)

    if not quiet:
        if added:
            print(f"Linked {len(added)} title(s): {', '.join(added)}")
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
    sys.exit(link_note(note, vault, args.dry_run, args.quiet))


if __name__ == "__main__":
    main()