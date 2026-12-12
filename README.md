# wiki2md

Fetch Wikipedia articles and save them as Markdown files.

## Usage

```bash
python wiki2md.py "Article Title"
```

For summary only:

```bash
python wiki2md.py -s "Article Title"
```

Write somewhere else, e.g. an Obsidian vault root:

```bash
python wiki2md.py "Article Title" --output-dir "/path/to/vault"
```

An existing target file is never overwritten (exit code 2, "Skipped"), so
manual edits and agent-added `[[links]]` survive re-runs. Pass `--force` to
overwrite deliberately. On success the script prints the saved path and the
canonical `https://en.wikipedia.org/wiki/...` URL of the article.

## Tagging with existing vault notes

`wiki2md_link.py` tags a saved note with `[[links]]` to existing root notes
in an Obsidian vault — a deterministic replacement for a manual labeling
pass:

```bash
python3 wiki2md_link.py "/path/to/vault/Article Title.md" "/path/to/vault" [--dry-run]
```

It wraps the first occurrence of any existing root-note title in `[[Name]]`
(longest title match wins, each title at most once per note). Matching is
title-driven and supports multi-word titles with lowercase connectors,
Unicode letters, and internal punctuation, such as `Council on Foreign
Relations`, `José Martí`, `Barnes & Noble`, and `Star Wars: The Empire Strikes
Back`. Titles must start with a capital letter or digit; lowercase-leading
titles are not auto-linked. It skips headings and tag lines, footnote
definitions, existing `[[...]]` links, URLs and the note's own title, and never
re-links a title already linked in the note. `--dry-run` reports what would be
linked without writing. Stdlib-only.

### Location-aware link rules

The linker is configured by `linker_rules.json` (next to the script):

- `geo_tags` — notes whose first line contains any of these tags are treated
  as geographic titles and are **not** linked inside a multi-word proper
  noun. `Palestine Hotel`, `Washington Post` and `Children's Hope India` do
  not link `Palestine`, `Washington` or `India`; the exact full title still
  links normally.
- `combo_tags` / `combo_separator` — a bare city mention links to a unique
  `City, Region` note with a display alias, e.g. `[[Abilene, Kansas|Abilene]]`.
  Bare names shared by several notes (`Springfield` → 5 cities) are skipped;
  an explicit `Springfield, Oregon` still links exactly.
- `denylist` — titles never auto-linked. Seeded with `King` (the vault note
  is King.com, the game studio) and `Washington` (the note is the state, but
  mentions usually mean Washington, D.C. or the Post).

Edit the JSON to tune behavior; no code changes needed. Always `--dry-run`
first and audit the reported aliases before applying links.

### Tests

```bash
python3 -B -m unittest -v test_wiki2md_link.py
```

The suite covers multi-word titles, Unicode, punctuation, geo guards,
aliases, denylisting, protected spans, possessives, and link-once behavior.

## Configuration

Create a `.env` file to set the output directory:

```
OUTPUT_DIR=/path/to/your/folder
```

`--output-dir` overrides it. The script is stdlib-only; any Python 3.9+
interpreter runs it, no virtualenv required.
