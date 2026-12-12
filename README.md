# Hunter Tool

A toolbox for *theHunter: Call of the Wild* on Windows. **Single player only.**

- **Cheats** that work live while you play: add money, experience, skill points, perk points and
  weapon score (or reset them to 0), unlimited health, unlimited ammo, no sway, instant cooldown,
  more tents and stands (placing them doesn't use them up), more carry capacity, super speed
  (2× to 50×), walk on water, animals that ignore you, freeze animals, and bring animals to a spot.
- **Great Ones & Diamonds**: turn the animals of a reserve in your save into Great Ones, diamonds
  and rare fur colors. Every change can be undone, one by one and in any order.
- **Population**: how many animals of each species are on a reserve right now, with Great Ones,
  diamonds, rare furs, animals waiting to respawn and hunting pressure. Updates by itself whenever
  the game saves. A replacement log shows which animal the game spawned for each one you harvested.
- **Field Guide**: need zone times, senses and fur odds for every species on every reserve, plus how
  respawns, hunting pressure, diamonds, Great Ones and furs work. Values come from the game's own
  files; every fact says where it comes from.

Hunter Tool backs up your saves before it changes anything, and every change is written to a change
log. You find both in `Documents\Hunter Tool`.

## Requirements

- Windows 10 or 11
- *theHunter: Call of the Wild* from **Steam** (tested) or the **Epic Games Store** (detected, not
  tested yet, see below)

## Download and start

1. Open the [latest release](https://github.com/Slash561/hunter-tool/releases/latest) and download
   **Hunter-Tool-x.y.z.zip** (under *Assets*).
2. Unpack the zip anywhere, for example to your desktop or `Documents`.
3. Double-click **Hunter Tool.exe** in the unpacked folder. To start it more easily next time,
   right-click the exe and choose *Send to › Desktop (create shortcut)*.

No installation, no admin rights and no Python needed.

Windows may show *"Windows protected your PC"*, because the app is not signed by a known publisher.
Click **More info**, then **Run anyway**. Some antivirus programs also warn about tools that change
another program's memory, which is what the cheats do.

**Update:** close Hunter Tool, delete the old folder and unpack the new version. Your backups and
logs in `Documents\Hunter Tool` stay.

**Uninstall:** delete the folder. Delete `Documents\Hunter Tool` too if you don't need your backups
and logs.

## How to use it

**Cheats**

1. Start the game and load a single-player save. Wait until you are standing in the reserve.
2. In Hunter Tool, open **Cheats** and click **Connect**.
3. Use the buttons and switches. **Undo** takes back the last change to a value.

Cheats stay on while Hunter Tool is open or minimized. Closing Hunter Tool turns everything off.
After turning off **Animals Ignore You**, reload your save (Main Menu → Continue), otherwise some
animals keep ignoring you.

**Great Ones & Diamonds**

1. **Close the game.** It only reads the animals when it loads a reserve and would overwrite the
   change the next time it saves.
2. Choose the reserve, the species, how many Great Ones and diamonds you want, and fur colors.
3. Click **Apply**, then start the game and load the reserve.

Diamonds are only offered where the game allows them. For example, gray wolf females can only reach
silver, so Hunter Tool gives them the best rating that is possible.

**Population**

Open **Population** while you play. It shows the reserve the game saved last and updates every time
the game saves: when you shoot, harvest or go to the main menu (not when you sleep). It only reads
your save.

While Hunter Tool is running it also keeps a **replacement log**: for every harvested animal it notes
the replacement the game spawned, and shows whether replacements tend to be heavier, and how many
diamonds, Great Ones and rare furs were among them. The log is kept in
`Documents\Hunter Tool\Replacement log`.

**Field Guide**

Choose a reserve and a species to see its daily need zone schedule, how well it sees, hears and
smells, and the chance of every fur. **Game Mechanics** explains respawns, hunting pressure, need
zones, diamonds, Great Ones, furs and senses. Each fact is labeled: *Game files* (exact values from
the game), *Game help* (quoted from the game), *Observed* (seen in saves or tested in the game) or
*Player reports* (not confirmed). **How the Cheats Work** explains what each cheat changes.

## Steam, Epic Games and other stores

| Store | Status |
|---|---|
| **Steam** | Fully supported and tested. |
| **Epic Games Store** | Supported: Hunter Tool finds the game through the Epic Games Launcher and the saves in `Documents\Avalanche Studios\Epic Games Store\COTW\Saves`. It is the same game program as on Steam, so the cheats should work too. Not tested yet. |
| **Microsoft Store / Xbox app (PC Game Pass)** | Not supported. That version stores saves in a different, protected format and runs as a protected app. |

You don't need any Steam launch options for Hunter Tool. Those are only needed for mods made with
the COTW Mod Builder.

## Safety

- Use Hunter Tool in **single player only**. Don't connect while you play multiplayer.
- A game update can move the places in the game's memory that Hunter Tool changes. Hunter Tool
  searches for them by pattern, so most updates don't break it. If one does, the affected cheat
  shows "Not available" instead of doing something wrong.

## For developers

To run Hunter Tool from source you need [Python 3.12](https://www.python.org/downloads/) and
[hatch](https://hatch.pypa.io/) (`py -3.12 -m pip install hatch`). Then, in the project folder:

- `hatch run app`: start from source
- `hatch run test`: run the tests
- `hatch run exe`: build the .exe and install it to `%LOCALAPPDATA%\Programs\Hunter Tool`
  (Start menu + desktop)
- `hatch run screenshots`: pictures of all pages in light and dark mode, saved to `screenshots\`
- `powershell -File scripts\release.ps1`: build the download zip in `dist\`; with `-Publish` it also
  creates the GitHub release for the version in `src/hunter_tool/__init__.py`

### Project layout

- `src/hunter_tool/gui.py`: the window (PySide6)
- `src/hunter_tool/game.py`: finds the game (Steam, Epic Games) and the saves
- `src/hunter_tool/memory.py`: reads and writes the memory of the running game
- `src/hunter_tool/live.py`, `player.py`, `stealth.py`, `animals.py`: the cheats
- `src/hunter_tool/population.py`, `adf.py`: reads and changes the animal populations in the save
- `src/hunter_tool/census.py`: counts the animals of a reserve (Population page)
- `src/hunter_tool/respawns.py`: the replacement log (Population page); `scripts/replacements.py`
  reads old save backups into it and lists it
- `src/hunter_tool/guide.py`: Field Guide data and texts; `data/game_data.json` is made by
  `scripts/make_game_data.py` from the game files (run it again after a game update)
- `src/hunter_tool/theme.py`: colors and styles (light and dark mode)

### Credits

- Animal data from the game files, extracted with the COTW Mod Builder - Revived (MIT). Medal thresholds
  and difficulty levels from [RyMaxim/apc](https://github.com/RyMaxim/apc) (MIT, Copyright (c)
  2018-2019 Krzysztof Kamieniecki, (c) 2024-2025 Ryan Maxim). The fur formula follows apc.
- Some cheat locations are based on the freely shared Cheat Engine table by Face007 (VGTimes,
  January 2026). Everything else was researched for this project.
- Design rules from [dickwu/apple-design-skill](https://github.com/dickwu/apple-design-skill) (MIT).

## License

Hunter Tool is released under the [MIT License](LICENSE). Parts are based on other MIT-licensed
projects; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

*theHunter: Call of the Wild* is a trademark of its owners. Hunter Tool is a fan project and is not
affiliated with or endorsed by Expansive Worlds or Avalanche Studios.
