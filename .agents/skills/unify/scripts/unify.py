#!/usr/bin/env python3
"""Mechanics for merging Generals and GeneralsMD copies of a file and moving them to Core.

Run from anywhere inside a GeneralsGameCode checkout or worktree:

  unify.py status    <files...>                 where each file stands
  unify.py diff      <files...> [-U n]          Generals vs GeneralsMD, copyright line ignored
  unify.py deps      <files...>                 dependency candidates of the merge
  unify.py sync      <files...> --from zh|generals
                                                copy a merged copy over the other game's copy
  unify.py check     <files...> [--moved] [--base REV]
                                                merge or move invariants; warns about plain
                                                RTS_GENERALS conditions the merge added
  unify.py touched   <files...> [--base REV]    blocks the merge touched in files that stay,
                                                and whether each is the same in both games
  unify.py inherited <files...> [--base REV] [--retail on|off|both] [--game generals|zh|both]
                                                what each game inherited from the other side
                     [--list]                   ... as a hunk inventory with ids and functions
  unify.py uses      <names...> [--game generals|zh|both]
                                                where names are defined and used, by area
  unify.py move      <files...> [--dry-run]     move merged files to Core

Files are paths relative to Code/ (GameEngine/Source/...), full repository paths, or bare
or partial names (ThingTemplate.cpp, Common/ThingTemplate.h).
"""

from __future__ import annotations

import argparse
import difflib
import re
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # keep the skill folder free of __pycache__
sys.path.insert(0, str(Path(__file__).resolve().parent))

import ppresolve  # noqa: E402
from unifylib import (  # noqa: E402
    GAME_DIRS, SOURCE_EXTENSIONS, TREE_LABELS, TREES, UnifyError, comment_line, compare_pair, count_changed,
    decode, describe_eol, eol_of, find_cmake_entry, git, header_index, move_variant, normalize_header,
    read_bytes, repo_rel, repo_root, resolve, setup_console, split_lines, split_tree, tracked_files,
    tree_path, uncomment_line, with_eol,
)

MOVE_SCRIPT = "scripts/cpp/unify_move_files.py"


def resolve_all(specs: list[str]) -> list[str]:
    seen, out = set(), []
    for spec in specs:
        rel = resolve(spec)
        if rel not in seen:
            seen.add(rel)
            out.append(rel)
    return out


# --------------------------------------------------------------------------------- status

def cmd_status(args) -> int:
    root = repo_root()
    for rel in resolve_all(args.files):
        print(rel)
        present = {t: tree_path(t, rel).is_file() for t in ("generals", "zh", "core")}
        print("  present:   " + ", ".join(TREE_LABELS[t] for t, p in present.items() if p) or "nowhere")
        if present["generals"] and present["zh"]:
            info = compare_pair(rel)
            state = info["state"]
            if state == "identical":
                print("  content:   identical except the copyright line -> ready to move")
            elif state == "eol-only":
                print(f"  content:   differs only in line endings {info['eol']}")
            else:
                print(f"  content:   differs, {info['changed']} changed lines -> needs merge")
            print(f"  eol:       Generals {info['eol'][0]}, GeneralsMD {info['eol'][1]}")
        entries = {}
        for tree in ("generals", "zh", "core"):
            entry = find_cmake_entry(tree, rel)
            entries[tree] = entry
            text = entry.describe(root) if entry else "no CMakeLists.txt found"
            print(f"  cmake {TREE_LABELS[tree]:<10} {text}")
        both = present["generals"] and present["zh"]
        if not present["core"] and (present["generals"] or present["zh"]):
            source = "zh" if present["zh"] else "generals"
            variant, warning = move_variant(entries[source], rel, both)
            print(f"  move with: {variant}" + (f" (warning: {warning})" if warning else ""))
        for hazard in include_hazards(rel):
            print(f"  hazard:    {hazard}")
    return 0


def include_hazards(rel: str) -> list[str]:
    """Game headers that include rel by bare name from the same folder.

    Sources of the same library still find a moved sibling through the library's include
    directories, but a header in that folder is also included from other targets, which lack
    them. Such includes need the library prefix after the move ("WW3D2/ww3d.h", c830622d13).
    """
    folder, _, name = rel.rpartition("/")
    if not folder:
        return []
    pattern = re.compile(rb'#\s*include\s*"' + re.escape(name.encode()) + rb'"', re.I)
    hazards = []
    for path in tracked_files():
        parts = split_tree(path)
        if not parts or parts[0] == "core":
            continue
        tree, prel = parts
        pfolder, _, pname = prel.rpartition("/")
        if pfolder != folder or prel == rel or not pname.lower().endswith((".h", ".hpp", ".inl")):
            continue
        file = repo_root() / path
        if file.is_file() and pattern.search(read_bytes(file)):
            hazards.append(f'{path} includes "{name}" by bare name')
    return hazards


