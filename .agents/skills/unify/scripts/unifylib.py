"""Shared helpers for the unify skill scripts.

Everything is located relative to the git repository that contains the current working
directory, so the scripts work from any checkout or worktree and wherever the skill folder
lives. Files are read and written as bytes so that CRLF line endings and legacy encodings
survive untouched.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

GAME_DIRS = {"generals": "Generals/Code", "zh": "GeneralsMD/Code"}
CORE_DIR = "Core"
TREES = {"generals": "Generals/Code", "zh": "GeneralsMD/Code", "core": "Core"}
TREE_LABELS = {"generals": "Generals", "zh": "GeneralsMD", "core": "Core"}
SOURCE_EXTENSIONS = (".h", ".hpp", ".cpp", ".c", ".inl", ".cc")

# The copyright line differs between the games and is never merged. It is line 2 of the
# EA header ("**	Command & Conquer Generals(tm)" / "...Generals Zero Hour(tm)").
HEADER_RE = re.compile(rb"Command & Conquer Generals( Zero Hour)?\(tm\)")
HEADER_SEARCH_LINES = 6


class UnifyError(Exception):
    pass


def setup_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def run(args: list[str], cwd: Path | None = None, check: bool = True) -> str:
    proc = subprocess.run(args, cwd=cwd, capture_output=True)
    out = proc.stdout.decode("utf-8", errors="replace")
    if check and proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace")
        raise UnifyError(f"command failed ({proc.returncode}): {' '.join(args)}\n{err}{out}")
    return out


_repo_root: Path | None = None


def repo_root() -> Path:
    global _repo_root
    if _repo_root is None:
        try:
            top = run(["git", "rev-parse", "--show-toplevel"]).strip()
        except UnifyError as e:
            raise UnifyError("run this from inside a GeneralsGameCode checkout") from e
        root = Path(top)
        for d in ("Generals/Code", "GeneralsMD/Code", "Core"):
            if not (root / d).is_dir():
                raise UnifyError(f"{root} does not look like GeneralsGameCode (missing {d})")
        _repo_root = root
    return _repo_root


def git(*args: str, check: bool = True) -> str:
    return run(["git", *args], cwd=repo_root(), check=check)


def tree_path(tree: str, rel: str) -> Path:
    return repo_root() / TREES[tree] / rel


def repo_rel(tree: str, rel: str) -> str:
    return f"{TREES[tree]}/{rel}"


_tracked: list[str] | None = None


def tracked_files() -> list[str]:
    """Tracked files of the three trees as repo-relative paths with forward slashes."""
    global _tracked
    if _tracked is None:
        out = git("ls-files", "-z", "--", *TREES.values())
        _tracked = [p for p in out.split("\0") if p]
    return _tracked


def split_tree(repo_path: str) -> tuple[str, str] | None:
    for tree, prefix in TREES.items():
        if repo_path.startswith(prefix + "/"):
            return tree, repo_path[len(prefix) + 1:]
    return None


def resolve(spec: str) -> str:
    """Turn a user file spec into a path relative to Code/ (or Core/).

    Accepts 'GameEngine/...' paths, full repo paths and bare or partial names that are
    searched in all three trees.
    """
    s = spec.replace("\\", "/").strip().strip("/")
    root = repo_root()
    absolute = Path(spec)
    if absolute.is_absolute():
        try:
            s = absolute.resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            raise UnifyError(f"{spec} is outside the repository {root}")
    parts = split_tree(s)
    if parts:
        return parts[1]
    if any((root / prefix / s).exists() for prefix in TREES.values()):
        return s
    tracked = set()
    for p in tracked_files():
        parts = split_tree(p)
        if parts:
            tracked.add(parts[1])
    if s in tracked:
        return s
    low = s.lower()
    matches = sorted({rel for rel in tracked if rel.lower() == low or rel.lower().endswith("/" + low)})
    if len(matches) == 1:
        return matches[0]
    if not matches:
        raise UnifyError(f"no file matches '{spec}' in Generals/Code, GeneralsMD/Code or Core")
    listing = "\n  ".join(matches)
    raise UnifyError(f"'{spec}' is ambiguous, use one of:\n  {listing}")


def read_bytes(path: Path) -> bytes:
    return path.read_bytes()


def split_lines(data: bytes) -> list[bytes]:
    return data.splitlines(keepends=True)


def eol_of(data: bytes) -> bytes:
    crlf = data.count(b"\r\n")
    lf = data.count(b"\n") - crlf
    return b"\r\n" if crlf >= lf and crlf > 0 else b"\n"


def describe_eol(data: bytes) -> str:
    crlf = data.count(b"\r\n")
    lf = data.count(b"\n") - crlf
    if crlf and lf:
        return f"mixed (CRLF {crlf}, LF {lf})"
    return "CRLF" if crlf else "LF"


def with_eol(lines: list[bytes], eol: bytes) -> list[bytes]:
    out = []
    for line in lines:
        body = line.rstrip(b"\r\n")
        out.append(body + eol if line.endswith(b"\n") else body)
    return out


def header_index(lines: list[bytes]) -> int | None:
    for i, line in enumerate(lines[:HEADER_SEARCH_LINES]):
        if HEADER_RE.search(line):
            return i
    return None


def normalize_header(lines: list[bytes]) -> list[bytes]:
    idx = header_index(lines)
    if idx is None:
        return list(lines)
    out = list(lines)
    out[idx] = HEADER_RE.sub(b"Command & Conquer Generals<GAME>(tm)", out[idx])
    return out


def compare_pair(rel: str) -> dict:
    """Compare the Generals and GeneralsMD copies of rel."""
    g = tree_path("generals", rel)
    z = tree_path("zh", rel)
    info = {"generals": g.is_file(), "zh": z.is_file()}
    if not (info["generals"] and info["zh"]):
        info["state"] = "single"
        return info
    gd, zd = read_bytes(g), read_bytes(z)
    gl, zl = normalize_header(split_lines(gd)), normalize_header(split_lines(zd))
    info["eol"] = (describe_eol(gd), describe_eol(zd))
    if gl == zl:
        info["state"] = "identical"
        info["changed"] = 0
        return info
    gn = [x.rstrip(b"\r\n") for x in gl]
    zn = [x.rstrip(b"\r\n") for x in zl]
    if gn == zn:
        info["state"] = "eol-only"
        info["changed"] = 0
        return info
    info["state"] = "different"
    info["changed"] = count_changed(gn, zn)
    return info


def count_changed(a: list[bytes], b: list[bytes]) -> int:
    import difflib

    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    n = 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag != "equal":
            n += max(i2 - i1, j2 - j1)
    return n


def decode(lines: list[bytes]) -> list[str]:
    return [x.decode("latin-1").rstrip("\r\n") for x in lines]


# ---------------------------------------------------------------------------------------
# CMakeLists entries
#
# Source lists hold one path per line. A file that is not built by a tree is commented out
# with '#' in column 0 ("#    Include/Common/X.h") or, in the library lists, with '#' after
# the indentation ("    #ww3d.cpp"). Lines with anything after the path, such as
# "#Include/Common/simpleplayer.h # unused", are annotations and are never toggled.

_ACTIVE_RE = re.compile(rb"^([ \t]+)([^\s#]\S*)[ \t]*$")
_PENDING_COL0_RE = re.compile(rb"^#([ \t]*)([^\s#]\S*)[ \t]*$")
_PENDING_INDENT_RE = re.compile(rb"^([ \t]+)#([^\s#]\S*)[ \t]*$")


def parse_entry(line: bytes) -> tuple[str, str] | None:
    """Return (state, token) for a plain source-list line, else None."""
    body = line.rstrip(b"\r\n")
    m = _ACTIVE_RE.match(body)
    if m:
        return "active", m.group(2).decode("latin-1")
    m = _PENDING_COL0_RE.match(body) or _PENDING_INDENT_RE.match(body)
    if m:
        return "commented", m.group(2).decode("latin-1")
    return None


def comment_line(line: bytes) -> bytes:
    return b"#" + line


def uncomment_line(line: bytes) -> bytes:
    i = line.index(b"#")
    return line[:i] + line[i + 1:]


class CMakeEntry:
    def __init__(self, cmake: Path, base: str, entry: str, hits: list[tuple[int, str]],
                 mentions: list[int], case_hits: list[tuple[int, str, str]]):
        self.cmake = cmake          # CMakeLists.txt path
        self.base = base            # directory of the CMakeLists relative to the tree
        self.entry = entry          # path as listed
        self.hits = hits            # (line index, state) of exact entries
        self.mentions = mentions    # other lines that contain the path text
        self.case_hits = case_hits  # entries that differ only in letter case

    @property
    def state(self) -> str:
        if not self.hits:
            return "absent"
        states = {s for _, s in self.hits}
        if len(self.hits) > 1:
            return "duplicate:" + "+".join(sorted(states))
        return self.hits[0][1]

    def describe(self, root: Path) -> str:
        rel = self.cmake.relative_to(root).as_posix()
        text = f"{self.state} in {rel}"
        if self.mentions:
            text += f" (also mentioned on line {', '.join(str(i + 1) for i in self.mentions)})"
        if self.case_hits:
            text += " (case differs: " + ", ".join(f"line {i + 1} '{t}'" for i, _, t in self.case_hits) + ")"
        return text


def find_cmake_entry(tree: str, rel: str) -> CMakeEntry | None:
    """Find the CMakeLists.txt that lists rel, searching from the file's folder upwards."""
    base_dir = repo_root() / TREES[tree]
    parts = rel.split("/")
    nearest = None
    for i in range(len(parts) - 1, 0, -1):
        base = "/".join(parts[:i])
        cmake = base_dir / base / "CMakeLists.txt"
        if not cmake.is_file():
            continue
        entry = "/".join(parts[i:])
        lines = split_lines(read_bytes(cmake))
        hits, mentions, case_hits = [], [], []
        needle = entry.encode("latin-1")
        for idx, line in enumerate(lines):
            parsed = parse_entry(line)
            if parsed and parsed[1] == entry:
                hits.append((idx, parsed[0]))
            elif parsed and parsed[1].lower() == entry.lower():
                case_hits.append((idx, parsed[0], parsed[1]))
            elif needle in line:
                mentions.append(idx)
        found = CMakeEntry(cmake, base, entry, hits, mentions, case_hits)
        if hits or case_hits:
            return found
        if nearest is None:
            nearest = found
    return nearest


def move_variant(entry: CMakeEntry | None, rel: str, both: bool) -> tuple[str, str | None]:
    """Name of the unify_move_files.py function whose CMake handling matches, plus a warning."""
    name = "unify_file" if both else "unify_move_file"
    if entry is None:
        return name, "no CMakeLists.txt lists this file"
    first = rel.split("/")[0]
    folder = rel.rsplit("/", 1)[0]
    if entry.base == folder and entry.base != first:
        return name + "_lib", None
    if entry.base == first:
        return name, None
    return name, f"listed in {entry.base}/CMakeLists.txt, which no unify_move_files.py variant uses"
