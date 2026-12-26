"""Part identity: paths, printed numbers, releases, locks and problem reports.

A part IS its path (dev-docs/ContractProposalPartIdentity.md, accepted
2026-12-26): the blocks it sits in, then the rule that made it, then its name
inside that rule — ``core/chip/decouple/IOVDD_10``. A printed number such as C5
is only a label for people. Nothing in the engine may decide anything by it.

    <design>.numbers.json   path -> printed number; saved beside the source so
                            that building again gives the same numbers
    <design>.lock.json      the tool versions and part records a build used
    release                 a fingerprint of the compiled design and its lock

Pure Python 3 stdlib. No harness imports.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .core import ModellerError

NUMBERS_FORMAT = "wyred.numbers/1"
LOCK_FORMAT = "wyred.lock/1"
PROBLEMS_FORMAT = "wyred.problems/1"
#: The versions every output depends on. Raising either changes every release.
TOOLS = {"wyred": "0.2.0", "contract": "v4-ga019"}

_NAME = re.compile(r"[A-Za-z0-9_+~#.-]+\Z")
_NUMBER = re.compile(r"(.*?)(\d+)\Z", re.S)


# --- paths ------------------------------------------------------------------

def part_path(owner: str, rule: str = "", name: str = "") -> str:
    """``owner`` is a role or demand id ("core.chip"); ``rule`` and ``name``
    say which part of it. Without both, the part is the owner itself."""
    steps = owner.split(".") if owner else []
    for word in (rule, name):
        if word:
            if not _NAME.match(word):
                raise ModellerError(
                    "PART_NAME_BAD",
                    "part name %r in %r: use letters, digits and _ + ~ # . -"
                    % (word, owner))
            steps.append(word)
    return "/".join(steps)


def renamed_path(path: str, renames: Sequence[Tuple[str, str]]) -> str:
    """Where ``path`` lives now, after the ``renamed(old, new)`` lines."""
    for old, new in renames:
        if path == old or path.startswith(old + "/"):
            path = new + path[len(old):]
    return path


# --- printed numbers ----------------------------------------------------------

def _split(number: str) -> Tuple[str, int]:
    m = _NUMBER.match(number)
    return (m.group(1), int(m.group(2))) if m else (number, 0)


class Numbers:
    """Gives each path its printed number. The saved map wins; a new part takes
    the number after the highest one known; nothing else moves."""

    def __init__(self, saved: Optional[Dict[str, Any]] = None,
                 renames: Sequence[Tuple[str, str]] = ()):
        saved = saved or {}
        if saved and saved.get("format") != NUMBERS_FORMAT:
            raise ModellerError(
                "NUMBERS_BAD_FILE", "expected format %r, got %r"
                % (NUMBERS_FORMAT, saved.get("format")))
        self.known: Dict[str, str] = {}
        for group in ("unused", "numbers"):          # a part in use wins
            for path, number in sorted((saved.get(group) or {}).items()):
                self.known[renamed_path(path, renames)] = number
        owners: Dict[str, str] = {}
        for path, number in sorted(self.known.items()):
            if number in owners:
                raise ModellerError(
                    "NUMBERS_CLASH", "the saved numbers give %s to both %r "
                    "and %r" % (number, owners[number], path))
            owners[number] = path
        self.saved = bool(saved)
        self.used: Dict[str, str] = {}               # number -> path
        self.fixed: set = set()
        self.last: Dict[str, int] = {}
        for number in self.known.values():
            self._seen(number)

    def _seen(self, number: str) -> None:
        prefix, n = _split(number)
        self.last[prefix] = max(self.last.get(prefix, 0), n)

    def reserve(self, numbers: Iterable[str]) -> None:
        """Numbers fixed in the source. A counted part never takes one."""
        self.fixed |= set(numbers)

    def give(self, path: str, prefix: str, fixed: Optional[str]) -> str:
        number = fixed
        if number is None:
            number = self.known.get(path)
            if number is not None and (
                    _split(number)[0] != prefix or number in self.fixed):
                number = None                        # another kind of part now
        if number is None:
            n = self.last.get(prefix, 0) + 1
            while "%s%d" % (prefix, n) in self.fixed:
                n += 1
            number = "%s%d" % (prefix, n)
            self.last[prefix] = n
        if number in self.used:
            raise ModellerError(
                "RESOLVE_REFDES_CLASH",
                "number %r is used by both %r and %r"
                % (number, self.used[number], path))
        self.used[number] = path
        return number

    def table(self, design: str) -> Dict[str, Any]:
        """The map to save: every part, and the numbers of removed parts."""
        now = {path: number for number, path in self.used.items()}
        unused = {p: n for p, n in self.known.items()
                  if p not in now and n not in self.used}
        out = {"format": NUMBERS_FORMAT, "design": design, "numbers": now}
        if unused:
            out["unused"] = unused
        return out


def renumber(table: Dict[str, Any], order: Sequence[str] = (),
             fixed: Iterable[str] = ()) -> Dict[str, Any]:
    """A fresh map without gaps, counting along ``order`` (a list of paths, for
    example sorted by place on the board); the rest follow in path order.
    ``fixed`` paths keep their numbers."""
    now = table["numbers"]
    unknown = [p for p in order if p not in now]
    if unknown:
        raise ModellerError("NUMBERS_UNKNOWN_PART",
                            "no part named %s" % ", ".join(map(repr, unknown)))
    keep = {p: now[p] for p in fixed if p in now}
    taken, last, out = set(keep.values()), {}, dict(keep)
    rest = sorted(set(now) - set(order))
    for path in [*dict.fromkeys(order), *rest]:
        if path in keep:
            continue
        prefix = _split(now[path])[0]
        n = last.get(prefix, 0) + 1
        while "%s%d" % (prefix, n) in taken:
            n += 1
        last[prefix], out[path] = n, "%s%d" % (prefix, n)
    return {"format": NUMBERS_FORMAT, "design": table["design"], "numbers": out}


# --- locks and releases ---------------------------------------------------------

def _digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def part_fingerprint(db: Path, part: str) -> str:
    """One parts-database record, over all its files (NAME.json and any
    NAME.<something>.json beside it). A record is named ``maker/part``, filed
    one folder deeper, or ``generic/<kind>/...``."""
    maker, _, rest = part.partition("/")
    where = ([db / "generics" / (rest + ".json")] if maker == "generic" else
             sorted((db / "components" / maker).glob("*/%s.json" % rest)))
    for own in where:
        if own.is_file():
            files = [own, *sorted(own.parent.glob(own.stem + ".*.json"))]
            return _digest(b"".join(
                f.name.encode() + b"\0" + f.read_bytes() for f in files))
    raise ModellerError("PART_UNKNOWN",
                        "the parts database has no record %r" % part)


def make_lock(design: str, graph: Optional[Dict[str, Any]],
              saved: Optional[Dict[str, Any]] = None,
              parts_db: Optional[Path] = None,
              accept_changes: bool = False) -> Dict[str, Any]:
    """What this build depended on. With a saved lock, a difference stops the
    build unless ``accept_changes``. Without a database the saved fingerprints
    stand, so the release does not depend on whether one was given."""
    saved = saved or {}
    if saved and saved.get("format") != LOCK_FORMAT:
        raise ModellerError("LOCK_BAD_FILE", "expected format %r, got %r"
                            % (LOCK_FORMAT, saved.get("format")))
    before = saved.get("parts", {})
    parts: Dict[str, Optional[str]] = {}
    for name in sorted({c["part"] for c in (graph or {}).get("components", [])
                        if c.get("part")}):
        parts[name] = (part_fingerprint(parts_db, name) if parts_db
                       else before.get(name))
    lock = {"format": LOCK_FORMAT, "design": design, "tools": dict(TOOLS),
            "parts": parts}
    if saved and not accept_changes:
        changed = ["%s %s, locked at %s" % (t, TOOLS.get(t), v)
                   for t, v in sorted(saved.get("tools", {}).items())
                   if TOOLS.get(t) != v]
        changed += ["part record %s" % p for p in sorted(parts)
                    if before.get(p) not in (None, parts[p])]
        if changed:
            raise ModellerError(
                "LOCK_CHANGED", "this build differs from %s.lock.json: %s. "
                "Use --update-lock to accept it" % (design, "; ".join(changed)))
    return lock


def release_of(l1: Dict[str, Any], graph: Optional[Dict[str, Any]],
               tests: Any, lock: Dict[str, Any]) -> str:
    """The fingerprint of one compiled design. Comments in the source do not
    change it; any part, connection, number, test or tool does."""
    body = {"l1": {k: v for k, v in l1.items() if k != "release"},
            "l2": {k: v for k, v in (graph or {}).items() if k != "release"},
            "tests": tests, "lock": {k: v for k, v in lock.items()
                                     if k != "release"}}
    return _digest(json.dumps(body, sort_keys=True).encode())


def short_release(release: str) -> str:
    """The form printed on the board."""
    return release.split(":", 1)[1][:8].upper()


# --- problems ---------------------------------------------------------------------

def problem(code: str, message: str, level: str = "error",
            parts: Sequence[str] = (), rules: Sequence[str] = (),
            source: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """One finding, in the format every tool shares."""
    out: Dict[str, Any] = {"code": code, "level": level, "message": message}
    if parts:
        out["parts"] = list(parts)
    if rules:
        out["rules"] = list(rules)
    if source:
        out["source"] = dict(source)
    return out


def source_of(ident: str, sources: Dict[str, Dict[str, Any]]
              ) -> Optional[Dict[str, Any]]:
    """The line that declared ``ident``, or the nearest block around it."""
    while ident:
        if ident in sources:
            return sources[ident]
        ident = ident.rpartition(".")[0]
    return None


def problems_doc(design: str, found: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {"format": PROBLEMS_FORMAT, "design": design, "problems": found}