# ----------------------------------------------------------------------------------- diff

def pair_lines(rel: str) -> tuple[list[str], list[str]]:
    g, z = tree_path("generals", rel), tree_path("zh", rel)
    if not g.is_file() or not z.is_file():
        raise UnifyError(f"{rel} does not exist in both games")
    return (decode(normalize_header(split_lines(read_bytes(g)))),
            decode(normalize_header(split_lines(read_bytes(z)))))


def cmd_diff(args) -> int:
    for rel in resolve_all(args.files):
        gl, zl = pair_lines(rel)
        diff = list(difflib.unified_diff(gl, zl, f"Generals/Code/{rel}", f"GeneralsMD/Code/{rel}",
                                         n=args.context, lineterm=""))
        if not diff:
            print(f"{rel}: identical except the copyright line")
        for line in diff:
            print(line)
    return 0


# ----------------------------------------------------------------------------------- deps

_INCLUDE_RE = re.compile(r'^\s*#\s*include\s*[<"]([^>"]+)[>"]')
_IDENT_RE = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]{2,}\b")
_CPP_WORDS = set("""
alignas alignof and asm auto bool break case catch char class const constexpr const_cast continue
decltype default delete do double dynamic_cast else enum explicit export extern false float for
friend goto if inline int long mutable namespace new noexcept not nullptr operator or private
protected public register reinterpret_cast return short signed sizeof static static_assert
static_cast struct switch template this throw true try typedef typeid typename union unsigned
using virtual void volatile wchar_t while define defined endif ifdef ifndef elif include pragma
once undef error NULL TRUE FALSE
""".split())


def ident_set(trees: tuple[str, ...], exclude: set[str]) -> tuple[set[str], dict[str, list[str]]]:
    """All identifiers in the source files of the given trees, and where each one occurs.

    Files whose path relative to Code/ is in exclude (the files being merged) are skipped, so
    the result is the same before and after their copies were edited.
    """
    names: set[str] = set()
    where: dict[str, list[str]] = {}
    root = repo_root()
    for path in tracked_files():
        parts = split_tree(path)
        if not parts or parts[0] not in trees or parts[1] in exclude:
            continue
        if not path.lower().endswith(SOURCE_EXTENSIONS):
            continue
        file = root / path
        if not file.is_file():
            continue
        text = read_bytes(file).decode("latin-1")
        found = set(_IDENT_RE.findall(text))
        names |= found
        for n in found:
            where.setdefault(n, []).append(path)
    return names, where


def changed_lines(a: list[str], b: list[str]) -> list[str]:
    """Lines of b that are not in a (one side of a diff)."""
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    out = []
    for tag, _, _, j1, j2 in sm.get_opcodes():
        if tag in ("replace", "insert"):
            out.extend(b[j1:j2])
    return out


def find_include(name: str) -> dict[str, list[str]]:
    hits: dict[str, list[str]] = {}
    low = "/" + name.lower().replace("\\", "/")
    for path in tracked_files():
        if ("/" + path.lower()).endswith(low):
            parts = split_tree(path)
            if parts:
                hits.setdefault(parts[0], []).append(parts[1])
    return hits


