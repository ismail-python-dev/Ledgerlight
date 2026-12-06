import re
import unicodedata

_TRAILING = re.compile(r"[ \t]+$", re.MULTILINE)


def clean_text(s: str) -> str:
    """NFKC-normalize (folds PDF ligatures such as U+FB00 'ff'), drop NULs and trailing spaces."""
    s = unicodedata.normalize("NFKC", s).replace("\x00", "")
    return _TRAILING.sub("", s).strip()
