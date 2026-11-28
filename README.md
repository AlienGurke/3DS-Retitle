# 3DS-Retitle

Give a 3DS game or mod its own title ID, so it can be installed **next to the original**
(e.g. a Pokémon Omega Ruby mod next to Omega Ruby itself, both on the same HOME Menu).

```
retitle3ds "Pokemon Sigma Ruby.cia" "Pokemon Sigma Ruby (ID 000400000E11C600).cia" --tid 000400000E11C600 --name "Pokémon Sigma Ruby"
```

The title ID here is only an example – pick your own (see [Usage](#usage)), and give every
game or mod you retitle a different one.

Works with decrypted `.cia` and `.3ds` files. The input is never changed; the result is a new
file you install as usual (FBI, custom-install, …). Needs a 3DS with custom firmware (Luma3DS).

**Download:** [latest release](https://github.com/AlienGurke/3DS-Retitle/releases/latest) –
`retitle3ds.exe` for Windows, or `retitle3ds.py` for any system with Python 3.8+.

## Why

This started with *Pokémon Rascal Ruby*, a German-language fan project based on the Omega Ruby mod
*Pokémon Rising Ruby*, originally made for the Swiss YouTuber Sephiron. The goal was simple:
have Rascal Ruby and the normal Omega Ruby side by side on the HOME Menu, each with its own
save. With a new title ID, the game ran fine in an emulator, but on a real 3DS it only showed the "Nintendo 3DS" logo and then a black screen.

Others hit the same wall before. The author of the Omega Ruby mod *Pokémon Sigma Ruby* tried to
give it its own title ID, but this
["resulted in black screens after the "Nintendo 3DS" animation"](https://gbatemp.net/threads/release-pokemon-sigma-ruby-pokemon-omega-ruby-romhack.428316/),
and Sigma Ruby is released with Omega Ruby's ID, replacing the original game.

As far as I could find, there was no documented fix for this. The tool changes three
things; the one that makes the difference on real hardware is the last:

| What | Where | Why it matters |
|---|---|---|
| Title ID | NCSD/NCCH header, exheader (jump ID, ACI program ID); TMD and ticket of a CIA | the obvious part |
| "SD application" flag | exheader byte `0x0D`, bit 1 | Installed titles have it, a `.3ds` dumped from a game card does not. It is set so that a cartridge dump looks like an installed title. On its own it did not fix the black screen. |
| Unique ID in `static.crr` | RomFS `/.crr/static.crr`, body offset `0x340` | Games that load code modules (`.cro`, e.g. Pokémon X/Y, ORAS, Sun/Moon, Ultra Sun/Ultra Moon) register them with the system's RO service using this file, which contains the original title's unique ID. **This is the fix:** with the new title ID written there, the game starts. |

What we observed: with the title ID changed and the SD flag set, the Rosalina debugger showed the main thread
of the game in an endless loop during startup, right after one of its initialization calls
had failed. After writing the new ID into `static.crr`, the game started normally. The likely
explanation is that RO checks this ID against the running title; Azahar evidently does not,
which is why the unchanged file runs there.

`retitle3ds` makes all three changes, optionally sets the game's name (stored in its icon and
shown on the HOME Menu, in the Activity Log, in Data Management, FBI, Checkpoint …), and
recomputes every hash covering the changed bytes (exheader, ExeFS, all three RomFS IVFC
levels, TMD content hash). Signatures are not redone, which is why custom firmware is needed
(it worked with Luma3DS although the signature of the edited `static.crr` no longer matches).

## Usage

1. Get a **decrypted** `.cia` or `.3ds` of your game or mod. To decrypt your own game, use
   GodMode9 (`CIA image options… → Decrypt file`, or on a game card `Build CIA from file`).
   If a mod comes as a patch (xdelta etc.), apply it first, as its author describes. If the
   patch fails with "checksum mismatch", it was made for a different form of the game file –
   e.g. the Sigma Ruby patch expects a decrypted CIA that still contains the electronic manual.
2. Pick a new title ID:
   - starts with `00040000` and ends in `00`, e.g. `000400000E11C600`
   - the middle part (unique ID, here `0E11C6`) must be between `00300` and `F7FFF`.
     `F8000` and above is listed as the range for evaluation titles
     ([3dbrew](https://www.3dbrew.org/wiki/Titles)) – stay below it to be safe.
   - it must not be used by another title you have installed – otherwise installing replaces
     that one. This includes other mods you retitled: each one needs its own ID
     (e.g. `0E11C400`, `0E11C600`, `0E11C800`, …). Retail games use small unique IDs (Omega Ruby is `011C4`), so IDs starting with
     `0E` are a safe choice.
3. Run it:
   ```
   retitle3ds IN OUT --tid 000400000E11C600 [--name "Game name"]
   ```
   **Windows, step by step:**
   - download `retitle3ds.exe` from the [latest release](https://github.com/AlienGurke/3DS-Retitle/releases/latest)
     and put it into the folder with your game file
   - open that folder in Explorer, click into the address bar, type `cmd` and press Enter
   - in the black window, type (with your own file names):
     ```
     retitle3ds.exe "My Mod.cia" "My Mod (ID 000400000E11C600).cia" --tid 000400000E11C600 --name "My Mod"
     ```
   - it takes a minute or two for a big game; `done:` means the new file is ready

   Double-clicking the exe does nothing useful – it only opens and closes, because it needs the
   file names. Instead of the exe you can run `python retitle3ds.py …` with Python 3.8+
   (no extra packages).
   Some virus scanners flag executables built with PyInstaller by mistake; the Python script
   is the same program and can be read in full.
4. Install `OUT` like any CIA. The game starts with an empty save. To keep playing an existing
   save, start the game once so it creates its save, then copy the old one over with Checkpoint
   (back up the old title, put the backup into the new title's folder, restore) or with
   GodMode9 (copy `00000001.sav` between the titles' `data` folders, then `Fix CMAC`).

Changing the title ID again later makes it a different title with its own (empty) save –
pick one ID and keep it.

## Tested

On a New Nintendo 3DS XL with Luma3DS:

- *Pokémon Rascal Ruby* (German-language fan project based on Rising Ruby) – where it was found: own ID, next
  to Omega Ruby; an existing save (from the game under its original ID) restored with Checkpoint
  loads and plays on from where it was saved
- *Pokémon Sigma Ruby* – as a second check, on exactly the mod whose author could not get its
  own title ID to work: own ID, next to Omega Ruby and Rascal Ruby

Both are mods of the same game. Reports from other games (working or not) are very welcome –
please open an issue with the game, the title ID you used and what happened.

## Limits

- **Updates and DLC** belong to the original title ID; the retitled game does not load them.
  For a mod that is usually what you want.
- **Online features** are untested. The game still identifies itself to Nintendo's (or a
  replacement's) servers as the original game.
- **`.3ds` output:** install it after turning it into a CIA
  (`makerom -ccitocia OUT.3ds -ignoresign`), or play it directly in Azahar. It is not meant for
  flashcarts – there nothing gets installed, so a separate title ID is not needed anyway.
- **Other games may tie the title ID to more places.** This tool covers the three found in
  Omega Ruby. If a game still stays black, the Rosalina debugger (with GDB from devkitPro)
  shows where it hangs – please open an issue.
- Tested with Luma3DS only.

## Not included

No game data and no decryption: the tool only works on files you provide and that are
already decrypted.

## Credits

Found and written by AlienGurke with the help of Claude Opus 5.5 (Anthropic's AI), tested on
real hardware. Thanks to the makers of Rising Ruby, Rascal Ruby and Sigma Ruby.

## License

GPL-3.0
