#!/usr/bin/env python3
"""Build and replay verification for unify merges. Windows only.

Run from anywhere inside a GeneralsGameCode checkout or worktree:

  verify.py discover                                 show the toolchains and games found
  verify.py configure --toolchain vc6|win32          configure the own build tree
  verify.py objects   <files...> --toolchain ...     compile only the objects of these sources
  verify.py build     --toolchain ... [--clean-first]  build both games with tools and extras
  verify.py replays   --game generals|zh [--jobs n]  run the retail replay check (VC6 build)

configure, objects and build take --retail off to build with every RETAIL_COMPATIBLE_* macro
set to 0 (RTS_BUILD_OPTION_RETAIL_COMPATIBLE_GAME=OFF), in a tree of its own.

Build trees are build/unify-vc6 (Ninja, Release) and build/unify-win32 (Ninja Multi-Config,
Release) inside the checkout, and build/unify-<toolchain>-retailoff for --retail off. Every
machine-specific location is discovered and can be overridden with a flag or environment
variable:

  --vc6-dir / VC6_DIR            VC6 root holding VC98 and Common (e.g. a VC6SP6 folder)
  --cmake / UNIFY_CMAKE          cmake.exe (3.28 or newer)
  --generals-dir / GENERALS_DIR  Generals 1.08 install folder
  --zerohour-dir / ZEROHOUR_DIR  Zero Hour 1.04 install folder
  --build-root / UNIFY_BUILD_ROOT  folder for the build trees, for checkouts whose path is
                                 too long for VC6 (object paths must stay below 260 characters)
"""

from __future__ import annotations

import argparse
import ctypes
import glob
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True  # keep the skill folder free of __pycache__
sys.path.insert(0, str(Path(__file__).resolve().parent))

from unifylib import UnifyError, find_cmake_entry, repo_root, resolve, setup_console  # noqa: E402

if sys.platform == "win32":
    import winreg
else:
    winreg = None

GAMES = {
    "generals": {
        "label": "Generals",
        "registry": r"SOFTWARE\Electronic Arts\EA Games\Generals",
        "leaf": "Command and Conquer Generals Data",
        "exe": "Generals/generalsv.exe",
        "replays": "GeneralsReplays/Generals/1.08",
        "env": "GENERALS_DIR",
        "flag": "generals_dir",
    },
    "zh": {
        "label": "Zero Hour",
        "registry": r"SOFTWARE\Electronic Arts\EA Games\Command and Conquer Generals Zero Hour",
        "leaf": "Command and Conquer Generals Zero Hour Data",
        "exe": "GeneralsMD/generalszh.exe",
        "replays": "GeneralsReplays/GeneralsZH/1.04",
        "env": "ZEROHOUR_DIR",
        "flag": "zerohour_dir",
    },
}

BUILD_OPTIONS = [
    "-DRTS_BUILD_GENERALS=ON", "-DRTS_BUILD_ZEROHOUR=ON",
    "-DRTS_BUILD_CORE_TOOLS=ON", "-DRTS_BUILD_GENERALS_TOOLS=ON", "-DRTS_BUILD_ZEROHOUR_TOOLS=ON",
    "-DRTS_BUILD_CORE_EXTRAS=ON", "-DRTS_BUILD_GENERALS_EXTRAS=ON", "-DRTS_BUILD_ZEROHOUR_EXTRAS=ON",
]

# The fix that lets -replay take an absolute path with wildcards.
REPLAY_FIX_FILE = "Core/GameEngine/Source/Common/ReplaySimulation.cpp"
REPLAY_FIX_MARK = "isAbsolutePath(filename->str())"
# Worker processes of -jobs only keep the working directory with "bugfix(replaysimulation): Keep
# the working directory in replay simulation worker processes"; without it they fail at startup.
WORKER_FIX_MARK = "-useCwd -replay"


# ------------------------------------------------------------------------------ discovery

