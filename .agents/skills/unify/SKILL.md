---
name: unify
description: Merge the Generals and Zero Hour copies of GeneralsGameCode files, plus the pieces of other files they need, into one commit, pause for review, then move them to Core in a second commit. Call it with file paths relative to Code/ or bare file names, e.g. /unify GameEngine/Source/GameLogic/Object/Weapon.cpp Weapon.h, or ask in a sentence such as "unify Weapon.cpp and Weapon.h". Add "merge only" to stop after the merge commit, "move only" for files that already match, or name a part such as "merge Weapon::fireWeapon in Weapon.cpp" to merge just that part. Use it whenever the user asks to unify, merge or move Generals/GeneralsMD files to Core, or to merge code between Generals and Zero Hour.
---

# Unify Generals and Zero Hour files into Core

GeneralsGameCode carries two near copies of the engine, `Generals/Code` (Generals 1.08) and
`GeneralsMD/Code` (Zero Hour 1.04), plus `Core/` for code both games share. Unifying a file
happens in two commits that stay separate so the merge is visible in history:

1. **Merge** — both game copies are edited until they are byte-identical except the copyright
   line (`**	Command & Conquer Generals(tm)` vs `... Generals Zero Hour(tm)`, line 2).
   Generals inherits every Zero Hour fix and feature, except where that would change retail
   Generals game logic, save games or data, which stays behind preprocessor guards.
2. **Move** — the Zero Hour copy is renamed unchanged into `Core/`, the Generals copy deleted,
   CMake entries toggled and the call logged in `scripts/cpp/unify_move_files.py`.

The user names the files, as arguments of `/unify` or in a sentence ("unify Weapon.cpp",
"merge the Zero Hour changes of Weapon.cpp into Generals"). You merge them plus whatever pieces
of other files they need, commit, **pause** for review, and do the move after the user's go.

## Modes

Take the mode from the user's words; the default is the full run.

- **Full** (default): steps 0–6, with the pause after step 5.
- **Merge only** ("merge only", "just merge", "without moving", "don't move", "no move"): steps
  0–5, then stop for good. Report as in step 5, but do not ask about the move; mention in one
  line that the files can be moved later with "move only".
- **Move only** ("move only", "just move", or files that `status` shows already identical):
  steps 0, 1 and 6. Every file must pass `unify.py check`; if one does not, stop and say
  which, and offer a merge first instead of merging unasked.
- **Review fixes** after the move: back up the branch, reset to the merge commit, edit and
  `sync` both copies, amend, then redo step 6 passing the files in the previous move log's
  order, so the move commit differs only by the fixed files. Keep the previous titles,
  including a ` (#<number>)` suffix (step 7).
- **Partial merge** (the user names a part of a file: a function, class, member, enum, INI
  field table, block of lines, "the death sound code in Object::onDie"): merge only that part,
  plus the pieces of it or other files that part needs to compile and behave the same in both
  games. Everything else in the file stays as it is in each game, even obvious neighbours.
  Steps 0–5 as in merge-only mode, with these differences:
  - Survey and classify only the hunks of `unify.py diff` that fall in the named part. If the
    part is ambiguous (overloads, a name in several files, a part whose edge is unclear), stop
    and ask with the candidates. If a hunk outside the part is needed for it to work, say so
    and treat it as a dependency piece.
  - Edit both game copies directly. **Never use `unify.py sync`**: it copies the whole file
    and would merge everything.
  - `unify.py check` does not apply. Instead `unify.py diff` must show no differences left in
    the part, and `unify.py inherited --list` must list hunks only in the part and its
    dependency pieces; anything else is an accident. The summary describes only the part.
  - Title `unify(<scope>): Merge <part> from Zero Hour` (e.g. `Merge Object::onDie death sound
    from Zero Hour`). No move; say in the report how much of the file still differs
    (`unify.py status`).

The mode applies to the whole run. A partial merge is always merge only: the file is not moved,
even if the merge happens to leave it identical (then mention that it could be moved).

### Planning first

