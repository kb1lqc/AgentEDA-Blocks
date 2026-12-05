#!/usr/bin/env python3
"""Check that every human equation stamp a pull request adds names the PR author.

Usage (repo root, CI on pull requests):
  python3 tools/check_stamps.py --author LOGIN --base REF [--head REF]
The library's own checker (AgentEDA-Parts tools/check_stamps.py, from the checkout analysis/_zl.py pins), pointed at this
repo's equation records: blocks/*/equations.toml and equations/*.toml. A stamp made in Claude Code
(`equations.py stamp --approved-in-claude-code`) is held to the same rule. Exit 0 = OK, 1 = a finding or a tool error.
"""

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from analysis._zl import ZL  # noqa: E402

PATHSPECS = (":(glob)blocks/*/equations.toml", ":(glob)equations/*.toml")


def library_checker():
    src = ZL / "tools" / "check_stamps.py"
    if not src.is_file():
        raise SystemExit(f"check_stamps: FAIL: no {src} (library checkout missing or too old)")
    sys.path.insert(0, str(ZL))
    spec = importlib.util.spec_from_file_location("lib_check_stamps", src)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.PATHSPECS = PATHSPECS
    return mod


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--root" not in argv:
        argv += ["--root", str(ROOT)]
    return library_checker().main(argv)


if __name__ == "__main__":
    sys.exit(main())
