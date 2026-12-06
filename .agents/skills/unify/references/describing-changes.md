# Describing what each game inherits

How to write the inheritance summary. It must say, correctly and completely, what each game
now does differently and where that can be seen. A wrong claim is worse than none: reviewers
and players read it as the record of what changed. Commits carry a title only, no body.

The procedure is: inventory, trace, draft, claim check, once over the whole run.

## 1. Inventory

`unify.py inherited <files> --list --base <rev>` lists every hunk each game compiles
differently from `<rev>`. Each line has an id (`G7` for Generals, `Z3` for Zero Hour), the
file and line, its size, the enclosing function or class, and the setting it applies in:
- `both`: active in retail compatible builds and with retail compatibility off;
- `retail on only` / `off only`: only in one setting. A guarded hunk usually shows as one
  of each at the same place: the retail compatible variant and the variant with retail
  compatibility off.

Pass every file the run touched, dependency files included, with `--base <run base>` (the
commit the run started from). Read the hunks themselves with `unify.py inherited` (no
`--list`), which shows the same hunks as a diff.

Every hunk ends in exactly one place:
- a **summary item**: it changes behaviour somewhere (game, tool or debug build);
- **no effect**, with the reason: comment or `// Added in Zero Hour` only, formatting,
  refactor with the same result, declaration only, new code nothing calls, a path that is
  never reached (say why).

Describe only what is in the inventory. If a text needs something that is not in it, the text
is wrong or the file list is incomplete.

## 2. Trace before writing

A diff shows what the code does differently, not whether anyone ever notices. Before
describing a behavioural hunk, establish its **reach**:

- **Callers.** Follow the changed function up to something the game or a tool runs.
  `unify.py uses <name>` lists definitions and uses by game (Generals, GeneralsMD, Core) and
  area (game code, library, tool). A virtual function or callback needs the registration
  site too (factories, loaders, `Register_*`).
- **Flags and settings.** For every condition the hunk depends on, find the default and who
  changes it. Example: `WW3D::Enable_Sorting` is only called from the W3DView tool, so code
  behind "sorting disabled" never runs in the game. A flag that nothing sets
  (`RINFO_OVERRIDE_SHADOW_RENDERING`) makes its branch unreachable.
- **Data.** Code that only runs for certain INI fields, W3D chunks, map objects or scripts
  matters only if data uses them. Retail data and assets are not in the repository: say "for
  W3D files that use it" and do not claim a visible change in the game unless you checked
  the data.
- **Names that mean two things.** `W3DView` is both the game's tactical view class
  (`GameEngineDevice/.../W3DView.cpp`) and the W3D viewer tool (`Tools/W3DView`). `uses`
  shows the area of each hit; check which one a call site belongs to.
- **Build conditions.** `RTS_DEBUG`, `_ALLOW_DEBUG_CHEATS_IN_RELEASE`, `RETAIL_COMPATIBLE_*`,
  tool-only code (`Tools/`), and anything only in a debug command or a cheat.
- **Values that never differ.** Before you write "uses X instead of Y", check that X and Y
  can be different. Example: `VertexMaterialClass` maps stage i to UV source i unless
  `Set_UV_Source` changes it, and only mesh loaders call that. So "the mapper now uses its own
  stage instead of its UV source" changes nothing for projected textures.

Record the reach of each item as one of:

| Reach | Meaning |
|---|---|
| game | runs in normal play with retail data |
| game, data dependent | runs in the game only for data that uses it (unchecked assets) |
| tool: `<name>` | only in W3DView, WorldBuilder, ParticleEditor, ... |
| debug | only in debug builds, debug commands or cheats |
| never | no caller, no setter, or values that cannot differ; goes to "no effect" |
| not traced | you could not settle it; goes in the report, never in the summary |

Never write an effect from the diff alone. If tracing would take long, say "not traced" and
let the user decide.

## 3. Draft

- One item per distinct effect, not per hunk. Hunks with the same effect (the same check
  added to six `Cast_*` functions) are one item.
- One line per item, about 20 words at most: what changes and where it shows. "No hijack
  cursor on drones." "Mouse picking ignores animation-hidden meshes and box render objects."
- Plain words, with code names only where a reviewer needs them to find it. No keyword lists
  like "Fixes: line-properties loading, bump-env case": someone who has not seen the diff must
  understand each line.
- Name the reach when it is not the game: "(W3DView)", "(debug builds)", "(mods only)".
- Generals behaviour kept behind a guard, and effects that are only active with retail
  compatibility off, go under "Needs attention" with the guard and a reason of a few words.
- Cover both directions. Zero Hour sometimes gets code back from Generals (code where Generals
  was better, fixes Zero Hour lost); list it under "Zero Hour gets". When Zero Hour gets
  nothing, leave that section out and let the opener say so.
- Function names, hunk ids and evidence belong in the review table, not in the summary.