When asked for a plan first, plan, then run the chosen mode after the user approves it. While
planning, use only the read-only commands: `unify.py status|diff|deps|check|touched|uses`,
`unify.py move --dry-run` and `verify.py discover`. Do not switch branches, configure, build,
sync, edit or move.

- Do steps 1 and 2 (survey and classify every hunk) and ask the user about unclear hunks
  before finishing the plan, so the approved plan holds no open decisions.
- The plan lists: the mode and branch name, the files and parts to merge, every hunk with its
  category and the guard you will use (file, function, macro), `// Added in Zero Hour` comments,
  code copied from Generals into Zero Hour, dependency pieces, Generals-only callers to update,
  hazards, the planned commit titles, the builds and replay checks to run, and a draft
  inheritance summary. Mark that summary as a draft: after the edit, redo the inventory,
  tracing and claim check of [references/describing-changes.md](references/describing-changes.md)
  for the real result.
- After approval, start at step 0 and follow the plan. Stop and ask again if the code turns out
  different from the plan (a hunk that does not compile as planned, a replay mismatch).

## Scripts

`<skill>` is the folder of this file. Run the scripts with Python 3.10+ from inside the
checkout; they find the repository from the working directory.

- `python <skill>/scripts/unify.py status|diff|deps|sync|check|touched|inherited|uses|move ...`
- `python <skill>/scripts/verify.py discover|configure|objects|build|replays ...`

`--help` on each lists the options. File arguments accept `GameEngine/...` paths (relative to
`Code/`), full repository paths, or bare/partial names (`ThingTemplate.cpp`,
`Common/ThingTemplate.h`); ambiguous names fail with the candidates.

Read [references/merge-rules.md](references/merge-rules.md) before classifying any hunk,
[references/describing-changes.md](references/describing-changes.md) before writing the
summary, and [references/move-mechanics.md](references/move-mechanics.md) /
[references/verification.md](references/verification.md) when you reach those steps.

## Prerequisites

Windows, Python 3.10+, git, CMake 3.28+, Ninja, VC6 (service pack 6), Visual Studio 2022 with
the C++ x86 tools, and installed retail Generals 1.08 and Zero Hour 1.04 for replay checks, with
the `GeneralsReplays` submodule checked out. `verify.py discover` reports what it found.
Locations are discovered (registry, PATH, vswhere, known install folders) and can be overridden:
`--vc6-dir`/`VC6_DIR`, `--cmake`/`UNIFY_CMAKE`, `--generals-dir`/`GENERALS_DIR`,
`--zerohour-dir`/`ZEROHOUR_DIR`, `--build-root`/`UNIFY_BUILD_ROOT` (build trees outside the
checkout, for checkouts whose path is too long for VC6). The replay check needs the fix
"bugfix(replaysimulation): Resolve replay wildcards in absolute paths" in the tree;
`verify.py replays` says so if it is missing.

## Workflow

Keep the user informed with short interim results; builds and replays take minutes.

### 0. Preflight

- `git status` must be clean. If on `main`, create `unify-<scope>` (`git switch -c`), where
  `<scope>` is the lowercase subsystem you will use in the commit title (`thingtemplate`, `map`,
  `controlbar`, `ww3d2`, ...). Otherwise stay on the current branch.
- `verify.py discover`; tell the user up front about anything missing.
- Start configuring both build trees in the background (`verify.py configure --toolchain vc6`
  and `--toolchain win32`) if they do not exist yet.

### 1. Survey

- `unify.py status <files>`: which files exist where, whether they already match, how big the
  difference is, CMake state, move variant, hazards.
- Files that are already identical except the header need no merge; they go straight to the
  move step (still in their own Move commit).
- `unify.py diff <files>` for the full picture, `unify.py deps <files>` for dependency
  candidates: included headers that are not in Core yet and differ between the games, and names
  in one game's lines that the other game and Core lack, with the other files of that game that
  declare or use them. It diffs the copies at `--base` (default `HEAD`), so it gives the same
  answer before and after editing.
