"""Find language names in executable Python, ignoring comments and docstrings.

A regex cannot tell a docstring from code, and the distinction is the whole point
of this check: a comment explaining *why* a Tamil form must not be labelled
`telugu` is documentation the project wants, whereas `if language == "telugu"` in
the decision engine is what it forbids.

Using `tokenize` removes comments and string literals properly, so what remains is
executable source. String literals are excluded too: a language name appearing as a
dict key or a log message is data, not a branch, and section 2 of the audit covers
actual comparisons separately.

Usage: python scripts/_audit_language_names.py backend/app/decision backend/app/knowledge
Exits 1 and prints offending lines if any are found.
"""

from __future__ import annotations

import io
import pathlib
import sys
import tokenize

NAMES = {
    "hindi",
    "telugu",
    "kannada",
    "malayalam",
    "tamil",
    "hinglish",
    "devanagari",
}

# Identifiers that legitimately contain a language name because they are field
# names in the data model or resource keys, not per-language logic.
ALLOWED_IDENTIFIERS = {
    "label_hi",
    "disclaimer_hi",
    "recommendation_text_hi",
    "category_label_hi",
    "hinglish_marker_count",
    "hinglish_marker_ratio",
    "hinglish_markers",
    "hinglish_marker_ratio",
}


def offenders(path: pathlib.Path) -> list[tuple[int, str]]:
    source = path.read_text(encoding="utf-8")
    found: list[tuple[int, str]] = []
    try:
        tokens = tokenize.generate_tokens(io.StringIO(source).readline)
        for token in tokens:
            # Comments and strings are documentation or data, not control flow.
            if token.type in (tokenize.COMMENT, tokenize.STRING):
                continue
            if token.type is not tokenize.NAME:
                continue
            lowered = token.string.lower()
            if token.string in ALLOWED_IDENTIFIERS:
                continue
            if any(name in lowered for name in NAMES):
                found.append((token.start[0], token.string))
    except tokenize.TokenError as exc:  # pragma: no cover
        found.append((0, f"could not tokenize: {exc}"))
    return found


def main(argv: list[str]) -> int:
    problems: list[str] = []
    for target in argv[1:]:
        root = pathlib.Path(target)
        files = sorted(root.rglob("*.py")) if root.is_dir() else [root]
        for path in files:
            for line, name in offenders(path):
                problems.append(f"{path}:{line}: identifier {name!r}")
    if problems:
        print("\n".join(problems))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