def cmd_deps(args) -> int:
    rels = resolve_all(args.files)
    print("Included headers that are not in Core yet and differ between the games:")
    reported = set()
    identical = []
    for rel in rels:
        includes = []
        for tree in ("generals", "zh"):
            p = tree_path(tree, rel)
            if p.is_file():
                for line in decode(split_lines(read_bytes(p))):
                    m = _INCLUDE_RE.match(line)
                    if m and m.group(1) not in includes:
                        includes.append(m.group(1))
        for inc in includes:
            hits = find_include(inc)
            if "core" in hits or not hits:
                continue
            for target in sorted(set(hits.get("generals", []) + hits.get("zh", []))):
                if target in reported or target in rels:
                    continue
                reported.add(target)
                info = compare_pair(target)
                if info["state"] == "single":
                    where = "GeneralsMD only" if info["zh"] else "Generals only"
                    print(f"  {target}: {where}")
                elif info["state"] == "identical":
                    identical.append(target)
                else:
                    print(f"  {target}: {info['state']}, {info.get('changed', 0)} changed lines")
    if len(reported) == len(identical):
        print("  (none)")
    if identical:
        print(f"Included headers that are already identical except the copyright line: {len(identical)}")

    print("\nScanning identifiers (this reads all sources once)...")
    exclude = set(rels)
    gen_names, gen_where = ident_set(("generals", "core"), exclude)
    zh_names, zh_where = ident_set(("zh", "core"), exclude)
    for rel in rels:
        # Diff the copies as they were at the base revision, so the result does not change
        # once the copies have been merged.
        gl = base_lines(args.base, "generals", rel)
        zl = base_lines(args.base, "zh", rel)
        if gl is None or zl is None:
            continue
        for label, side, other_names, other_where in (
            ("GeneralsMD", changed_lines(gl, zl), gen_names, zh_where),
            ("Generals", changed_lines(zl, gl), zh_names, gen_where),
        ):
            missing = sorted({n for line in side for n in _IDENT_RE.findall(line.split("//")[0])
                              if n not in _CPP_WORDS and n not in other_names})
            target = "Generals" if label == "GeneralsMD" else "GeneralsMD"
            # Names that only the merged files use are defined by the merge itself. The rest are
            # declared elsewhere (a dependency to merge) or used by other files of that game (a
            # caller the other game knows under a different name).
            missing = [n for n in missing if other_where.get(n)]
            print(f"\n{rel}: names in {label}-only lines that {target} + Core lack, "
                  f"found in other {label} files:")
            if not missing:
                print("  (none)")
            for n in missing:
                files = sorted(other_where[n], key=lambda f: (not f.endswith((".h", ".inl")), f))
                shown = ", ".join(files[:3]) + (f" (+{len(files) - 3})" if len(files) > 3 else "")
                print(f"  {n}: {shown}")
    return 0


# ----------------------------------------------------------------------------------- sync

def cmd_sync(args) -> int:
    src_tree = args.source
    dst_tree = "generals" if src_tree == "zh" else "zh"
    for rel in resolve_all(args.files):
        src, dst = tree_path(src_tree, rel), tree_path(dst_tree, rel)
        if not src.is_file():
            raise UnifyError(f"{repo_rel(src_tree, rel)} does not exist")
        if not dst.is_file():
            raise UnifyError(f"{repo_rel(dst_tree, rel)} does not exist; sync only updates an existing copy")
        src_data, dst_data = read_bytes(src), read_bytes(dst)
        lines = split_lines(src_data)
        dst_lines = split_lines(dst_data)
        si, di = header_index(lines), header_index(dst_lines)
        if si is not None and di is not None:
            lines[si] = dst_lines[di]
        lines = with_eol(lines, eol_of(dst_data))
        new = b"".join(lines)
        if new == dst_data:
            print(f"{repo_rel(dst_tree, rel)}: already in sync")
            continue
        dst.write_bytes(new)
        print(f"{repo_rel(dst_tree, rel)}: updated from {repo_rel(src_tree, rel)}")
    return 0


# ---------------------------------------------------------------------------------- check

def staged_or_head_renames() -> dict[str, str]:
    """Map destination path -> status (R100, R095, A, ...) from the index, else from HEAD."""
    out = git("diff", "--cached", "-M", "--name-status")
    if not out.strip():
        out = git("show", "-M", "--name-status", "--format=", "HEAD")
    result = {}
    for line in out.splitlines():
        cols = line.split("\t")
        if len(cols) >= 2:
            result[cols[-1]] = cols[0]
    return result


# A preprocessor condition on RTS_GENERALS alone. In a file meant to move it is game identity,
# a legacy data name, a Generals data default or a save version gap; anything else is code that
# exists only until another file is unified, and that file should be unified first.
_PLAIN_GAME_GUARD_RE = re.compile(r"^\s*#\s*(if|elif)\b(?!.*RETAIL_COMPATIBLE_).*\bRTS_GENERALS\b")


def added_lines(old: list[str] | None, new: list[str]) -> list[tuple[int, str]]:
    """Lines of new (1-based) that the change from old added or replaced."""
    out = []
    matcher = difflib.SequenceMatcher(None, old or [], new, autojunk=False)
    for tag, _i1, _i2, j1, j2 in matcher.get_opcodes():
        if tag in ("replace", "insert"):
            out.extend((j + 1, new[j]) for j in range(j1, j2))
    return out


def plain_game_guards(rel: str, base: str) -> list[tuple[str, int, str]]:
    """Plain RTS_GENERALS conditions that either game copy of rel added since base."""
    found, seen = [], set()
    for tree in ("zh", "generals"):
        new, path = current_lines(tree, rel)
        if new is None:
            continue
        for lineno, text in added_lines(base_lines(base, tree, rel), new):
            # After a sync both copies hold the same line at the same place: report it once.
            if _PLAIN_GAME_GUARD_RE.match(text) and (lineno, text.strip()) not in seen:
                seen.add((lineno, text.strip()))
                found.append((path, lineno, text.strip()))
    return found


