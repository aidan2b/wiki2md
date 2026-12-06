#!/usr/bin/env python3
"""wiki2md.py - Fetch Wikipedia article and save as Markdown for Obsidian."""

import argparse
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path


def load_env() -> None:
    """Load environment variables from .env file if it exists."""
    env_path = Path(__file__).parent / ".env"
    if env_path.exists():
        with open(env_path) as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    key, _, value = line.partition("=")
                    # Remove surrounding quotes if present
                    value = value.strip().strip("'\"")
                    os.environ.setdefault(key.strip(), value)


load_env()

# =============================================================================
# CONFIGURATION
# =============================================================================
OUTPUT_DIR = Path(os.environ.get("OUTPUT_DIR", Path.home() / "Wikipedia"))

# Sections to exclude from the output
EXCLUDED_SECTIONS: set[str] = {
    "References",
    "External links",
    "See also",
    "Notes",
    "Further reading",
    "Bibliography",
}
# =============================================================================


_CLEANUP_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"<!--.*?-->", re.DOTALL), ""),
    (re.compile(r"\{\{[^{}]*\}\}"), ""),
    (re.compile(r"\{\|.*?\|\}", re.DOTALL), ""),
    (re.compile(r"\[\d+\]"), ""),
    (re.compile(r"\[[a-zA-Z][^\]]*\]"), ""),
    (re.compile(r"\[\[(?:[^|\]]*\|)?([^\]]+)\]\]"), r"\1"),
    (re.compile(r"\[\[|\]\]"), ""),
    (re.compile(r"&nbsp;"), " "),
    (re.compile(r"&quot;"), '"'),
    (re.compile(r"&amp;"), "&"),
    (re.compile(r"&lt;"), "<"),
    (re.compile(r"&gt;"), ">"),
    (re.compile(r"&ndash;"), "–"),
    (re.compile(r"&mdash;"), "—"),
    (re.compile(r"&#\d+;"), ""),
    (re.compile(r"<[^>]+>"), ""),
    (re.compile(r" +"), " "),
    (re.compile(r" +([.,;:!?])"), r"\1"),
    (re.compile(r"^[ \t]+|[ \t]+$", re.MULTILINE), ""),
    # Ensure paragraph breaks (single newlines between text) become double newlines for markdown
    (re.compile(r"(?<!\n)\n(?!\n)"), "\n\n"),
    # Then collapse any excessive newlines back to double
    (re.compile(r"\n{3,}"), "\n\n"),
]

_HEADER_PATTERN = re.compile(r"^(={2,})\s*(.+?)\s*\1\s*$", re.MULTILINE)


def clean_wikipedia_text(text: str) -> str:
    """Clean Wikipedia text by removing markup and artifacts."""
    if not text:
        return ""

    prev_text = None
    while prev_text != text:
        prev_text = text
        for pattern, replacement in _CLEANUP_PATTERNS:
            text = pattern.sub(replacement, text)

    return text.strip()


def process_sections(text: str, excluded_sections: set[str]) -> str:
    """Convert wiki headers to markdown and filter out excluded sections."""
    lines = text.split("\n")
    result: list[str] = []
    skip_section = False
    skip_level = 0

    for line in lines:
        match = _HEADER_PATTERN.match(line)

        if match:
            level = len(match.group(1))
            title = match.group(2).strip()

            if title in excluded_sections:
                skip_section = True
                skip_level = level
                continue

            if skip_section and level <= skip_level:
                skip_section = False

            if not skip_section:
                md_header = "#" * level + " " + title
                result.append(md_header)
        else:
            if not skip_section:
                result.append(line)

    return "\n".join(result)