- **No temporary code in Core.** Check whether a file meant to move needs code from a file that
  is not unified yet, in a form that exists only until that file is unified: two versions of a
  function, a plain `#if RTS_GENERALS` block around code the other file lacks in Generals.
  Such code must not go into Core. Stop and propose unifying that dependency first, as its own
  run and pull request, with this run after it (#3735 and #3737 aligned SpyVisionUpdate and Eva
  so that #3733 could move Common/RTS without such code). `unify.py check` warns about plain
  `RTS_GENERALS` conditions a merge adds to a file meant to move.
- Show the user a short plan: files to merge, dependency pieces you expect, files that exist in
  one game only, hazards, preliminary runs. Continue without waiting unless something is
  unclear.

### 2. Classify every hunk

Go through each hunk of the diff and give it one category from
[references/merge-rules.md](references/merge-rules.md): cosmetic, client side, unused-by-Generals
feature, simulation (CRC) difference, data format difference, save/load difference, game
identity, Generals-is-better, or **unclear**.

**Unclear hunks: stop and ask.** Collect all of them, show both versions with the file and
function, say what you think each does and what decides it, and wait for the answer before
editing those parts. Do not guess on anything that could change retail Generals logic, CRC,
replays, save games or data.

### 3. Edit

- Write the merged result into one game's copy (normally GeneralsMD, since Zero Hour's code
  shape wins), then `unify.py sync <files> --from zh` copies it over the other copy while
  keeping that copy's own copyright line and line endings. Use `--from generals` when you
  edited the Generals copy.
- Copy code as it is. Do not restyle, reformat, re-indent or "fix" code you merge; small
  cleanups that the merge itself needs (an obvious typo, trailing spaces in touched lines) are
  fine. Many lines are aligned with tabs: an edit whose old or new text ends in whitespace can
  lose a tab, so end edits on complete lines. `unify.py inherited` shows such accidents as
  unintended changes.
- Dependencies: when the merged file needs something another file lacks (member, enum value
  and its name table entry, function, include), merge **only that piece** into the dependency
  file, in both games, with the same rules. The piece ends identical in both copies: a guarded
  Generals branch goes into the Zero Hour copy as well, so every function the merge touches in
  a file that stays is the same in both games (`unify.py touched` lists them). Only where that
  needs code Zero Hour lacks does a piece stay one-sided; name it in the report. Dependency
  files are not moved unless they end up identical; then offer them as optional extra moves.
  If a dependency is already in Core, nothing is needed there.
- Update Generals-only callers when the merge renames an API, and remove guards elsewhere that
  the merge makes redundant. `unify.py deps` lists both kinds: names one game's lines need that
  the other game lacks, and names the other game's files still use.
- Builds only check the default configuration. Guard every use of a declaration you put under a
  guard, and check code under `RTS_DEBUG` / `_ALLOW_DEBUG_CHEATS_IN_RELEASE` and similar
  conditions by hand (see "Dependencies" in merge-rules.md).
- Never edit the copyright line.

### 4. Verify

- `unify.py check <files>` must pass for every file meant to move (not for a partial merge,
  see Modes). Each `warn` line it prints is either game identity, a legacy data name, a
  Generals data default or a Generals save-format difference (say which in the report), or
  temporary code (step 1).
- `unify.py touched <dependency files>`: every block listed as `differs` or `only in` needs a
  reason in the report, and the `same` ones go into the pull request text.
- `verify.py objects <files> --toolchain vc6` (and `win32`) compiles just the touched sources of
  both games: the fast loop for finding missing dependencies. Compile errors are the
  authoritative dependency list.
- When the merge adds, changes or removes a guard: `verify.py objects <files> --toolchain win32
  --retail off` compiles the touched sources with every retail macro off, in its own tree. It
  catches uses of declarations that a guard hides once the macros are 0.
- Full builds of both games with tools and extras: `verify.py build --toolchain vc6
  --clean-first` and `verify.py build --toolchain win32`. Run them in the background, and do
  not edit, move or check out files of the tree until they and any replay run have finished:
  a build that reads a half-edited tree fails or, worse, tests something else.
