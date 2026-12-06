import sys
sys.stdout.reconfigure(encoding="utf-8")
#!/usr/bin/env python3
"""
DEPRECATED — tools/build_series_index.py

`apps/foundations/SERIES_INDEX.md` is now maintained directly as the canonical
cross-book structural map (Books 1-5+ and upcoming volumes).

This script previously hardcoded Books 1-4 only and has been retired as a safe
no-op guard so automated or worker sessions never accidentally overwrite Book 5+
entries in `SERIES_INDEX.md`.
"""


def main() -> int:
    print(
        "[DEPRECATED NO-OP] tools/build_series_index.py is retired. "
        "Read and update apps/foundations/SERIES_INDEX.md directly (Books 1-5+)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