def cmd_check(args) -> int:
    failures = 0
    renames = staged_or_head_renames() if args.moved else {}
    for rel in resolve_all(args.files):
        problems = []
        if args.moved:
            if not tree_path("core", rel).is_file():
                problems.append("Core copy missing")
            for tree in ("generals", "zh"):
                if tree_path(tree, rel).exists():
                    problems.append(f"{TREE_LABELS[tree]} copy still exists")
                entry = find_cmake_entry(tree, rel)
                if entry and entry.hits and entry.state != "commented":
                    problems.append(f"{TREE_LABELS[tree]} CMake entry is {entry.state}")
            entry = find_cmake_entry("core", rel)
            if not entry or entry.state != "active":
                problems.append("Core CMake entry is " + (entry.state if entry else "missing"))
            status = renames.get(repo_rel("core", rel))
            if status != "R100":
                problems.append(f"Core file is recorded as {status or 'unchanged'}, expected a 100% rename")
        else:
            info = compare_pair(rel)
            if info["state"] == "single":
                problems.append("exists in one game only")
            elif info["state"] != "identical":
                problems.append(f"copies differ ({info['state']}, {info.get('changed', 0)} lines)")
        if problems:
            failures += 1
            print(f"FAIL {rel}: " + "; ".join(problems))
        else:
            print(f"ok   {rel}")
        if not args.moved:
            for path, lineno, text in plain_game_guards(rel, args.base):
                print(f"warn {path}:{lineno}: added '{text}' - fine for game identity, legacy data names, "
                      "Generals data defaults and save version gaps; otherwise it is temporary code, so "
                      "unify the file it waits for first")
    return 1 if failures else 0


# ------------------------------------------------------------------------------ inherited

def base_lines(rev: str, tree: str, rel: str) -> list[str] | None:
    if not git("ls-tree", "--name-only", rev, "--", repo_rel(tree, rel)).strip():
        return None
    data = git_bytes("show", f"{rev}:{repo_rel(tree, rel)}")
    return decode(normalize_header(split_lines(data)))


def git_bytes(*args: str) -> bytes:
    proc = subprocess.run(["git", *args], cwd=repo_root(), capture_output=True)
    if proc.returncode != 0:
        raise UnifyError(proc.stderr.decode("utf-8", errors="replace"))
    return proc.stdout


def current_lines(tree: str, rel: str) -> tuple[list[str] | None, str]:
    for t in (tree, "core"):
        p = tree_path(t, rel)
        if p.is_file():
            return decode(normalize_header(split_lines(read_bytes(p)))), repo_rel(t, rel)
    return None, ""


INHERITED_OTHER = {"generals": "Zero Hour", "zh": "Generals"}

# git's default funcname rule: a line that starts with a letter, '_' or '$'.
_FUNCNAME_RE = re.compile(r"^[A-Za-z_$]")
_ACCESS_RE = re.compile(r"^(public|protected|private)\s*:")


def enclosing_name(lines: list[str], lineno: int) -> str:
    """The nearest line at or above lineno (1-based) that names a function, class or block."""
    for i in range(min(lineno, len(lines)) - 1, -1, -1):
        text = lines[i].rstrip()
        if _FUNCNAME_RE.match(text) and not text.endswith(";") and not _ACCESS_RE.match(text):
            return text if len(text) <= 70 else text[:67] + "..."
    return "(file scope)"


def inventory_hunks(old: list[str], new: list[str], game: str, retail: bool, context: int) -> list[dict]:
    a = ppresolve.resolve_with_lines(old, game, retail)
    b = ppresolve.resolve_with_lines(new, game, retail)
    at, bt = [t for _, t in a], [t for _, t in b]
    hunks = []
    matcher = difflib.SequenceMatcher(None, at, bt, autojunk=False)
    for group in matcher.get_grouped_opcodes(context):
        removed, added = [], []
        first_new = None
        for tag, i1, i2, j1, j2 in group:
            if tag == "equal":
                continue
            removed.extend(at[i1:i2])
            added.extend(bt[j1:j2])
            if first_new is None:
                if j1 < len(b):
                    first_new = b[j1][0]
                else:
                    first_new = b[-1][0] if b else 1
        hunks.append({"key": (tuple(removed), tuple(added)), "line": first_new,
                      "plus": len(added), "minus": len(removed)})
    return hunks


