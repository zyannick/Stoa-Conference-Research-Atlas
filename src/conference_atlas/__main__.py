"""Module entrypoint enabling `python3 -m conference_atlas`."""

from __future__ import annotations

from conference_atlas.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