def reg_value(path: str, name: str) -> str | None:
    if winreg is None:
        return None
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for view in (winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
            try:
                with winreg.OpenKey(hive, path, 0, winreg.KEY_READ | view) as key:
                    value, _ = winreg.QueryValueEx(key, name)
                    if value:
                        return str(value)
            except OSError:
                continue
    return None


def program_files_x86() -> Path:
    return Path(os.environ.get("ProgramFiles(x86)", os.environ.get("ProgramFiles", r"C:\Program Files")))


def find_vc6(override: str | None) -> Path:
    candidates: list[Path] = []
    for value in (override, os.environ.get("VC6_DIR")):
        if value:
            candidates.append(Path(value))
    msvc = os.environ.get("MSVCDir")
    if msvc:
        candidates.append(Path(msvc).parent)
    product = reg_value(r"SOFTWARE\Microsoft\VisualStudio\6.0\Setup\Microsoft Visual C++", "ProductDir")
    if product:
        candidates.append(Path(product).parent)
    candidates.append(Path(r"C:\VC6\VC6SP6"))  # layout used by the CI workflow
    pf = program_files_x86()
    candidates.append(pf / "Microsoft Visual Studio")
    # Several VC6 copies side by side: prefer the highest service pack (e.g. VC6SP6).
    def service_pack(path: str) -> int:
        m = re.search(r"SP(\d+)", Path(path).name.upper())
        return int(m.group(1)) if m else -1
    installs = sorted(glob.glob(str(pf / "Microsoft Visual Studio 6.0" / "*")), key=service_pack, reverse=True)
    candidates.extend(Path(p) for p in installs)
    candidates.append(pf / "Microsoft Visual Studio 6.0")
    for c in candidates:
        if (c / "VC98" / "Bin" / "CL.EXE").is_file():
            return c
    raise UnifyError("VC6 not found. Pass --vc6-dir or set VC6_DIR to the folder that holds VC98 and Common")


def cmake_version(exe: Path) -> tuple[int, ...]:
    try:
        out = subprocess.run([str(exe), "--version"], capture_output=True, text=True).stdout
    except OSError:
        return ()
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", out)
    return tuple(int(x) for x in m.groups()) if m else ()


def find_vs() -> Path | None:
    vswhere = program_files_x86() / "Microsoft Visual Studio" / "Installer" / "vswhere.exe"
    if not vswhere.is_file():
        return None
    out = subprocess.run([str(vswhere), "-latest", "-products", "*", "-requires",
                          "Microsoft.VisualStudio.Component.VC.Tools.x86.x64", "-property",
                          "installationPath"], capture_output=True, text=True).stdout.strip()
    return Path(out) if out else None


def find_cmake(override: str | None) -> Path:
    found: list[Path] = []
    for value in (override, os.environ.get("UNIFY_CMAKE")):
        if value:
            return Path(value)
    on_path = shutil.which("cmake")
    if on_path:
        found.append(Path(on_path))
    for pattern in (r"CMake\bin\cmake.exe", r"cmake\*\bin\cmake.exe"):
        for root in {os.environ.get("ProgramFiles", ""), str(program_files_x86())}:
            if root:
                found.extend(Path(p) for p in glob.glob(os.path.join(root, pattern)))
    vs = find_vs()
    if vs:
        found.append(vs / r"Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin\cmake.exe")
    best = None
    for exe in found:
        version = cmake_version(exe)
        if version >= (3, 28, 0) and (best is None or version > best[0]):
            best = (version, exe)
    if best is None:
        raise UnifyError("CMake 3.28 or newer not found. Pass --cmake or set UNIFY_CMAKE")
    return best[1]


def find_ninja() -> Path:
    exe = shutil.which("ninja")
    if exe:
        return Path(exe)
    vs = find_vs()
    if vs:
        bundled = vs / r"Common7\IDE\CommonExtensions\Microsoft\CMake\Ninja\ninja.exe"
        if bundled.is_file():
            return bundled
    raise UnifyError("Ninja not found on PATH")


def find_game(game: str, override: str | None) -> Path:
    info = GAMES[game]
    for value in (override, os.environ.get(info["env"])):
        if value:
            return Path(value)
    path = reg_value(info["registry"], "InstallPath")
    if path and Path(path).is_dir():
        return Path(path)
    flag = "--" + info["flag"].replace("_", "-")
    raise UnifyError(f"{info['label']} install not found. Pass {flag} or set {info['env']}")


def documents_dir() -> Path:
    if sys.platform == "win32":
        # FOLDERID_Documents, follows a redirected Documents folder.
        class GUID(ctypes.Structure):
            _fields_ = [("d1", ctypes.c_ulong), ("d2", ctypes.c_ushort), ("d3", ctypes.c_ushort),
                        ("d4", ctypes.c_ubyte * 8)]
        guid = GUID(0xFDD39AD0, 0x238F, 0x46AF, (ctypes.c_ubyte * 8)(0xAD, 0xB4, 0x6C, 0x85, 0x48, 0x03, 0x69, 0xC7))
        ptr = ctypes.c_wchar_p()
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(ptr)) == 0:
            path = ptr.value
            ctypes.windll.ole32.CoTaskMemFree(ptr)
            return Path(path)
    return Path.home() / "Documents"