def list_inherited(args, files: list[str], games: tuple, retails: tuple) -> int:
    for game in games:
        prefix = "G" if game == "generals" else "Z"
        print(f"== {TREE_LABELS[game]} inherited from {INHERITED_OTHER[game]} (base {args.base})")
        counts: dict[str, int] = {}
        n = 0
        for rel in files:
            old = base_lines(args.base, game, rel)
            if old is None:
                old = base_lines(args.base, "core", rel)
            new, new_path = current_lines(game, rel)
            if new is None:
                print(f"   {rel}: no current copy")
                continue
            merged: dict[tuple, dict] = {}
            for retail in retails:
                seen: dict[tuple, int] = {}
                for h in inventory_hunks(old or [], new, game, retail, args.context):
                    # Identical hunks (the same check added to several functions) stay apart.
                    nth = seen[h["key"]] = seen.get(h["key"], 0) + 1
                    entry = merged.setdefault((h["key"], nth), dict(h, settings=[]))
                    entry["settings"].append(retail)
            for h in sorted(merged.values(), key=lambda x: x["line"]):
                n += 1
                if len(retails) == 1:
                    setting = "retail compatible" if retails[0] else "retail compatibility off"
                elif len(h["settings"]) == 2:
                    setting = "both"
                else:
                    setting = "retail on only" if h["settings"][0] else "off only"
                counts[setting] = counts.get(setting, 0) + 1
                where = enclosing_name(new, h["line"])
                print(f"{prefix}{n:<4} {new_path}:{h['line']}  +{h['plus']} -{h['minus']}  "
                      f"[{setting}]  {where}")
        if n == 0:
            print("   no change")
        else:
            detail = ", ".join(f"{v} {k}" for k, v in counts.items())
            print(f"   {n} hunks ({detail})")
        print()
    return 0


def cmd_inherited(args) -> int:
    games = ("generals", "zh") if args.game == "both" else (args.game,)
    retails = (True, False) if args.retail == "both" else (args.retail == "on",)
    other = INHERITED_OTHER
    if args.list:
        return list_inherited(args, resolve_all(args.files), games, retails)
    for rel in resolve_all(args.files):
        for game in games:
            old = base_lines(args.base, game, rel)
            if old is None:
                old = base_lines(args.base, "core", rel)
            new, new_path = current_lines(game, rel)
            if new is None:
                print(f"== {rel}: no current copy for {TREE_LABELS[game]}")
                continue
            for retail in retails:
                setting = "retail compatible" if retail else "retail compatibility off"
                a = ppresolve.resolve(old or [], game, retail)
                b = ppresolve.resolve(new, game, retail)
                title = (f"== {TREE_LABELS[game]} inherited from {other[game]} in {rel} "
                         f"({setting}, base {args.base})")
                diff = list(difflib.unified_diff(a, b, f"{args.base}:{repo_rel(game, rel)}", new_path,
                                                 n=args.context, lineterm=""))
                print(title)
                if not diff:
                    print("   no change")
                for line in diff:
                    print(line)
                print()
    return 0


# -------------------------------------------------------------------------------- touched

def _is_name_line(text: str) -> bool:
    return bool(_FUNCNAME_RE.match(text)) and not text.endswith(";") and not _ACCESS_RE.match(text)


def top_level_blocks(lines: list[str]) -> list[tuple[str, int, int]]:
    """Top-level definitions as (header, first, last), 0-based and inclusive.

    A block starts at a line git's funcname rule takes for a name (function, class, struct, enum
    or table at column 0) and ends at the next line that starts with '}', if a line starting
    with '{' (or the header itself ending in '{') comes before the next such name line.
    """
    blocks = []
    i, n = 0, len(lines)
    while i < n:
        text = lines[i].rstrip()
        if _is_name_line(text):
            j = i if text.endswith("{") else i + 1
            while j < n and j != i and not lines[j].startswith("{") and not _FUNCNAME_RE.match(lines[j]):
                j += 1
            if j < n and (j == i or lines[j].startswith("{")):
                k = j + 1
                while k < n and not lines[k].startswith("}"):
                    k += 1
                if k < n:
                    blocks.append((" ".join(text.split()), i, k))
                    i = k + 1
                    continue
        i += 1
    return blocks


def touched_lines(old: list[str] | None, new: list[str]) -> set[int]:
    """0-based lines of new that the change from old added or replaced, or next to which it deleted."""
    out = set()
    matcher = difflib.SequenceMatcher(None, old or [], new, autojunk=False)
    for tag, _i1, _i2, j1, j2 in matcher.get_opcodes():
        if tag in ("replace", "insert"):
            out.update(range(j1, j2))
        elif tag == "delete" and new:
            out.add(min(max(j1 - 1, 0), len(new) - 1))
    return out


