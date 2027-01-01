"""Web exercises: the learner builds a page or a React app out of a few files.

The files travel as JSON text, {"index.html": "...", "style.css": "..."}, in the same columns that
hold starter code and answers. They run only in the browser, never on a Folio server.
"""
import json
import re

WEB_ENTRY = {"page": ("index.html",), "react": ("App.jsx", "App.tsx")}   # test_mode -> one of these must be there
MAX_FILES = 10
MAX_CHARS = 16_000   # all files together: the AI has to be able to read them in one go
_FILE_NAME = re.compile(r"[\w-]{1,40}\.(html|css|js|jsx|ts|tsx)")


def read_files(mode, text):
    """Returns (files, error message)."""
    try:
        files = json.loads(text)
    except (TypeError, ValueError):
        files = None
    if not isinstance(files, dict) or not all(isinstance(code, str) for code in files.values()):
        return None, "The files could not be read"
    if not all(_FILE_NAME.fullmatch(name) for name in files):
        return None, "One of the file names can't be used"
    if not any(name in files for name in WEB_ENTRY[mode]):
        return None, f"There must be a file called {' or '.join(WEB_ENTRY[mode])}"
    if len(files) > MAX_FILES:
        return None, f"Use at most {MAX_FILES} files"
    if sum(map(len, files.values())) > MAX_CHARS:
        return None, f"Keep all the files together under {MAX_CHARS:,} characters"
    return files, None