- If any hunk was a simulation, data, save/load or Generals-is-better change, or game logic
  code was touched at all: `verify.py replays --game generals` and `--game zh`. **Both must
  pass.** On a mismatch, first rerun the failing replays on the same build (`--only`), since
  intermittent mismatches happen. If they fail again, rerun them on the base revision:
  `verify.py replays --game <g> --rev <base> --only <replay>` builds the base in its own
  worktree and tree. If they also fail there, the failure is not the merge's; report it. If
  they pass there, the merge changed retail behaviour: find the hunk (compare with the
  categories you chose and the `inherited --retail on` output), guard it, rebuild and rerun.
- `unify.py inherited <files>` (pass the dependency files too) shows, per game, what it now
  compiles differently from before (retail compatible and with retail compatibility off).
  `--list` gives the same as a hunk inventory with ids and functions. In the retail
  compatible view Generals must only show changes you classified as safe; anything else is a
  missed guard.

### 5. Commit the merge and pause

Follow [references/describing-changes.md](references/describing-changes.md) for every text
below. Never write an effect from the diff alone.

- Stage only the merge (both game copies of the merged files and the dependency pieces).
- Commit with a title only, no body: `unify(<scope>): Merge <what> from Zero Hour`, or
  `Merge <what> and related code`, `... from Generals` when Generals is the source. Follow the
  repository's and user's own commit rules (attribution trailers, signing) over anything here.
- Before reporting, describe the run in the summary below:
  1. Inventory: `unify.py inherited <files> --list --base <run base>`, with every file the run
     touched.
  2. Trace the reach of each behavioural hunk (callers, flags and who sets them, data, build
     conditions; `unify.py uses <name>`).
  3. Draft the summary, then do the claim check.
- Report to the user and then **stop**:
  - every judgement call: guards added (file, function, which macro, why), `// Added in Zero
    Hour` comments, code copied from Generals into Zero Hour, dependency pieces merged, files
    that are now identical and could also be moved;
  - the **inheritance summary**: the whole pull request text, in the template of
    describing-changes.md, inside one fenced Markdown block. It is a read of 30 seconds at
    most (about 130 words, never over 150), with one line per item: what Generals gets, what
    Zero Hour gets (only when it gets anything), then what needs attention. Give its word count;
  - the **review table** (item, hunk ids, reach, evidence), including "no effect" and "not
    traced" entries;
  - the build and replay results;
  - **in-game checks** for the user, who runs the game: for each item that reaches the game,
    what to do to see it (map, faction, action) and what must stay as before. Ask what was
    tested, for the Verification line of the pull request text.
- Full mode: ask whether to continue with the move. Merge-only mode: end here.

### 6. Move (after the user's go, or directly in move-only mode)

- `unify.py move <files> --dry-run`, review, then `unify.py move <files>`. It checks all
  preconditions before changing anything, toggles exactly the matching CMake entries, renames
  the GeneralsMD copy into Core with `git mv`, deletes the Generals copy, stages everything and
  appends the commented calls to `scripts/cpp/unify_move_files.py`.
- Fix only what the move itself breaks (see
  [references/move-mechanics.md](references/move-mechanics.md)): includes of a moved library
  header by bare name, link libraries, precompiled header or include directory lines the
  script reports as "also mentions". Moved files themselves stay byte-identical.
- `unify.py check <files> --moved` (100% renames), both full builds. Replays are not needed for
  a pure move.
- Commit `unify(<scope>): Move <what> to Core` with a title only, then report.

### 7. After the pull request is open

The pull request is merged with **Rebase and Merge**, so its commits land in `main` as they are.
CONTRIBUTING.md asks for the pull request number at the end of every commit title.

- When the user gives the pull request number, add it to the title of every commit of the run
  without changing a tree:
  `git rebase <run base> --exec 'git commit --amend --quiet -m "$(git log -1 --format=%B | sed "1s/\$/ (#<number>)/")"'`.
  `git log --format=%s <run base>..HEAD` must show ` (#<number>)` at the end of each title,
  and `git diff <previous head> HEAD` must be empty.
- Stacked runs: a run that needs another open unify pull request first sits on that branch,
  and its pull request text says so (describing-changes.md). When the prerequisite's commits
  change, rebase this branch onto the new prerequisite branch, and check that the summary's
  claims still hold.
