"""wyred numbers — renumber a design's printed labels, only when asked.

``python3 -m wyred.numbers renumber <design>.numbers.json [--order FILE]
                                      [--keep PATH ...]``

Counts C1, C2, C3 ... afresh along FILE (one part path per line, for example
sorted by place on the board); parts not listed follow in path order. Gaps
close. A number fixed in the source is not in this map's hands: name such a
part with --keep. Nothing but labels changes: every part keeps its path.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .core import ModellerError
from .identity import renumber
from .paths import json_str


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("command", choices=["renumber"])
    ap.add_argument("map", type=Path)
    ap.add_argument("--order", type=Path)
    ap.add_argument("--keep", action="append", default=[], metavar="PATH")
    args = ap.parse_args(argv)
    table = json.loads(args.map.read_text(encoding="utf-8"))
    order = args.order.read_text(encoding="utf-8").split() if args.order else []
    try:
        new = renumber(table, order, args.keep)
    except ModellerError as exc:
        print("FAIL: %s" % exc, file=sys.stderr)
        return 1
    args.map.write_text(json_str(new), encoding="utf-8")
    moved = sum(table["numbers"][p] != n for p, n in new["numbers"].items())
    print("%d part(s), %d label(s) changed" % (len(new["numbers"]), moved))
    return 0


if __name__ == "__main__":
    sys.exit(main())
