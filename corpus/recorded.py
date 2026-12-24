"""Open evidence saved before the repository was reorganized on 2026-12-24.

Saved records and scripts are kept unchanged, so they still use the old names.
"""
import importlib
import importlib.util
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = ('corpus', 'corpus.sources', 'corpus.batches', 'catalog')


def recorded_module(path):
    """Load a saved script whose imports still say `from scripts.name import ...`."""
    path = Path(path)
    text = path.read_text(encoding='utf-8')
    for other in path.parent.glob('*.py'):      # saved scripts can load their neighbours
        if other != path and other.name in text:
            text += other.read_text(encoding='utf-8')
    for name in set(re.findall(r'\bfrom scripts\.(\w+) import', text)):
        package = next(p for p in PACKAGES if importlib.util.find_spec(f'{p}.{name}'))
        sys.modules[f'scripts.{name}'] = importlib.import_module(f'{package}.{name}')
    spec = importlib.util.spec_from_file_location('recorded_' + re.sub(r'\W', '_', path.stem), path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
