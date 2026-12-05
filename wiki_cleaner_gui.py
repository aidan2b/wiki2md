"""Wikipedia Text Cleaner GUI application."""

import re
import tkinter as tk
from tkinter import ttk
from typing import Optional

# Pre-compiled regex patterns for performance
_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"<!--.*?-->", re.DOTALL), ""),
    (re.compile(r"\{\{[^}]*\}\}"), ""),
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
    (re.compile(r"&#\d+;"), ""),
    (re.compile(r"<[^>]+>"), ""),
    (re.compile(r" +"), " "),
    (re.compile(r" +([.,;:!?])"), r"\1"),
    (re.compile(r"\n{3,}"), "\n\n"),
    (re.compile(r"^[ \t]+|[ \t]+$", re.MULTILINE), ""),
]


def clean_text(text: str) -> str:
    """Clean Wikipedia text by removing markup, references, and formatting artifacts."""
    if not text:
        return ""
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text.strip()


class WikiCleanerApp:
    """GUI application for cleaning Wikipedia text."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Wikipedia Text Cleaner")
        self.root.geometry("1000x600")
        self._pending_clean: Optional[str] = None
        self._setup_ui()

    def _setup_ui(self) -> None:
        """Set up the user interface."""
        main_frame = ttk.Frame(self.root, padding="10")
        main_frame.grid(row=0, column=0, sticky="nsew")

        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)
        main_frame.columnconfigure(0, weight=1)
        main_frame.columnconfigure(1, weight=1)
        main_frame.rowconfigure(0, weight=1)

        # Left text area (editable input)
        left_frame = ttk.Frame(main_frame)
        left_frame.grid(row=0, column=0, sticky="nsew", padx=5, pady=5)
        self.left_text = tk.Text(
            left_frame, wrap=tk.WORD, font=("Arial", 10), undo=True
        )
        left_scroll = ttk.Scrollbar(
            left_frame, orient=tk.VERTICAL, command=self.left_text.yview
        )
        self.left_text.configure(yscrollcommand=left_scroll.set)
        self.left_text.grid(row=0, column=0, sticky="nsew")
        left_scroll.grid(row=0, column=1, sticky="ns")
        left_frame.columnconfigure(0, weight=1)
        left_frame.rowconfigure(0, weight=1)

        # Right text area (read-only output)
        right_frame = ttk.Frame(main_frame)
        right_frame.grid(row=0, column=1, sticky="nsew", padx=5, pady=5)
        self.right_text = tk.Text(
            right_frame,
            wrap=tk.WORD,
            font=("Arial", 10),
            background="#f5f5f5",
        )
        right_scroll = ttk.Scrollbar(
            right_frame, orient=tk.VERTICAL, command=self.right_text.yview
        )
        self.right_text.configure(yscrollcommand=right_scroll.set)
        self.right_text.grid(row=0, column=0, sticky="nsew")
        right_scroll.grid(row=0, column=1, sticky="ns")
        right_frame.columnconfigure(0, weight=1)
        right_frame.rowconfigure(0, weight=1)

        # Make right panel read-only but allow selection and copy
        self.right_text.bind("<Key>", self._block_input)
        self.right_text.bind("<Control-a>", self._select_all)
        self.right_text.bind("<Control-A>", self._select_all)

        # Enable Ctrl+A select-all on left panel
        self.left_text.bind("<Control-a>", self._select_all)
        self.left_text.bind("<Control-A>", self._select_all)

        self.left_text.bind("<<Modified>>", self._on_text_modified)

    def _block_input(self, event: tk.Event) -> str | None:
        """Block all input except Ctrl+C for copy."""
        # Allow Ctrl+C (copy) to pass through
        if event.state & 0x4 and event.keysym.lower() == "c":
            return None
        return "break"

    def _select_all(self, event: tk.Event) -> str:
        """Select all text in the widget that triggered the event."""
        event.widget.tag_add(tk.SEL, "1.0", tk.END)
        event.widget.mark_set(tk.INSERT, "1.0")
        event.widget.see(tk.INSERT)
        return "break"

    def _clean_text(self) -> None:
        """Clean the text from left pane and display in right pane."""
        raw_text = self.left_text.get("1.0", tk.END)
        cleaned_text = clean_text(raw_text)

        self.right_text.delete("1.0", tk.END)
        self.right_text.insert("1.0", cleaned_text)

    def _on_text_modified(self, event: tk.Event) -> None:
        """Called when text in left pane is modified."""
        self.left_text.edit_modified(False)
        if self._pending_clean:
            self.root.after_cancel(self._pending_clean)
        self._pending_clean = self.root.after(150, self._clean_text)


def main() -> None:
    """Run the application."""
    root = tk.Tk()
    WikiCleanerApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