def cmd_touched(args) -> int:
    for rel in resolve_all(args.files):
        if not (tree_path("generals", rel).is_file() and tree_path("zh", rel).is_file()):
            print(f"{rel}: not in both games, nothing to compare")
            continue
        current = dict(zip(("generals", "zh"), pair_lines(rel)))
        blocks = {tree: top_level_blocks(lines) for tree, lines in current.items()}
        touched: list[str] = []
        outside = 0
        for tree, lines in current.items():
            for lineno in sorted(touched_lines(base_lines(args.base, tree, rel), lines)):
                hit = next((h for h, s, e in blocks[tree] if s <= lineno <= e), None)
                if hit is None:
                    outside += 1
                elif hit not in touched:
                    touched.append(hit)
        print(rel)
        if not touched and not outside:
            print(f"   no change since {args.base}")
            continue
        same = 0
        for header in touched:
            texts = {}
            for tree, lines in current.items():
                found = [(s, e) for h, s, e in blocks[tree] if h == header]
                texts[tree] = [lines[s:e + 1] for s, e in found]
            label = header if len(header) <= 90 else header[:87] + "..."
            if not texts["generals"] or not texts["zh"]:
                only = TREE_LABELS["generals" if texts["generals"] else "zh"]
                print(f"   only in {only:<10} {label}")
            elif texts["generals"] == texts["zh"]:
                same += 1
                print(f"   same               {label}")
            else:
                changed = sum(count_changed(g, z) for g, z in zip(texts["generals"], texts["zh"]))
                print(f"   differs            {label}  ({changed} lines)")
        if outside:
            print(f"   {outside} touched lines outside any block (includes, declarations, file scope)")
        print(f"   {len(touched)} touched blocks, {same} the same in both games")
    return 0


# ----------------------------------------------------------------------------------- move

class MovePlan:
    def __init__(self, rel: str):
        self.rel = rel
        self.games = [t for t in ("zh", "generals") if tree_path(t, rel).is_file()]
        self.source = self.games[0] if self.games else None
        self.variant = ""
        self.edits: list[tuple[Path, int, str]] = []   # (cmake, line index, 'comment'|'uncomment')
        self.notes: list[str] = []


def plan_move(rel: str) -> MovePlan:
    plan = MovePlan(rel)
    root = repo_root()
    if not plan.games:
        raise UnifyError(f"{rel}: no game copy exists")
    if tree_path("core", rel).exists():
        raise UnifyError(f"{rel}: Core/{rel} already exists")
    if len(plan.games) == 2:
        info = compare_pair(rel)
        if info["state"] != "identical":
            raise UnifyError(f"{rel}: the game copies are not identical except the copyright line "
                             f"({info['state']}); merge them first")
    for tree in plan.games:
        entry = find_cmake_entry(tree, rel)
        if entry is None or not entry.hits:
            hint = f" ({entry.describe(root)})" if entry else ""
            plan.notes.append(f"{TREE_LABELS[tree]}: no CMake entry found, nothing to comment out{hint}")
            continue
        if len(entry.hits) > 1:
            raise UnifyError(f"{rel}: {entry.describe(root)}")
        idx, state = entry.hits[0]
        if state == "active":
            plan.edits.append((entry.cmake, idx, "comment"))
        else:
            plan.notes.append(f"{TREE_LABELS[tree]}: CMake entry already commented out")
        for i in entry.mentions:
            plan.notes.append(f"{entry.cmake.relative_to(root).as_posix()}:{i + 1} also mentions the "
                              "path and is not changed; check it by hand")
    core = find_cmake_entry("core", rel)
    if core is None or not core.hits:
        where = core.cmake.relative_to(root).as_posix() if core else "the Core CMakeLists.txt"
        case = ""
        if core and core.case_hits:
            case = f"; an entry differs in letter case: {core.describe(root)}"
        raise UnifyError(f"{rel}: no '#' entry for it in {where}{case}. Add one in sorted position "
                         "(commented out), then run move again")
    if len(core.hits) > 1:
        raise UnifyError(f"{rel}: {core.describe(root)}")
    idx, state = core.hits[0]
    if state != "commented":
        raise UnifyError(f"{rel}: Core CMake entry is already active")
    plan.edits.append((core.cmake, idx, "uncomment"))
    for i in core.mentions:
        plan.notes.append(f"{core.cmake.relative_to(root).as_posix()}:{i + 1} also mentions the path "
                          "and is not changed; check it by hand (e.g. precompiled headers, include dirs)")
    plan.variant, warning = move_variant(find_cmake_entry(plan.source, rel), rel, len(plan.games) == 2)
    if warning:
        plan.notes.append("log: " + warning)
    plan.notes.extend("hazard: " + h for h in include_hazards(rel))
    return plan