def user_data_dir(game: str) -> Path:
    info = GAMES[game]
    leaf = reg_value(info["registry"], "UserDataLeafName") or info["leaf"]
    return documents_dir() / leaf


# ---------------------------------------------------------------------------- environment

def vc6_env(vc6: Path) -> dict[str, str]:
    env = dict(os.environ)
    msvc, common = vc6 / "VC98", vc6 / "Common"
    msdev = common / "msdev98"
    env.update({"MSVCDir": str(msvc), "MSDevDir": str(msdev), "VSCommonDir": str(common), "VcOsDir": "WINNT"})
    env["PATH"] = os.pathsep.join([str(msdev / "BIN"), str(msvc / "BIN"), str(common / "TOOLS" / "WINNT"),
                                   str(common / "TOOLS"), env.get("PATH", "")])
    env["INCLUDE"] = os.pathsep.join([str(msvc / "ATL" / "INCLUDE"), str(msvc / "INCLUDE"),
                                      str(msvc / "MFC" / "INCLUDE")])
    env["LIB"] = os.pathsep.join([str(msvc / "LIB"), str(msvc / "MFC" / "LIB")])
    return env


def vs_env() -> dict[str, str]:
    vs = find_vs()
    if vs is None:
        raise UnifyError("Visual Studio with the C++ x86 tools not found (vswhere)")
    vcvars = vs / r"VC\Auxiliary\Build\vcvarsall.bat"
    out = subprocess.run(f'"{vcvars}" x86 >nul && set', shell=True, capture_output=True, text=True,
                         errors="replace").stdout
    env = {}
    for line in out.splitlines():
        if "=" in line:
            k, _, v = line.partition("=")
            env[k] = v
    if "VCToolsInstallDir" not in env:
        raise UnifyError(f"running {vcvars} x86 failed")
    return env


BUILD_ROOT: Path | None = None
BASE_MODE = False  # building a base revision in its own worktree (replays --rev)
RETAIL_OFF = False  # every RETAIL_COMPATIBLE_* macro 0 (--retail off), in its own tree


def build_root() -> Path:
    return BUILD_ROOT or repo_root() / "build"


def build_dir(toolchain: str) -> Path:
    name = f"unify-base-{toolchain}" if BASE_MODE else f"unify-{toolchain}"
    return build_root() / (name + "-retailoff" if RETAIL_OFF else name)


def source_dir() -> Path:
    """The tree that is built: the checkout, or the base worktree for replays --rev."""
    return build_root() / "unify-base-src" if BASE_MODE else repo_root()


def toolchain_env(args) -> dict[str, str]:
    if args.toolchain == "vc6":
        # VC6 fails with C1083 "Cannot open compiler generated file" once an object path
        # reaches MAX_PATH; the deepest object paths add about 120 characters to the tree.
        if len(str(build_dir("vc6"))) > 130:
            print(f"warning: {build_dir('vc6')} is long; if VC6 reports C1083, pass a shorter "
                  "--build-root (or set UNIFY_BUILD_ROOT)")
        return vc6_env(find_vc6(args.vc6_dir))
    return vs_env()


def run_logged(cmd: list[str], env: dict[str, str], log: Path, cwd: Path | None = None) -> int:
    log.parent.mkdir(parents=True, exist_ok=True)
    print("running: " + " ".join(f'"{c}"' if " " in c else c for c in cmd))
    print(f"log: {log}")
    with open(log, "w", encoding="utf-8", errors="replace") as f:
        proc = subprocess.Popen(cmd, env=env, cwd=cwd or source_dir(), stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, errors="replace")
        assert proc.stdout
        for line in proc.stdout:
            f.write(line)
            if re.search(r"\berror\b|FAILED|fatal", line, re.I):
                print(line.rstrip())
        return proc.wait()


# ------------------------------------------------------------------------------- commands

