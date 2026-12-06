# Merge rules

How earlier `unify(...): Merge ...` commits decided each difference. The hashes are commits of
this repository; `git show <hash>` shows the full example.

## Principle

Generals inherits everything from Zero Hour (fixes, features, refactors, comments) **unless**
that would change what retail Generals does in one of these compatibility domains:

| Domain | Macro | Covers |
|---|---|---|
| Game simulation | `RETAIL_COMPATIBLE_CRC` | what game logic computes or the sync CRC hashes (multiplayer sync, replays) |
| Pathfinding (AIPathfind) | `RETAIL_COMPATIBLE_PATHFINDING` | same, narrower switch |
| AI groups | `RETAIL_COMPATIBLE_AIGROUP` | same, narrower switch: how `AIGroup`s are created, kept and destroyed, including fixes for their use-after-free, double-free and leaks (`AI.cpp`, `AIGroup.cpp`, `ScriptActions.cpp`, `GameLogicDispatch.cpp`, ...) |
| Partition circle fill | `RETAIL_COMPATIBLE_CIRCLE_FILL_ALGORITHM` | same, narrower switch: the original, less accurate circle fill of `PartitionManager.cpp` |
| Network messages | `RETAIL_COMPATIBLE_NETWORKING` | what goes over the wire: packet sizes, message types, their arguments and order |
| Game and tool data formats | `RETAIL_COMPATIBLE_DATA` | retail data files, maps, tools output |
| Save games | `RETAIL_COMPATIBLE_XFER_SAVE` | loading/writing retail save games |