def log_line(plan: MovePlan) -> str:
    game = "Game.ZEROHOUR" if plan.source == "zh" else "Game.GENERALS"
    return f'    #{plan.variant}({game}, "{plan.rel}", Game.CORE, "{plan.rel}")'


def append_log(lines_to_add: list[str]) -> None:
    path = repo_root() / MOVE_SCRIPT
    data = read_bytes(path)
    eol = eol_of(data)
    lines = split_lines(data)
    in_main = False
    insert_at = None
    for i, line in enumerate(lines):
        text = line.rstrip(b"\r\n")
        if text.startswith(b"def main("):
            in_main = True
        elif in_main and re.match(rb"^    return\s*$", text):
            insert_at = i
            break
    if insert_at is None:
        raise UnifyError(f"cannot find the return statement of main() in {MOVE_SCRIPT}")
    block = [x.encode() + eol for x in lines_to_add] + [eol]
    lines[insert_at:insert_at] = block
    path.write_bytes(b"".join(lines))


def cmd_move(args) -> int:
    root = repo_root()
    plans = [plan_move(rel) for rel in resolve_all(args.files)]
    for plan in plans:
        print(f"{plan.rel}: {plan.variant} from {TREE_LABELS[plan.source]}")
        for cmake, idx, action in plan.edits:
            print(f"  {action} line {idx + 1} of {cmake.relative_to(root).as_posix()}")
        for tree in plan.games:
            verb = "rename to Core" if tree == plan.source else "delete"
            print(f"  {verb}: {repo_rel(tree, plan.rel)}")
        for note in plan.notes:
            print(f"  note: {note}")
    if args.dry_run:
        print("\ndry run: nothing changed")
        return 0

    # All checks passed; apply the CMake edits first, grouped per file.
    by_file: dict[Path, list[tuple[int, str]]] = {}
    for plan in plans:
        for cmake, idx, action in plan.edits:
            by_file.setdefault(cmake, []).append((idx, action))
    for cmake, edits in by_file.items():
        lines = split_lines(read_bytes(cmake))
        for idx, action in edits:
            lines[idx] = comment_line(lines[idx]) if action == "comment" else uncomment_line(lines[idx])
        cmake.write_bytes(b"".join(lines))
    git("add", "--", *[str(p) for p in by_file])

    for plan in plans:
        target = tree_path("core", plan.rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        git("mv", repo_rel(plan.source, plan.rel), repo_rel("core", plan.rel))
        for tree in plan.games:
            if tree != plan.source:
                git("rm", "-q", repo_rel(tree, plan.rel))

    append_log([log_line(p) for p in plans])
    git("add", "--", MOVE_SCRIPT)
    print(f"\nmoved {len(plans)} file(s), logged the calls in {MOVE_SCRIPT}")
    print("next: fix any hazards listed above, then 'unify.py check --moved' and build")
    return 0


# ----------------------------------------------------------------------------------- uses

_TYPE_PREFIX = r"^\s*(?:(?:virtual|static|inline|extern|const|friend)\s+)*[A-Za-z_][\w:<>,]*[\s\*&]+[\s\*&\w:<>,]*?"
_NOT_A_TYPE = {"return", "if", "else", "while", "for", "switch", "delete", "new", "case", "throw", "do"}


def use_area(rel: str) -> str:
    """Where a Code/ or Core relative path sits: game code, a library or a tool."""
    parts = rel.split("/")
    if parts[0] in ("GameEngine", "GameEngineDevice", "Main"):
        return "game code"
    if parts[0] == "Libraries":
        rest = [p for p in parts[1:-1] if p not in ("Source", "Include", "WWVegas")]
        return "library " + (rest[0] if rest else "?")
    if parts[0] == "Tools" and len(parts) > 2:
        return "tool " + parts[1]
    return parts[0] if len(parts) > 1 else "other"


def use_kind(text: str, name: str) -> str:
    n = re.escape(name)
    if re.match(r"^\s*#\s*define\s+" + n + r"\b", text):
        return "def"
    if re.match(r"^\s*(?:typedef\s+)?(?:class|struct|enum|union)\s+(?:\w+\s+)?" + n + r"\b", text):
        return "def"
    if re.match(r"^\s*" + n + r"\s*(?:=[^=]|,|$)", text):
        return "def"  # enum value
    m = re.match(_TYPE_PREFIX + r"(?:\w+::)*" + n + r"\s*\(", text)
    if m and text.split()[0] not in _NOT_A_TYPE and "=" not in text[:m.end()] and "." not in text[:m.end()] \
            and "->" not in text[:m.end()]:
        return "decl" if text.rstrip().endswith(";") else "def"
    return "use"


def grep_word(name: str, trees: set[str]) -> list[tuple[str, int, str]]:
    """(repo path, line number, text) of every source line in trees that contains name as a word."""
    proc = subprocess.run(["git", "grep", "-n", "-w", "-I", "--full-name", "-F", "-e", name, "--",
                           *(TREES[t] for t in sorted(trees))], cwd=repo_root(), capture_output=True)
    if proc.returncode not in (0, 1):
        raise UnifyError(proc.stderr.decode("utf-8", errors="replace"))
    hits = []
    for raw in proc.stdout.decode("latin-1").splitlines():
        path, _, rest = raw.partition(":")
        num, _, text = rest.partition(":")
        if path.lower().endswith(SOURCE_EXTENSIONS) and num.isdigit():
            hits.append((path, int(num), text))
    return hits


def cmd_uses(args) -> int:
    trees = {"generals", "zh", "core"} if args.game == "both" else {args.game, "core"}
    for name in args.names:
        groups: dict[tuple[str, str], list[str]] = {}
        for path, num, text in grep_word(name, trees):
            tree, rel = split_tree(path)
            kind = use_kind(text, name)
            shown = text.strip()
            if len(shown) > 100:
                shown = shown[:97] + "..."
            groups.setdefault((tree, use_area(rel)), []).append(f"{path}:{num}  [{kind}]  {shown}")
        print(f"== {name}")
        if not groups:
            print("   not found")
        for tree in ("generals", "zh", "core"):
            for (t, area), hits in sorted(groups.items()):
                if t != tree:
                    continue
                print(f"   {TREE_LABELS[tree]} {area}: {len(hits)}")
                for hit in hits[:args.max]:
                    print(f"      {hit}")
                if len(hits) > args.max:
                    print(f"      ... {len(hits) - args.max} more")
        print()
    return 0


# ----------------------------------------------------------------------------------- main

def main() -> int:
    setup_console()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("status", help="where each file stands")
    p.add_argument("files", nargs="+")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("diff", help="Generals vs GeneralsMD diff, copyright line ignored")
    p.add_argument("files", nargs="+")
    p.add_argument("-U", "--context", type=int, default=3)
    p.set_defaults(func=cmd_diff)

    p = sub.add_parser("deps", help="dependency candidates")
    p.add_argument("files", nargs="+")
    p.add_argument("--base", default="HEAD", help="revision before the merge (default HEAD)")
    p.set_defaults(func=cmd_deps)

    p = sub.add_parser("sync", help="copy one game's merged copy over the other's")
    p.add_argument("files", nargs="+")
    p.add_argument("--from", dest="source", choices=("zh", "generals"), required=True)
    p.set_defaults(func=cmd_sync)

    p = sub.add_parser("check", help="merge or move invariants")
    p.add_argument("files", nargs="+")
    p.add_argument("--moved", action="store_true", help="check the state after a move")
    p.add_argument("--base", default="HEAD",
                   help="revision before the merge, for the plain RTS_GENERALS warning (default HEAD)")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("touched", help="blocks the merge touched and whether both games now match")
    p.add_argument("files", nargs="+")
    p.add_argument("--base", default="HEAD", help="revision before the merge (default HEAD)")
    p.set_defaults(func=cmd_touched)

    p = sub.add_parser("inherited", help="what each game inherited from the other side")
    p.add_argument("files", nargs="+")
    p.add_argument("--base", default="HEAD", help="revision before the merge (default HEAD)")
    p.add_argument("--retail", choices=("on", "off", "both"), default="both")
    p.add_argument("--game", choices=("generals", "zh", "both"), default="both")
    p.add_argument("-U", "--context", type=int, default=3)
    p.add_argument("--list", action="store_true",
                   help="list the hunks (id, file:line, function, size, setting) instead of the diff")
    p.set_defaults(func=cmd_inherited)

    p = sub.add_parser("uses", help="where names are defined and used, by game, library and tool")
    p.add_argument("names", nargs="+")
    p.add_argument("--game", choices=("generals", "zh", "both"), default="both")
    p.add_argument("--max", type=int, default=40, help="hits shown per group (default 40)")
    p.set_defaults(func=cmd_uses)

    p = sub.add_parser("move", help="move merged files to Core")
    p.add_argument("files", nargs="+")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(func=cmd_move)

    args = parser.parse_args()
    try:
        return args.func(args)
    except UnifyError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