def cmd_discover(args) -> int:
    def show(label, fn):
        try:
            print(f"{label:<22} {fn()}")
        except UnifyError as e:
            print(f"{label:<22} NOT FOUND: {e}")
    print(f"{'repository':<22} {repo_root()}")
    show("VC6", lambda: find_vc6(args.vc6_dir))
    show("Visual Studio", lambda: find_vs() or "NOT FOUND")
    show("CMake", lambda: find_cmake(args.cmake))
    show("Ninja", find_ninja)
    show("Generals install", lambda: find_game("generals", args.generals_dir))
    show("Zero Hour install", lambda: find_game("zh", args.zerohour_dir))
    show("Generals user data", lambda: user_data_dir("generals"))
    show("Zero Hour user data", lambda: user_data_dir("zh"))
    fix = (repo_root() / REPLAY_FIX_FILE).read_text(errors="replace")
    print(f"{'replay path fix':<22} {'present' if REPLAY_FIX_MARK in fix else 'MISSING'}")
    return 0


def cmd_configure(args) -> int:
    cmake = find_cmake(args.cmake)
    env = toolchain_env(args)
    preset = "vc6" if args.toolchain == "vc6" else "win32"
    cmd = [str(cmake), "--preset", preset, "-S", str(source_dir()), "-B", str(build_dir(args.toolchain)),
           f"-DCMAKE_MAKE_PROGRAM={find_ninja()}", *BUILD_OPTIONS]
    if RETAIL_OFF:
        cmd.append("-DRTS_BUILD_OPTION_RETAIL_COMPATIBLE_GAME=OFF")
    if args.toolchain == "vc6":
        cl = str(find_vc6(args.vc6_dir) / "VC98" / "Bin" / "CL.EXE")
        cmd += [f"-DCMAKE_C_COMPILER={cl}", f"-DCMAKE_CXX_COMPILER={cl}"]
    rc = run_logged(cmd, env, build_dir(args.toolchain) / "unify-configure.log")
    print("configure " + ("ok" if rc == 0 else f"FAILED ({rc})"))
    return rc


def ensure_configured(args) -> None:
    if not (build_dir(args.toolchain) / "CMakeCache.txt").is_file():
        rc = cmd_configure(args)
        if rc:
            raise UnifyError("configure failed")


def cmd_build(args) -> int:
    ensure_configured(args)
    cmake = find_cmake(args.cmake)
    cmd = [str(cmake), "--build", str(build_dir(args.toolchain))]
    if args.toolchain == "win32":
        cmd += ["--config", "Release"]
    if args.clean_first:
        cmd.append("--clean-first")
    start = time.time()
    rc = run_logged(cmd, toolchain_env(args), build_dir(args.toolchain) / "unify-build.log")
    print(f"build {args.toolchain} " + ("ok" if rc == 0 else f"FAILED ({rc})") + f" in {int(time.time() - start)} s")
    return rc


def cmd_objects(args) -> int:
    ensure_configured(args)
    bdir = build_dir(args.toolchain)
    ninja = find_ninja()
    # Ninja Multi-Config (win32) keeps each configuration in its own file; build.ninja holds Debug only.
    ninja_cmd = [str(ninja), "-C", str(bdir)] + (["-f", "build-Release.ninja"] if args.toolchain == "win32" else [])
    targets = subprocess.run([*ninja_cmd, "-t", "targets", "all"], capture_output=True,
                             text=True, errors="replace").stdout.splitlines()
    wanted = []
    for spec in args.files:
        rel = resolve(spec)
        if not rel.lower().endswith((".cpp", ".c")):
            continue
        # Objects are named after the path as the CMakeLists lists it, e.g.
        # .../g_gameengine.dir/Source/Common/Thing/ThingTemplate.cpp.obj
        entry = None
        for tree in ("core", "zh", "generals"):
            found = find_cmake_entry(tree, rel)
            if found and found.hits:
                entry = found.entry
                break
        suffix = "/" + (entry or rel.rsplit("/", 1)[-1]).lower() + ".obj"
        for line in targets:
            target = line.split(":")[0].strip()
            low = target.replace("\\", "/").lower()
            if low.endswith(suffix) and (args.toolchain == "vc6" or "/release/" in low):
                wanted.append(target)
    if not wanted:
        print("no object targets found for the given sources (headers are compiled through their users)")
        return 0
    print("objects:\n  " + "\n  ".join(wanted))
    cmd = [*ninja_cmd, *wanted]
    return run_logged(cmd, toolchain_env(args), bdir / "unify-objects.log")