All of them default to 1 (`Core/GameEngine/Include/Common/GameDefines.h`,
`Core/Libraries/Source/Lib/Include/Lib/BaseDefines.h`). The CMake option
`RTS_BUILD_OPTION_RETAIL_COMPATIBLE_GAME` switches them together: `OFF` sets every
`RETAIL_COMPATIBLE_*` macro of both files to 0 (`cmake/config-retail.cmake`), `DEFAULT` keeps
the files' values. A build with some on and others off (`RETAIL_COMPATIBLE_CRC` on and
`RETAIL_COMPATIBLE_XFER_SAVE` off, or vice versa) needs hand-set macros and is not supported:
add no code or extra macro terms for such mixes — keep `RETAIL_COMPATIBLE_XFER_SAVE` in
`xfer()` and `RETAIL_COMPATIBLE_CRC` in simulation logic (#3735). `RTS_GENERALS=1` /
`RTS_ZEROHOUR=1` are set per game. Use the narrowest macro that fits. The retail choice is always made by the
preprocessor, never by a runtime flag. Each macro in a condition needs a path you can name (a
saved field, a value the sync CRC hashes, a message argument); no path, no guard.

Zero Hour is the base: take its code shape, formatting, comments and function order, and add
the Generals behaviour as guarded branches. Copy code as is; do not restyle either side.

Code may also go the other way. If Generals has a fix or a better version that Zero Hour lacks,
take the Generals code into both copies (3ebaea8159 death sounds, 03995d794e listbox colours
and `countInProduction`).

## Categories

### Cosmetic

Whitespace, blank lines, comments, typos, renamed locals, reordered declarations with no effect.
Take Zero Hour as is.

### Client side

GameClient, GUI and window callbacks, W3DDevice drawing, audio, shell, input, video, debug
displays: code that cannot reach the game logic, CRC, xfer or data. Take Zero Hour as is; these
merges need the least scrutiny. Careful with client code that *feeds* logic: anything that
creates `GameMessage`s, interns name keys, registers modules or reads INI data the logic uses
is not purely client side.

### Feature Generals never used

New code paths, modules, INI fields, enum values that Generals data never references. Take Zero
Hour as is, without a guard, provided it is not reached by retail Generals logic (check the
hazards below). Everything such a feature adds to a **game or tool data format** gets the
comment `// Added in Zero Hour` in both copies:

- INI field parse table rows: `{ "DecelerationPitchLimit", ... }, // Added in Zero Hour`
  (4990ca9338 `Locomotor.cpp`, 3ebaea8159 `ThingTemplate.cpp`, 03995d794e `PlayerTemplate.cpp`)
- enum values and their name tables, behind each value: `LOCO_MOTORCYCLE, // Added in Zero Hour`.
  Only a run of several new entries in a row may start with one
  `// TheSuperHackers @info Added in Zero Hour:` line instead (df54e43c00 `KindOf.h`), never
  above an `#if` or above entries that are not all new (#3733)
- data chunk version defines: `#define K_TRIGGERS_VERSION_4 4 // Added layer name. Added in Zero Hour.`
  (7a6548becc)
- xfer version history comments: `* 6: Added m_ambientSoundEnabledFromScript flag (Added in Zero Hour)`
- window callback name tables of WND files, script action/condition tables, INI directory
  loads (`ini.loadFileDirectory(...); // Added in Zero Hour`, 330455ee8a)

The comment marks the addition itself, where it is declared or listed. Code that uses it
(`case` labels, `switch` arms, calls) gets no such comment: `MSG_ENABLE_RETALIATION_MODE` is
marked in `MessageStream.h`, not at its `case` in `GameLogicDispatch.cpp` (#3733).

The data formats are the same as for `RETAIL_COMPATIBLE_DATA` below.

A Zero Hour field that Generals data does not set may need a Generals default derived from
existing data, under plain `#if RTS_GENERALS` with an explaining comment (4990ca9338:
`DecelerationPitchLimit` defaults to `AccelerationPitchLimit` in Generals).

### Simulation (CRC) difference

Anything that changes what the game logic computes in retail Generals. Two forms:

Generals keeps its own code, first:
```cpp
#if RTS_GENERALS && RETAIL_COMPATIBLE_CRC
	<Generals code>
#else
	<Zero Hour code>
#endif
```
Zero Hour-only code that Generals must not run:
```cpp
#if !(RTS_GENERALS && RETAIL_COMPATIBLE_CRC)
	<Zero Hour code>
#endif
```
An empty Generals branch is allowed (`#if RTS_GENERALS && RETAIL_COMPATIBLE_CRC` / `#else` /
code / `#endif`, 03995d794e). In `AIPathfind.cpp` use `RETAIL_COMPATIBLE_PATHFINDING`
(80f537bd24, b2abc53de1); for `AIGroup` creation and lifetime `RETAIL_COMPATIBLE_AIGROUP`; for
network message arguments `RETAIL_COMPATIBLE_NETWORKING`. Existing uses of a narrow macro come
over as they are, never widened to `RETAIL_COMPATIBLE_CRC`.

Keep every guard as small and as few as "Fewest guards" below describes.

**Guard with `RTS_GENERALS`, not with `RTS_ZEROHOUR`.** Write "everything but retail Generals"
as `!(RTS_GENERALS && RETAIL_COMPATIBLE_CRC)`, never as `RTS_ZEROHOUR && ...` or
`!(RTS_ZEROHOUR && ...)`: a game after Zero Hour would inherit what Zero Hour does, not what
Generals does. So Zero Hour's behaviour is always the default branch and only retail Generals is
singled out. Use `RTS_ZEROHOUR` only for things that are Zero Hour by identity, such as its data
folder or registry key (see "Game identity"). Some older code uses
`RTS_ZEROHOUR && RETAIL_COMPATIBLE_CRC`; do not add new uses.

Null checks and similar defensive changes that cannot change a retail outcome are merged
without a guard (263c6a09e9 `if( m_info )`), but only if you can say why they are outcome
neutral; otherwise the hunk is unclear and you ask.

### Data format difference

`RETAIL_COMPATIBLE_DATA` covers every game and tool data format: INI, WND, map files and their
DataChunks (including SCB scripts, polygon triggers, sides lists, blend tiles), W3D, STR, CSF,
BIG, textures (TGA, DDS), audio (WAV, MP3), ANI cursors, WAK, DAT, CFG and the replay file
header.

Use the guard **only for incompatible changes**, i.e. when merged code would write data retail
Generals or its tools cannot read, or refuse data retail Generals accepts:
```cpp
#if RTS_GENERALS && RETAIL_COMPATIBLE_DATA
	const DataChunkVersionType version = K_TRIGGERS_VERSION_3;
#else
	const DataChunkVersionType version = K_TRIGGERS_VERSION_4;
#endif
```
Readers accept the newer version unguarded; writers are guarded (7a6548becc `PolygonTrigger.cpp`,
5ae042cafb BlendTileData row packing). A pure addition, such as a new INI field Generals data
never uses, needs no guard, only the `// Added in Zero Hour` comment. Stricter parsing of data
retail Generals produces is incompatible: c5d839eb65 had to restore Generals replay header
parsing after the GameNetwork merge imposed Zero Hour's fields.

When Generals data uses a name Zero Hour renamed, keep the legacy name for Generals and map it
(c13e36333d `SPECIAL_POWER_FROM_COMMAND_CENTER` under `#if RTS_GENERALS` as legacy name;
df54e43c00 `KINDOF_AIRFIELD` remapped to `KINDOF_FS_AIRFIELD` at parse time).

### Save/load difference

```cpp
#if RTS_GENERALS && RETAIL_COMPATIBLE_XFER_SAVE
	const XferVersion currentVersion = 5;
#elif RETAIL_COMPATIBLE_XFER_SAVE
	const XferVersion currentVersion = 7;
#else
	const XferVersion currentVersion = 8;
#endif
```
Each game keeps its retail version; a non-retail build writes one version above both, but
only in a game whose saved content changes. Leave the other game's versions alone: in #3735
the Generals branch of `Object::xfer` writes 10 with retail save compatibility off, while Zero
Hour, whose content did not change, stays at 9. A version bumped for nothing stops that game's
earlier builds from loading its saves. Zero Hour's `if (version >= N)` blocks come over as they are; renumber Generals-only TheSuperHackers
versions above Zero Hour's (4990ca9338 `Drawable::xfer`). Enums whose values are saved get the
same guards, with `static_assert`s on their values when entries move (4d76ad122b
`Object::xfer`, `Drawable.h` `TERRAIN_DECAL_NONE`). Never bump a save version without a per-game
guard (60141882a8, f6d7d1970f fixed such mistakes).

An enum's order matters only where its raw value leaves the running game: `xfer()` (save
games), `crc()` (the sync CRC hashes only what `crc()` writes, not `xfer()`), `GameMessage`
arguments (multiplayer, and replays, which record the messages), and map, script or INI data
that stores numbers. `BitFlags` save by name. When a merge shifts enum values in Generals, find
every such use (`unify.py uses <enum>`, and casts from integers such as
`(SpecialPowerType)msg->getArgument( 1 )->integer`), and put the evidence in the pull request
text; without it reviewers block the merge until large replay sets prove it (#3737).
`SpecialPowerType` needed no guard (#3733): no `xfer()` or `crc()` writes it, and its one
message, `MSG_DO_SPECIAL_POWER_OVERRIDE_DESTINATION`, is always sent with `SPECIAL_INVALID`
(0, which no insertion shifts) by `CommandTranslator::handleSpecialPowerOverrideDestinationCommand`.

Generals may take a later Zero Hour version without the fields of an earlier one: in #3735
Generals `Object::xfer` went from version 8 to 10 without version 9's
`m_partitionRevealAllLastLook`. Then the version history in both copies says so (`* 9: ...
(Zero Hour only; Generals skips this version)`), and the Zero Hour copy's read of that field
gets a guard now, so that the shared file cannot misread Generals saves later:
```cpp
#if !RTS_GENERALS
	// TheSuperHackers @info Generals skips version 9, which only Zero Hour writes.
	if( version >= 9 )
		xfer->xferSnapshot( m_partitionRevealAllLastLook );
#endif
```

A format that changes only with retail compatibility off must still load the older versions
such builds wrote. Trace each older version through the new load path and make sure it leaves
consistent state, even if it loses some: #3735 loads the spy vision of older saves as inactive,
because their per-player spy counts are skipped and an active spy would drive the object
counts below zero when it ends, so that player could never spy on those units again. The pull
request text says exactly what an older save loses on load; "older saves still load" alone
misleads reviewers.

### Game identity

Registry keys, file and folder names, user data folder names, URLs, product ids, GameSpy names,
window titles, per-game colours, memory pool tables:
```cpp
#if RTS_GENERALS
	AsciiString fullPath = "SOFTWARE\\Electronic Arts\\EA Games\\Generals";
#elif RTS_ZEROHOUR
	AsciiString fullPath = "SOFTWARE\\Electronic Arts\\EA Games\\Command and Conquer Generals Zero Hour";
#endif
```
Purely visual differences may use `#if RTS_GENERALS` / `#else` (03995d794e listbox colours).
Strings that do not exist in Generals' string tables are handled at runtime with a fallback
and `// TheSuperHackers @info The prior string does not exist in Generals.` (2c3b2ca4b6).

### Generals is better

Generals has a fix, a feature or simply better code: copy it into both copies, as long as it
does not change retail Zero Hour simulation, data or saves (client code, tools, pure
refactors, crash fixes on paths retail never takes). If it would change retail Zero Hour
behaviour, it is a simulation (or data, save) difference like any other: Zero Hour's code stays
the default and Generals keeps its own under `#if RTS_GENERALS && RETAIL_COMPATIBLE_CRC`. Point
such cases out in the report as candidates for a separate fix.

### Unclear

You cannot tell whether a hunk changes retail Generals behaviour, or which game's version is
intended. **Stop and ask the user**, showing both versions.

## Fewest guards

Reviewers ask to remove every `#if` that is not needed (#3733, #3735). Before adding one:

- **Smallest span.** Guard what differs, down to one term of a condition (`ChinookAIUpdate.cpp`,
  `UndeadBody.cpp`), never a duplicated statement under `#if` / `#else`:
  ```cpp
  	if( target->testStatus( OBJECT_STATUS_STEALTHED ) &&
  			!target->testStatus( OBJECT_STATUS_DETECTED )
  #if !(RTS_GENERALS && RETAIL_COMPATIBLE_CRC)
  			&& !target->testStatus( OBJECT_STATUS_DISGUISED )
  #endif
  			)
  ```
- **Declarations stay unguarded.** Members, functions, helpers and other declarations compile in
  both games, even where one game never uses them; guard the uses (call sites, `xfer()`,
  `crc()`), not the declarations (#3733 `Player::sellEverythingUnderTheSun`, an `inline` helper
  in `ActionManager.cpp`; #3735 the `Player` spy fields). A `static` helper used only by guarded
  code takes the same guard, since an unused `static` function draws a compiler warning. A
  declaration needs a guard only if its presence alone changes retail
  behaviour (module registrations and name keys, see below) or if it cannot compile in the
  other game.
- **One signature.** When the games need different behaviour from one function, keep one
  declaration with the Zero Hour signature (the Generals branch may ignore a parameter) and
  put the guard inside the body, not two declarations under `#if` / `#else` (#3735):
  ```cpp
  void Player::setUnitsVisionSpied( Bool setting, KindOfMaskType whichUnits, PlayerIndex byWhom )
  {
  #if RTS_GENERALS && RETAIL_COMPATIBLE_CRC
  	// TheSuperHackers @info Retail Generals spies on all units of the player, so whichUnits is not used.
  	...
  #else
  	...
  #endif
  }
  ```
- **One test per condition.** When a function needs the same guarded condition twice, compute
  it once into a local and test that.
- **Only what retail data can reach.** A retail guard covers only the paths retail Generals data
  can take. Behaviour that runs only for a field retail Generals data never sets (a Zero Hour
  INI field) needs no guard; narrow the condition to the rest (#3735):
  ```cpp
  #if RTS_GENERALS && RETAIL_COMPATIBLE_CRC
  	// TheSuperHackers @info Retail Generals data has no NeedsUpgrade, so a duration of 0 still ends spy vision at once for that data.
  	const Bool stayOn = duration == 0 && getSpyVisionUpdateModuleData()->m_needsUpgrade;
  #else
  	const Bool stayOn = duration == 0;
  #endif
  ```
- **A path for each macro.** Every macro in a condition needs the saved field, hashed value or
  message argument it protects (see "Principle").
- **Caller already guards it.** Do not duplicate a guard that the sole caller already enforces
  (`SpyVisionUpdate::onDisabledEdge` needs none because `Object::onDisabledEdge` already guards
  the dispatch loop, #3735).

## Hidden CRC hazards

Look for these even in hunks that look harmless; each one caused a retail mismatch before:

- **Module registrations and name keys.** `addModule()` in `ModuleFactory::init` /
  `W3DModuleFactory::init` interns a name key, which shifts every later key and breaks the CRC
  even if the module is never used, client-side draw modules included. Zero Hour-only modules
  are registered under `#if !(RTS_GENERALS && RETAIL_COMPATIBLE_CRC)` (a82fab89c4 fixed
  d77e26b805). The same applies to any new `NAMEKEY()` interning during startup.
- **Random value calls.** One more or fewer `GameLogicRandomValue` call shifts the sequence.
- **Update timing.** Waking a module one frame earlier or later (171701e80c fixed a7447e5580).
- **Floating point.** Reordered operations, a macro turned into a `constexpr` (VC6 folds them
  differently, 21323414f0), different temporaries.
- **Flags Generals data never sets.** Zero Hour logic that depends on a field or flag absent
  from Generals INI breaks Generals behaviour (82d225acdb fixed the `ShortcutPower` assumption
  from c13e36333d).
- **Stricter parsing** of replays, maps or INI (c5d839eb65).
- **Iteration and evaluation order** of containers, object lists, `&&`/`||` short circuits
  with side effects.
- **Initialization** of members Generals used uninitialized (1b1212f0de).
- **Shared fixes** applied to both games that silently change Generals (26b1ab8b01,
  3f0c898f5d): a Zero Hour change described as a fix is still a Generals behaviour change.

## Style rules

- The copyright line (line 2) is never merged; each game copy keeps its own.
- `#if` not `#ifdef`; `#else` and `#endif` carry no trailing comment.
- Comments only when the reason is not obvious, in the repository's form
  `// TheSuperHackers @info|@todo|@fix|@bugfix <author> <DD/MM/YYYY> <text>` where the
  repository uses it, describing what the code requires now, not its history. Short plain
  sentences: what the code does, and what happens with retail data when that is the reason.
  Reviewers rewrote "Generals data defines the superweapon detected and launched events by their
  legacy names. ... so a legacy detected event defines the Enemy message and a legacy launched
  event defines all three messages." into "Generals INI data uses one event name per superweapon
  for all launches. Copy its settings to the separate Own, Ally and Enemy launch events used by
  the shared code. Map the legacy detected names only to the Enemy events, matching Generals
  behavior." (#3737 `Eva.cpp`).
- Original EA comments (`//Kris: ...`, `// jba`) and commented-out code come over verbatim.
- Remove `RTS_GENERALS` guards elsewhere that the merge makes redundant (df54e43c00).
- Update existing TheSuperHackers notes so they hold for both games ("Generals:64, Zero
  Hour:128", df54e43c00).

## Dependencies

Merges routinely bring along what the merged code needs, in both games and in the same Merge
commit: member declarations and their initialization, enum values plus their name tables and
masks, interface methods, helper functions, includes, `GUICallbacks.h` declarations, CMake
entries for files a merged file now requires (03995d794e enabled `ChallengeMenu.cpp`), link
libraries (36ab560dcc). Bring only what is needed; each piece follows the same categories.

Each piece ends identical in both copies, so reviewers can see the touched functions match.
A guarded Generals branch in a file that stays goes into the Zero Hour copy too (#3735
`Player::setUnitsVisionSpied`, the `Object::xfer` version 9 guard), as long as it needs nothing
Zero Hour lacks; otherwise it stays in Generals and the report names it. `unify.py touched
<files>` lists the functions the merge touched in files that stay, and whether each now matches.
A piece that would leave temporary code in a moved file is not merged this way: its file is
unified first (see "No temporary code in Core" in SKILL.md).
Generals-only callers of renamed functions are updated (3ebaea8159 `friend_calcVisionRange`,
c52fb6a2ac `isLoadingMap`). Widen debug-cheat guards when Zero Hour did
(`defined(RTS_DEBUG) || defined(_ALLOW_DEBUG_CHEATS_IN_RELEASE)`, 330455ee8a).

Compile errors only cover the configuration that is built. Check two things by hand:
- **Code under other conditions.** Merged code inside `RTS_DEBUG`,
  `_ALLOW_DEBUG_CHEATS_IN_RELEASE`, `DUMP_PERF_STATS` and similar blocks must find what it uses
  under the same condition in the other game. 3ebaea8159 merged a `player->buildsInstantly()`
  call under `defined(RTS_DEBUG) || defined(_ALLOW_DEBUG_CHEATS_IN_RELEASE)` and had to widen the
  guards of `Player::buildsInstantly` and `m_DEMO_instantBuild` in Generals to match.
- **Uses of guarded declarations.** When the merge puts a declaration under a guard (for example
  Generals-only members under `RTS_GENERALS && RETAIL_COMPATIBLE_DATA`), every use of it in both
  games needs the same guard, or the build breaks once the retail macro is 0. 3ebaea8159 wrapped
  the death sound block of Generals' `Object::onDie` for this. `unify.py uses <name>` finds
  the uses in `Generals/Code`, `GeneralsMD/Code` and `Core`.

## Reference commits

| Commit | What it shows |
|---|---|
| 3ebaea8159 / d6837ff7ad | ThingTemplate merge and move; INI comments, Generals death sounds into Zero Hour, `RETAIL_COMPATIBLE_DATA` |
| 03995d794e | Several logic files at once, `!(RTS_GENERALS && RETAIL_COMPATIBLE_CRC)`, empty Generals branch, dependency pieces |
| 4990ca9338 | Drawable/Locomotor, xfer version chain, Generals defaults for new fields |
| 7a6548becc | Map data chunks, `RETAIL_COMPATIBLE_DATA` writers |
| b2abc53de1, 80f537bd24 | Pathfinder, `RETAIL_COMPATIBLE_PATHFINDING` |
| c13e36333d, 2c3b2ca4b6 | ControlBar, legacy names, missing strings |
| df54e43c00 | KindOf additions, parse-time remap, redundant guard removal |
| 36ab560dcc / fbcc7b92c3 | Shell merge and a move that needed link library changes |
