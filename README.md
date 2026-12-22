# DOUGSETExpeditiontracker

Track runes in Expedition for POE2.

A small always-on-top window for Path of Exile 2 (Windows). It reads the **Runeshape Combinations** panel, and when
you click a combination it lists the rune with the spikes on top: the one that carries on to the next Remnant.

## Start

1. Download [ExpeditionTrackerSetup.exe](https://github.com/CodeShaunP/DOUGSETExpeditiontracker/releases/latest/download/ExpeditionTrackerSetup.exe)
   and open it. Windows may say "Windows protected your PC", because the program isn't signed: click **More info**, then
   **Run anyway**.
2. Set the game to **Windowed Fullscreen**. Nothing can draw over exclusive fullscreen.
3. Start **Expedition Tracker** from the Start menu.

Drag the window by its title, somewhere that doesn't cover the panel.

The tracker looks for a new version when it starts and once an hour, and shows **Update now** when there is one. Nothing
is installed until you click it. **Settings** has **Check for updates**. An update keeps your list, names and settings.

## Use

- Open a Remnant and click a combination. Its carried rune is added with a picture of the reward.
- Click another combination in the same panel to change the choice. This also works if you close the panel and
  reopen it within a minute.
- Runes the tracker knows are named automatically. For any other, click **Name this rune** once; the name is
  remembered. Click a name to change it. Only runes without a name are shown as a picture.
- The table beside the list shows the runes you still **need** on the left and the ones you **have**, carried in this
  expedition, on the right. Purple runes have purple names. **Hide table** makes the window small again. The runes and
  their order are in `runelist.py`.
- Beside each loot is its price on [poe.ninja](https://poe.ninja/poe2/economy), for the whole stack: in divine orbs from
  1 divine up, else in exalted orbs. Choose the league under **Settings**. "no price" means poe.ninja doesn't list the
  item in that league. Random rewards like "Unique Sword" get no price.
- **Map total** at the bottom adds up the loot in the list, everything since **New expedition**: whole divine orbs and
  the rest in exalted orbs. Loot without a price is counted beside it, not added.
- While the panel is open, the same prices are drawn on the game beside every reward: the whole stack, then one of it.
  Clicks go through them to the game. **Settings** can turn them off.
- **✕** on a line removes it. **New expedition** clears the list and the table but keeps the names.
- Clicking **Traverse** on the atlas does the same as **New expedition**, so every new map starts with an empty list.
  The bottom line of the window says so for a few seconds. This needs the game in English.

The list, names and settings are saved in `%LOCALAPPDATA%\Expedition Tracker`, so closing the overlay loses nothing.
Uninstalling leaves that folder.

## Good to know

- Prices come straight from poe.ninja, at most once an hour, and are kept on disk. poe.ninja asks apps with many
  users to fetch prices through a server of their own, so set one up before sharing this widely.
- It only takes screenshots and notices left clicks. It never sends input to the game or reads its memory.
- The gold outline around the combination under the mouse can hide its spikes. The carried slot is the same for every
  combination of a Remnant, so it is then taken from the other rows.
- Some combinations have fewer runes than that slot and carry nothing; those say "No rune carried".
- Any click inside a combination's box counts as choosing it.
- The first time you open the panel at an unusual resolution it can take several seconds to find the size.
  The bottom line of the window says when it is reading combinations.
- HDR can wash out the colors in screenshots. If nothing is found, try with HDR off.
- If the game runs as administrator, run the tracker as administrator too, or it won't see your clicks.
- If something goes wrong, `log.txt` in the folder with the list may say why.

## Run it from the code

With Python 3.10 or newer from [python.org](https://www.python.org/downloads/), double-click `run.bat`. The first start
downloads what it needs. This copy keeps its list in `data` and is updated with git.

To check a saved screenshot without the game: `run.bat --image screenshot.png --data test-data`

## Teach it more runes

Crop a screenshot (from a 2560x1440 game) to one row of runes, then give their names from left to right:

    .venv\Scripts\python learn.py row.png Celestial Wisdom Protective

Each rune is saved as a small picture in `assets/runes`, named after the rune. Runes it already knows are skipped, and
nothing is saved if a name doesn't fit the picture. Restart the overlay to use the new names.

## Release a new version

Raise the number in `VERSION` in a pull request. Once that is merged to `main`, GitHub builds the installer, tries it on
Windows and publishes it as a release, and installed copies offer it. Merges that leave the number alone release nothing.
Every pull request builds an installer too, to download from its checks. `packaging` has the parts for this.

## Tests

    pip install -r requirements.txt pytest
    python -m pytest tests
