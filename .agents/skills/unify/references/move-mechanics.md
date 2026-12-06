# Move mechanics

What a `unify(<scope>): Move <what> to Core` commit contains, and what `unify.py move` does.

## Shape of a move commit

- The GeneralsMD copy is renamed into `Core/` at the same relative path, **100% similarity**:
  `rename {GeneralsMD/Code => Core}/GameEngine/...`. Core files therefore carry the Zero Hour
  copyright line. The file content is never edited in a move commit.
- The Generals copy is deleted in the same commit (`e5c486be14` forgot two, `848f689d30` cleaned
  up). A file that exists in one game only is moved from that game (`unify_move_file`).
- In each of the three source lists the file's entry is toggled:
  - `Generals/Code/<dir>/CMakeLists.txt` and `GeneralsMD/Code/<dir>/CMakeLists.txt`: `#` is
    prepended, giving `#    Include/Common/ThingTemplate.h`;
  - `Core/<dir>/CMakeLists.txt`: the pending `#    Include/...` (or `    #name.cpp` in library
    lists) loses its `#`.
  Entries are never added or deleted; the Core lists already hold every file as a commented
  entry. If one is missing, `move` stops and you add the commented entry in sorted position by
  hand, then run it again.
- One block of already-commented calls is appended to `main()` of
  `scripts/cpp/unify_move_files.py`, before `    return`, followed by a blank line. It is the
  history of what was moved, for example:
  ```
      #unify_file(Game.ZEROHOUR, "GameEngine/Include/Common/ThingTemplate.h", Game.CORE, "GameEngine/Include/Common/ThingTemplate.h")
  ```
  `unify_file` / `unify_move_file` take paths whose first folder holds the CMakeLists
  (GameEngine, GameEngineDevice); the `_lib` variants use the CMakeLists in the file's own folder
  (`Libraries/Source/WWVegas/WW3D2/...`).
- Body empty. Title names the files or the group: `Move AIPathfind.h and AIPathfind.cpp to
  Core`, `Move INI parser files to Core`, `Move DamageFX, Dict, ... to Core`.

## Differences from unify_move_files.py

`unify.py move` performs the same steps but:
- matches the CMake entry exactly instead of by substring (in WW3D2, `mesh.h` is a substring of
  `dynamesh.h` and `mapper.h` of `matrixmapper.h`);
- never produces `##`, never strips a `#` from a line that only mentions the path, leaves
  annotated lines such as `#Include/Common/simpleplayer.h # unused` alone;
- checks every precondition for all files (copies identical except the copyright line, entries
  found exactly once, Core target absent) before changing anything;
- uses `git mv` / `git rm` and stages the result;
- reports other lines that mention the path (precompiled headers, include directories) and
  game files that include a moved file by bare name.

## Extras a move may need

Only edits the move forces belong in the move commit; anything else goes into the merge commit.

- **Bare-name includes in library folders.** Files staying in a game's WW3D2 folder that did
  `#include "ww3d.h"` stopped compiling once `ww3d.h` lived in Core; they were changed to
  `#include "WW3D2/ww3d.h"` (c830622d13). `unify.py status` and `move` list such files as hazards.
- **Link libraries.** Moving Shell needed `core_profile_legacy` / `core_debug` linked from the
  Core interface library and removed from the game Main and tool CMakeLists (fbcc7b92c3).
- **Include directories / precompiled headers.** Moving PreRTS needed the commented
  `#    Include/Precompiled` include directory in Core enabled (c95cf1c11f).
- No `.dsp`, `.vcxproj` or `.sln` files exist; CMake is the only build description.

## Checks after the move

- `unify.py check <files> --moved`: Core copy present, both game copies gone, game entries
  commented, Core entry active, and the staged (or last committed) change records the Core file
  as `R100`.
- `git show -M --stat` (or `git diff --cached -M --stat`): every moved file must show as a 100%
  rename; anything below 100% means the file was edited and must be fixed.
- Both full builds.
