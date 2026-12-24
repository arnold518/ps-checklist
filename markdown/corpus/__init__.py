"""Build problem statements and editorials as Markdown."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT.parent      # the website: its PDFs, and a few modules used here
if str(SITE) not in sys.path:
    sys.path.append(str(SITE))


def hand_checked(path):
    """Whether a path is inside the folders that no program may write its output to."""
    return any(Path(path).resolve().is_relative_to(ROOT / name) for name in ('transcriptions', 'source-lists'))