def fetch_wikipedia_article(title: str, summary_only: bool = False) -> tuple[str, str]:
    """
    Fetch article from Wikipedia API.

    Args:
        title: The article title to fetch.
        summary_only: If True, only fetch the intro/summary.

    Returns:
        Tuple of (actual_title, content)
    """
    base_url = "https://en.wikipedia.org/w/api.php"
    # Wikipedia uses underscores instead of spaces in article titles
    # Also remove backslashes from shell escaping (e.g., "Long\ Island" -> "Long Island")
    wiki_title = title.replace("\\", "").replace(" ", "_")
    params = {
        "action": "query",
        "titles": wiki_title,
        "prop": "extracts",
        "explaintext": "true",
        "format": "json",
        "redirects": "1",
    }

    if summary_only:
        params["exintro"] = "true"

    query_string = urllib.parse.urlencode(params)
    url = f"{base_url}?{query_string}"

    req = urllib.request.Request(
        url, headers={"User-Agent": "ObsidianWikiImporter/1.0"}
    )

    with urllib.request.urlopen(req, timeout=30) as response:
        data = json.loads(response.read().decode("utf-8"))

    pages = data.get("query", {}).get("pages", {})

    if not pages:
        raise ValueError(f"No results found for '{title}'")

    page = next(iter(pages.values()))

    if "missing" in page:
        raise ValueError(f"Wikipedia article not found: '{title}'")

    actual_title = page.get("title", title)
    content = page.get("extract", "")

    return actual_title, content


def sanitize_filename(title: str) -> str:
    """Convert article title to valid filename."""
    invalid_chars = '<>:"/\\|?*'
    filename = title
    for char in invalid_chars:
        filename = filename.replace(char, "-")
    return filename.strip()


def create_markdown(content: str, summary_only: bool = False) -> str:
    """Process and format content as clean Markdown."""
    if summary_only:
        # Summary doesn't have headers to process
        return clean_wikipedia_text(content)

    processed = process_sections(content, EXCLUDED_SECTIONS)
    cleaned = clean_wikipedia_text(processed)
    return cleaned


def parse_args() -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description="Fetch Wikipedia article and save as Markdown for Obsidian."
    )
    parser.add_argument("title", help="Wikipedia article title to fetch")
    parser.add_argument(
        "-s",
        "--summary",
        action="store_true",
        help="Only fetch the intro/summary section",
    )
    parser.add_argument(
        "-o",
        "--output-dir",
        help=(
            "Override OUTPUT_DIR (e.g. an Obsidian vault root). "
            "Relative paths resolve from the current directory."
        ),
    )
    parser.add_argument(
        "-f",
        "--force",
        action="store_true",
        help=(
            "Overwrite the target file if it already exists. By default an "
            "existing file is skipped so manual edits and agent-added "
            "[[links]] are never lost."
        ),
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    title = args.title.strip()

    if not title:
        print("Error: Article title cannot be empty", file=sys.stderr)
        sys.exit(1)

    try:
        mode = "summary" if args.summary else "full article"
        print(f"Fetching {mode}: {title}...")

        actual_title, content = fetch_wikipedia_article(
            title, summary_only=args.summary
        )

        markdown = create_markdown(content, summary_only=args.summary)

        # Guard against transient empty API extracts: fail loudly instead of
        # leaving a phantom 0-byte note that later runs would skip as "exists".
        if not markdown.strip():
            raise ValueError(
                f"Wikipedia returned empty content for '{title}' "
                "(transient API issue?); no file was written - re-run to retry"
            )

        output_dir = Path(args.output_dir).expanduser() if args.output_dir else OUTPUT_DIR
        output_dir.mkdir(parents=True, exist_ok=True)

        filename = sanitize_filename(actual_title) + ".md"
        output_path = output_dir / filename
        if output_path.exists() and not args.force:
            print(f"Skipped: {output_path} already exists (use --force to overwrite)")
            sys.exit(2)
        output_path.write_text(markdown, encoding="utf-8")

        print(f"Saved: {output_path}")
        # Canonical URL so the caller can add a source line without guessing.
        print(f"URL: https://en.wikipedia.org/wiki/{urllib.parse.quote(actual_title.replace(' ', '_'))}")

    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print(f"Unexpected error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