## 4. Claim check

Before reporting, go through every sentence and name its evidence: the
hunk id, and the use site, setter or data that gives the reach. Fix or drop every sentence
without evidence. Then go through the inventory again: every item with an effect must be in
the text, and every "no effect" must have a reason.

Common mistakes this catches:
- an effect behind a flag only a tool sets, described as visible in the game;
- an effect that needs a value that never differs;
- a real effect left out because its hunk looked small (a one-line
  `if (Is_Animation_Hidden()) return false;` in `Cast_Ray` changes mouse picking);
- a summary that covers one direction only;
- shifted enum values in Generals without the evidence that no save, CRC, message or data
  carries them (merge-rules.md, "Save/load difference");
- "older saves still load" without what such a save loses on load.

## Inheritance summary

Written for the pull request: its whole text, Markdown inside one fenced block, ready to
paste. Maintainers asked for a read of 30 seconds at most: aim for about 130 words, and never
go over 150. Count the words and give the count in the report. Leave out every section that
would be empty.

```markdown
**Merge with Rebase** · Requires #<n> (merge it first).

<Opener: what moves and whether anything needs review. "Moves `X.h` and `X.cpp` to `Core`. No
review needed: the files were identical except the copyright line." Or "Merges and moves
`X.h` and `X.cpp` to `Core`. All differences take the Zero Hour version, which supersedes the
Generals one, except the items under Needs attention. Zero Hour does not change.">

**Generals gets**
- <One line per effect, with its reach when that is not the game.>

**Zero Hour gets**
- <Same, only when Zero Hour gets anything.>

**Needs attention**
- <One line per exception or risk, with its guard or reason.>

**Partially merged, not moved:** <files, and in a few words what was merged of each>. The rest
of these files still differs.

Tested: <builds>, <retail replays (n/n Generals, n/n Zero Hour)>, <in-game: what>.
```

Fill it in as follows:
- `**Merge with Rebase**` always comes first. CONTRIBUTING.md asks for this note at the top of
  every pull request meant for **Rebase and Merge**, and the two commits must stay apart in
  `main`.
  "Requires #<n>" only when this branch sits on other open unify pull requests; "Preliminary
  for #<n>: <why>" when this run exists so another pull request can follow without temporary
  code.
- The opener says up front whether anything needs review, and whether Zero Hour changes.
- "Generals gets" lists the effects active in retail compatible builds, one line each.
  "Zero Hour gets" does the same for Zero Hour and appears only when it has an item.
- "Needs attention" holds only what a reviewer must check, one line each:
  - Generals behaviour kept behind a guard, with the guard;
  - effects that are only active with retail compatibility off;
  - shifted enum values, and why they are safe (#3737);
  - save format changes, and what older saves lose on load (#3735).
- "Partially merged, not moved" names every file that got a dependency piece. Reviewers
  otherwise expect those files to match entirely (#3737). `unify.py touched` shows which
  functions now match; name them only when that stays short.
- "Tested" reports what ran, with counts, and claims nothing beyond it. Leave out the in-game
  part when the user did not test.
- Leave out what every unify pull request has: CMake entries, `scripts/cpp/unify_move_files.py`,
  100% renames.

Example (#3733, 136 words):

```markdown
**Merge with Rebase** · Requires #3735 (merge it first).

Merges and moves all 32 `Common/RTS` files to `Core`. All differences take the Zero Hour
version except those under Needs attention; Zero Hour does not change.

**Generals gets**
- No hijack cursor on drones.
- Kill-pilot commands need a snipeable vehicle and check only the chosen weapon.
- Control bar refreshes after sciences and upgrades.
- Zero Hour targeting rules for its special powers and kinds (mods only).

**Needs attention**
- Seven logic changes stay Generals under `RETAIL_COMPATIBLE_CRC`: repair, attack sources,
  disguised targets, spy power coordinates, team targets, sell all, build limits.
- Retaliation mode message and `Energy` save version 3: only with retail compatibility off.

**Partially merged, not moved:** declarations in `Object`, `WeaponSet`, the AI players and
eight module headers.

Tested: VC6 and Win32 builds, retail replays (6/6 Generals, 10/10 Zero Hour).
```

## Review table (report only)

After the summary block, give the user a table to check the claims quickly. It is not part
of the pull request text. Example rows:

| Item | Hunks | Reach | Evidence |
|---|---|---|---|
| Picking ignores animation-hidden meshes | G97, G11 | game | `MeshClass::Cast_Ray`; the game's `W3DView::pickDrawable` (GameEngineDevice) casts rays into the scene |
| Sort bin order | G2 | tool: W3DView | `WW3D::Enable_Sorting` only in `W3DView/MainFrm.cpp` |
| (no effect) mapper argument comments | Z1–Z5 | never | `// Added in Zero Hour` only |

List every "not traced" entry with what is missing to settle it.