def replays_root(game: str) -> Path:
    """Replay folder of the checkout, or of the main checkout when this worktree lacks the submodule."""
    sub = GAMES[game]["replays"]
    here = repo_root() / sub
    if any(here.glob("Replays/*.rep")):
        return here
    common = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=repo_root(),
                            capture_output=True, text=True).stdout.strip()
    if common:
        main = Path(common).parent / sub
        if any(main.glob("Replays/*.rep")):
            return main
    raise UnifyError(f"no replays in {here}; run 'git submodule update --init GeneralsReplays'")


def prepare_base(args) -> None:
    """Check out args.rev in a worktree of its own and build it with VC6 in its own tree."""
    global BASE_MODE
    rev = git_out(["rev-parse", "--verify", args.rev + "^{commit}"]).strip()
    BASE_MODE = True
    src = source_dir()
    if (src / ".git").exists():
        current = git_out(["-C", str(src), "rev-parse", "HEAD"]).strip()
        changed = current != rev
        if changed:
            git_out(["-C", str(src), "checkout", "-q", "--detach", rev])
    else:
        src.parent.mkdir(parents=True, exist_ok=True)
        git_out(["worktree", "add", "--detach", str(src), rev])
        changed = True
    print(f"base {args.rev} ({rev[:10]}) checked out in {src}")
    build_args = argparse.Namespace(**vars(args))
    build_args.toolchain = "vc6"
    build_args.clean_first = changed and (build_dir("vc6") / "CMakeCache.txt").is_file()
    if cmd_build(build_args):
        raise UnifyError("building the base revision failed")


def git_out(cmd: list[str]) -> str:
    proc = subprocess.run(["git", *cmd], cwd=repo_root(), capture_output=True, text=True, errors="replace")
    if proc.returncode:
        raise UnifyError(f"git {' '.join(cmd)} failed: {proc.stderr.strip()}")
    return proc.stdout


def cmd_replays(args) -> int:
    if args.rev:
        prepare_base(args)
    root = source_dir()
    fix = (root / REPLAY_FIX_FILE).read_text(errors="replace")
    if REPLAY_FIX_MARK not in fix:
        raise UnifyError("this tree lacks 'bugfix(replaysimulation): Resolve replay wildcards in absolute "
                         "paths', which the replay check needs to pass an absolute replay folder")
    game = args.game
    info = GAMES[game]
    exe = build_dir("vc6") / info["exe"]
    if not exe.is_file():
        raise UnifyError(f"{exe} not found; run 'verify.py build --toolchain vc6' first")
    install = find_game(game, getattr(args, info["flag"]))
    data = user_data_dir(game)
    source = replays_root(game)
    replays = sorted(source.glob("Replays/*.rep"))

    # Maps must be in the user data folder; copy only those that are missing.
    maps_dst = data / "Maps"
    added = []
    for map_dir in sorted(p for p in (source / "Maps").iterdir() if p.is_dir()):
        target = maps_dst / map_dir.name
        if not target.exists():
            shutil.copytree(map_dir, target)
            added.append(map_dir.name)
    if added:
        print(f"copied missing maps to {maps_dst}: {', '.join(added)}")

    # A failing run writes crash dumps and rotates crash info files, and every start prunes
    # old dumps. Keep the user's own: set the dump folders aside and back up the info files.
    # Zero Hour writes dumps into its user data folder, Generals with -useCwd into the
    # working directory.
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dump_dirs = [data / "CrashDumps", install / "CrashDumps"]
    aside = {}
    for d in dump_dirs:
        if d.exists():
            aside[d] = d.with_name(f"CrashDumps.unify-{stamp}")
            d.rename(aside[d])
    crash_files = [p for p in data.glob("ReleaseCrashInfo*.txt")]
    backup_dir = data / f"ReleaseCrashInfo.unify-{stamp}"
    if crash_files:
        backup_dir.mkdir()
        for p in crash_files:
            shutil.copy2(p, backup_dir / p.name)

    cmd = [str(exe), "-useCwd", "-headless"]
    if args.only:
        # -replay may be given several times.
        wanted = {n.lower() for n in args.only}
        replays = [r for r in replays if r.name.lower() in wanted or r.stem.lower() in wanted]
        if not replays:
            raise UnifyError("none of the replays named by --only exist")
        for r in replays:
            cmd += ["-replay", str(r)]
    else:
        cmd += ["-replay", str(source / "Replays" / "*.rep")]
    if args.jobs > 1 and WORKER_FIX_MARK in fix:
        cmd[2:2] = ["-jobs", str(args.jobs)]
    elif args.jobs > 1:
        print("this tree's replay workers do not keep the working directory; simulating sequentially")
    log = build_dir("vc6") / f"unify-replays-{game}.log"
    print(f"{info['label']}: {len(replays)} replays from {source}")
    print("running: " + " ".join(cmd))
    print(f"working directory: {install}")
    try:
        with open(log, "w", encoding="utf-8", errors="replace") as f:
            proc = subprocess.run(cmd, cwd=install, stdout=f, stderr=subprocess.STDOUT, timeout=args.timeout)
        rc = proc.returncode
    except subprocess.TimeoutExpired:
        rc = -1
        print(f"timed out after {args.timeout} s")
    finally:
        for d in dump_dirs:
            if d.exists() and not any(d.iterdir()):
                d.rmdir()  # the game creates the folder on every start
            elif d.exists():
                new_dumps = d.with_name(f"CrashDumps.unify-run-{stamp}")
                d.rename(new_dumps)
                print(f"the run wrote crash dumps, kept in {new_dumps}")
            if d in aside:
                aside[d].rename(d)
        if crash_files:
            for p in backup_dir.iterdir():
                shutil.copy2(p, data / p.name)
            shutil.rmtree(backup_dir)

    text = log.read_text(encoding="utf-8", errors="replace")
    simulated = len(re.findall(r'Simulating Replay "', text))
    m = re.search(r"Errors occurred: (\d+)", text)
    errors = int(m.group(1)) if m else None
    for line in text.splitlines():
        if "Simulating Replay" in line or "Error" in line or "Mismatch" in line or "Game Time" in line:
            print("  " + line.strip())
    ok = rc == 0 and errors == 0 and simulated == len(replays)
    if simulated != len(replays):
        print(f"simulated {simulated} of {len(replays)} replays")
    print(f"replays {info['label']}: " + ("PASSED" if ok else f"FAILED (exit code {rc}, errors {'?' if errors is None else errors})"))
    print(f"log: {log}")
    return 0 if ok else 1


