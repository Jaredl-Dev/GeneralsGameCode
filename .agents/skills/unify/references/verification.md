# Verification

## Discovery

`verify.py discover` prints the repository, VC6, Visual Studio, CMake, Ninja, both game install
folders, both user data folders and whether the replay path fix is present. Nothing is hard-wired:

| What | Override | Discovered from |
|---|---|---|
| VC6 root (holds `VC98`, `Common`) | `--vc6-dir`, `VC6_DIR` | `MSVCDir`, registry `Microsoft\VisualStudio\6.0`, `C:\VC6\VC6SP6` (CI layout), `Program Files (x86)\Microsoft Visual Studio[ 6.0\*]` (highest service pack) |
| CMake 3.28+ | `--cmake`, `UNIFY_CMAKE` | PATH, `Program Files\CMake`, `Program Files*\cmake\*`, the CMake bundled with Visual Studio (newest wins) |
| Ninja | PATH | PATH, Visual Studio bundle |
| Visual Studio 2022 | | `vswhere` (needs the C++ x86 tools) |
| Game installs | `--generals-dir`/`GENERALS_DIR`, `--zerohour-dir`/`ZEROHOUR_DIR` | the games' own `InstallPath` registry values |
| User data folders | | Documents (known folder API, follows redirection) + registry `UserDataLeafName` or the game's default leaf name |

Global options go before the subcommand: `verify.py --vc6-dir D:\VC6 build --toolchain vc6`.

`--build-root` / `UNIFY_BUILD_ROOT` moves the build trees out of `<repo>/build`. VC6 cannot
handle object paths of 260 characters or more and reports `C1083 Cannot open compiler generated
file`; the deepest object paths add about 120 characters to the tree path, so a checkout in a
deep folder (a worktree nested in another checkout, for example) needs a short build root.
`verify.py` warns when the VC6 tree path is long.

## Build trees

- `build/unify-vc6`: preset `vc6` (Ninja, Release), VC6 `CL.EXE` passed explicitly, VC6
  `PATH`/`INCLUDE`/`LIB` set like the CI workflow.
- `build/unify-win32`: preset `win32` (Ninja Multi-Config, Release), Visual Studio x86
  environment from `vcvarsall.bat`.
- `build/unify-<toolchain>-retailoff`: the same with `--retail off`, which configures with
  `RTS_BUILD_OPTION_RETAIL_COMPATIBLE_GAME=OFF`, so every `RETAIL_COMPATIBLE_*` macro of
  `GameDefines.h` and `BaseDefines.h` is 0. `verify.py objects <files> --toolchain win32
  --retail off` compiles the touched sources that way; `objects` and `build` configure the tree
  on first use.
- All: Generals and Zero Hour, core/game tools and extras on. The trees are reused across runs;
  the first configure downloads the dependencies. They never touch other trees under `build/`.
- VC6 with Ninja has no header dependency tracking: after any header change build VC6 with
  `--clean-first`. A clean VC6 build of everything takes a few minutes, win32 longer.
- Logs: `build/unify-<toolchain>/unify-configure.log`, `unify-build.log`, `unify-objects.log`;
  only error lines are echoed.

## Fast loop

`verify.py objects <files> --toolchain vc6` compiles only the object files of the given `.cpp`
files, for every target that builds them (both games, tools). Use it while merging to find
missing dependencies, then run the full builds.

## Replay check

`verify.py replays --game generals` and `--game zh` run the retail replays of the
`GeneralsReplays` submodule (`Generals/1.08`, `GeneralsZH/1.04`) through the VC6 release build:

```
<build>/GeneralsMD/generalszh.exe -useCwd -jobs 4 -headless -replay "<repo>\GeneralsReplays\GeneralsZH\1.04\Replays\*.rep"
```

started in the game's install folder. Only a VC6 optimized build without debug options is
retail compatible; a Visual Studio build mismatches every replay early, whatever the code.

What the script does around the run:
- Copies maps from the submodule's `Maps` folder into the user data `Maps` folder only when they
  are missing there, and reports which it copied. They stay for later runs.
- Renames `CrashDumps` (user data folder and install folder) aside and backs up
  `ReleaseCrashInfo*.txt`, because a failing run writes dumps and every start prunes old ones.
  Afterwards the originals are restored; dumps of the run are kept as `CrashDumps.unify-run-*`.
- Uses the main checkout's replays when the current worktree has an empty submodule.
- Passes when the exit code is 0, `Errors occurred: 0`, and every replay was simulated (a
  wildcard that matched nothing would otherwise pass silently).
- Log: `build/unify-vc6/unify-replays-<game>.log`.

The absolute replay path needs the fix "bugfix(replaysimulation): Resolve replay wildcards in
absolute paths"; without it the script stops with that message.

Both games must pass. On a mismatch, first rerun the failing replays on the same build
(`--only`), since intermittent mismatches happen. If they fail again, rerun them on the revision
before the merge: `verify.py replays --game generals --rev <base> --only <replay file>` checks
out the base in `<build root>/unify-base-src` (a detached worktree) and builds it into
`<build root>/unify-base-vc6`, then runs only those replays. If they fail there too, the failure
predates the merge; report it. Otherwise retail behaviour changed: compare the
`unify.py inherited --retail on` output for the game that failed with the hunk categories,
guard the culprit, rebuild with `--clean-first`, rerun. Remove the base worktree afterwards with
`git worktree remove <build root>/unify-base-src`.

If the tree lacks "bugfix(replaysimulation): Keep the working directory in replay simulation
worker processes", `-jobs` workers fail at startup, so the script then simulates sequentially
(slower, same result).
