"""Validate the YAML knowledge base and compile it into data/kb.sqlite.

Usage: python scripts/compile_kb.py
Exit code 1 and a list of problems if the lint fails.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bank_saathi.config import load_settings  # noqa: E402
from bank_saathi.kb import KB, KBError, compile_kb  # noqa: E402


def main() -> int:
    s = load_settings()
    try:
        compile_kb(s.kb_dir, s.db_path)
    except KBError as exc:
        print(exc)
        return 1
    kb = KB(s.kb_dir, s.db_path)
    kinds: dict[str, int] = {}
    for a in kb.atoms.values():
        kinds[a.kind] = kinds.get(a.kind, 0) + 1
    print(f"Compiled {len(kb.atoms)} atoms {kinds} into {s.db_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
