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

Drag the window by its title, somewhere that doesn't cover the panel. It opens there again next time. **—** minimizes it to the taskbar; click it there
to bring it back. It keeps tracking meanwhile, and prices, marks and ranks stay on the game screen.

The tracker looks for a new version when it starts and once an hour, and shows **Update now** when there is one. Nothing
is installed until you click it. **Settings** has **Check for updates**. An update keeps your list, names and settings.

## Use

- Open a Remnant and click a combination. Its carried rune is added with a picture of the reward.
- Click another combination in the same panel to change the choice. This also works if you
  come back to the Remnant later: it is known by its runes, and by its place while the map is followed.
- Runes the tracker knows are named automatically. For any other, click **Name this rune** once; the name is
  remembered. Click a name to change it. Only runes without a name are shown as a picture.
- The table beside the list shows the runes you still **need** on the left and the ones you **have**, carried in this
  expedition, on the right. Purple runes have purple names. **Hide table** makes the window small again. The runes and
  their order are in `runelist.py`.
- Beside each loot is its price on [poe.ninja](https://poe.ninja/poe2/economy), for the whole stack: in divine orbs from
  1 divine up, else in exalted or chaos orbs. Choose which, and the league, under **Settings**. "no price" means poe.ninja doesn't list the
  item in that league. Random rewards like "Unique Sword" get no price.
- **Map total** at the bottom adds up the loot in the list, everything since **New expedition**: whole divine orbs and
  the rest in exalted or chaos orbs. Loot without a price is counted beside it, not added.
- While the panel is open, the same prices are drawn on the game beside every reward: the whole stack, then one of it.
  Clicks go through them to the game. **Settings** can turn them off.
- With the game's see-through map open over the middle of the screen, every picked Remnant gets a gold ring on it with
  the names of its carried runes, so you can plan your path. The marks move with the map, and clicks go through them.
  They hide while the map isn't found or the game is paused, and the bottom line of the window says why none show. **Hide marks** hides them until you click **Show marks**, and remembers new picks
  meanwhile. **Settings** lets you choose a key for that, which works while the game is in front, and can turn the marks
  off altogether.
- Explosives are remembered on that map as they are placed, also when their symbols are out of sight. Once they are
  detonated, the map shows them numbered in their order with arrows from one to the next, instead of the rings. Under
  **Settings** the order can also be shown always or never. The see-through map has to be open while placing them.
- On the atlas, the **Uncharted Waters** box gets a rank from S (best) to D beside each island rumour, so you can pick
  where to use a logbook. "?" is a rumour without a rank. **Rumour ranks**, at the bottom right of the window, opens a
  table with the zone behind each rumour and why it has its rank. The table is in `rumours.py`, and **Settings** can
  turn the ranks on the game screen off. They need the game in English.
- Picking a combination with the **Bloodletting** rune, carried or not, shows a red warning at the top of the game for 8
  seconds, and a red mark on its line in the list. Pick another combination of the Remnant to change it. Choose other
  runes to warn about under **Settings**.
- **✕** on a line removes it. **New expedition** clears the list and the table but keeps the names.
- Clicking **Traverse** on the atlas does the same as **New expedition**, so every new map starts with an empty list.
  The bottom line of the window says so for a few seconds. This needs the game in English.

The list, names and settings are saved in `%LOCALAPPDATA%\Expedition Tracker`, so closing the overlay loses nothing.
Uninstalling leaves that folder.

## Party mode

Everyone in a party sees the same list, table and map total, and changes show up within a second.

- The one who opens the maps clicks **Party**, then **Create party**, and gives the others the code. The party starts
  with that person's list.
- The others click **Party**, type the code and click **Join**. Their own list comes back when they leave.
- Anyone can add, change or remove lines. A Remnant counts once, whoever clicks in it: the last choice stays.
- Only the host, who created the party, starts a new expedition, with **Traverse** or the button.
- The runes the host chose to warn about count for everyone: whoever picks one, carried or not, the whole party gets the
  red warning. Your own runes are added to them on your screen. Everyone needs version 1.9.0 or newer for this.
- Without a connection your own tracker keeps working, and your changes are sent once it is back.
- Remnants picked by the others are marked on your map too. That needs some of the same walls on both maps: a mark
  shows up once you have explored around that Remnant, and is left out while its place isn't certain.
- The host's explosives, and their order once detonated, show up on everyone's map in the same way. Everyone needs
  version 1.10.0 or newer for this.
- What is sent are names of runes and loot, places of explosives, and for the marks a tiny outline of the map's walls around the Remnant.
  Never screenshots or names of people. A code stops working when nobody used it for 7 days.

The trackers meet at a small relay on Cloudflare. `relay/README.md` tells how to put one online; its address goes in
`RELAY` in `party.py`. Without an address there is no Party button and there are no prices. To try another relay:
`run.bat --relay http://localhost:8787`

## Good to know

- Prices come from poe.ninja through the relay, which keeps one copy for everyone, as poe.ninja asks. The copy is
  renewed when a tracker wants it and it is an hour old. Your tracker also keeps the prices on disk.
- A mark goes on the Remnant icon nearest to you when you pick. If the map wasn't open shortly before, there is no
  mark. The tracker learns the map from its lines while you walk, so right after you enter an area it takes a few steps.
- It only takes screenshots and notices left clicks and the key you chose. It never sends input to the game or reads
  its memory.
- The gold outline around the combination under the mouse can hide its spikes. The carried slot is the same for every
  combination of a Remnant, so it is then taken from the other rows.
- Some combinations have fewer runes than that slot and carry nothing; those say "No rune carried".
  The same goes for a Remnant that stands alone, where no rune has spikes.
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