def main() -> int:
    setup_console()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--vc6-dir")
    parser.add_argument("--cmake")
    parser.add_argument("--generals-dir")
    parser.add_argument("--zerohour-dir")
    parser.add_argument("--build-root", help="folder for the unify-* build trees (default <repo>/build)")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("discover").set_defaults(func=cmd_discover)

    retail_help = ("on: the defaults of GameDefines.h and BaseDefines.h (retail compatible); off: every "
                   "RETAIL_COMPATIBLE_* macro 0, in the tree unify-<toolchain>-retailoff")

    p = sub.add_parser("configure")
    p.add_argument("--toolchain", choices=("vc6", "win32"), required=True)
    p.add_argument("--retail", choices=("on", "off"), default="on", help=retail_help)
    p.set_defaults(func=cmd_configure)

    p = sub.add_parser("build")
    p.add_argument("--toolchain", choices=("vc6", "win32"), required=True)
    p.add_argument("--retail", choices=("on", "off"), default="on", help=retail_help)
    p.add_argument("--clean-first", action="store_true")
    p.set_defaults(func=cmd_build)

    p = sub.add_parser("objects")
    p.add_argument("files", nargs="+")
    p.add_argument("--toolchain", choices=("vc6", "win32"), required=True)
    p.add_argument("--retail", choices=("on", "off"), default="on", help=retail_help)
    p.set_defaults(func=cmd_objects)

    p = sub.add_parser("replays")
    p.add_argument("--game", choices=("generals", "zh"), required=True)
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--timeout", type=int, default=1800)
    p.add_argument("--rev", help="build and check this revision instead (in its own worktree and tree), "
                                 "to tell whether a failing replay already fails before the merge")
    p.add_argument("--only", nargs="+", metavar="REPLAY", help="run only these replay files")
    p.set_defaults(func=cmd_replays)

    args = parser.parse_args()
    global BUILD_ROOT, RETAIL_OFF
    root = args.build_root or os.environ.get("UNIFY_BUILD_ROOT")
    BUILD_ROOT = Path(root).resolve() if root else None
    RETAIL_OFF = getattr(args, "retail", "on") == "off"
    try:
        return args.func(args)
    except UnifyError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
