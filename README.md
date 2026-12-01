# PSL 2027 Draft & Auction System

This is a Python and SQLite project for running a PSL-style player draft and a simulated season. You can use the Tkinter desktop app or a text menu. Both use the same database and business logic.

The included database contains player career data, plus the eight teams and their demo accounts. The project uses Python's standard library for normal use; you do not need to install a database server or third-party packages.

## Get started

Use Python 3.10 or later:

```text
python gui.py
```

For the text interface, run:

```text
python app.py
```

The database, `psl.db`, is included. Demo accounts are set up in it; change their passwords from the account menu before using the app beyond a demonstration.

You can open multiple GUI windows and log in as different teams in each one. The auction screen refreshes regularly, so each window can see bids from the others.

## Screenshots

These screenshots show the main screens in the app. A few were taken during setup, before an auction or season had started, so their tables are empty.

<table>
  <tr>
    <td width="50%" valign="top"><strong>Player browser</strong><br><img src="images/player-browser.png" alt="Player browser showing ratings, tiers, and player statistics" width="100%"><br>Browse, filter, and compare players by rating, tier, and stats.</td>
    <td width="50%" valign="top"><strong>Teams</strong><br><img src="images/team-overview.png" alt="Team overview with squad, Platinum count, budget, and ratings" width="100%"><br>See each team's budget, squad size, Platinum count, and ratings.</td>
  </tr>
  <tr>
    <td width="50%" valign="top"><strong>Draft control</strong><br><img src="images/draft-control.png" alt="Commissioner draft controls and editable league rules" width="100%"><br>The commissioner manages draft phases, bot teams, and setup rules here.</td>
    <td width="50%" valign="top"><strong>Auction room</strong><br><img src="images/auction-room-dark.png" alt="Dark mode auction room before the auction begins" width="100%"><br>The auction dashboard brings the current round, activity, and recent sales together.</td>
  </tr>
  <tr>
    <td width="50%" valign="top"><strong>Squad view</strong><br><img src="images/squad-view-light.png" alt="Team squad view with purse and squad limits" width="100%"><br>Track purse, squad size, Platinum slots, and acquired players.</td>
    <td width="50%" valign="top"><strong>Season</strong><br><img src="images/season-dashboard.png" alt="Season screen with schedule controls and match tabs" width="100%"><br>Set the schedule and manage fixtures, standings, team ratings, and injuries.</td>
  </tr>
  <tr>
    <td width="50%" valign="top"><strong>Add player / T20 stats</strong><br><img src="images/add-player-t20-stats.png" alt="Admin screen for adding players and entering T20 career statistics" width="100%"><br>Add a debutant or enter an established player's whole-T20 career.</td>
    <td width="50%" valign="top"><strong>Register a player</strong><br><img src="images/register-player-dark.png" alt="Team screen for registering a new Emerging player" width="100%"><br>Teams can add eligible new players, who enter the pool as Emerging.</td>
  </tr>
  <tr>
    <td width="50%" valign="top"><strong>SQL playground</strong><br><img src="images/sql-playground.png" alt="Read-only SQL playground with query results" width="100%"><br>Run read-only queries and inspect the live database.</td>
    <td width="50%" valign="top"><strong>Name history</strong><br><img src="images/rename-history-dark.png" alt="Team and player renaming screen with history" width="100%"><br>Renames are recorded so previous names remain searchable.</td>
  </tr>
  <tr>
    <td width="50%" valign="top"><strong>Light theme</strong><br><img src="images/login-light.png" alt="PSL 2027 login screen in light mode" width="100%"><br>The login screen includes team shortcuts and theme controls.</td>
    <td width="50%" valign="top"><strong>Dark theme</strong><br><img src="images/login-dark.png" alt="PSL 2027 login screen in dark mode" width="100%"><br>Theme choice is available before login and remembered by the app.</td>
  </tr>
</table>

## Match data

The included database was upgraded from career totals. Some figures that need individual innings, such as best bowling, 4- and 5-wicket hauls, ducks, and not-out best scores, may show as unavailable. To calculate those figures, rebuild the database from the Cricsheet PSL JSON files:

1. Download the PSL files from [Cricsheet](https://cricsheet.org/downloads/psl_json.zip) and extract them to a folder.
2. Run:

   ```text
   python load_data.py <folder_with_json_files>
   ```

The loader uses the existing database to carry over registered players, name history, team names, account passwords, and rule values. The draft returns to setup. Add `--fresh` if you want to start with a clean database instead.

## Player ratings and tiers

Each established player has a batting index and a bowling index, each scored from 0 to 100. Criteria and their weights are stored in `rating_criteria`. A criterion earns zero at its poor mark and its full weight at its excellent mark, with a straight-line scale between the two. For stats where lower is better, such as economy, the excellent mark is lower than the poor mark.

Rate stats only count after a minimum sample size. If a statistic is unavailable for everyone in the database, that criterion is left out and the remaining weights are scaled to the index. This avoids penalising players when the source data cannot support a comparison.

| Batting criterion | Weight | Poor mark | Excellent mark | Minimum sample |
|---|---:|---:|---:|---:|
| Career runs | 30 | 0 | 2,500 | None |
| Strike rate | 20 | 110 | 155 | 250 balls faced |
| Batting average | 20 | 15 | 40 | 250 balls faced |
| 50+ scores | 15 | 0 | 20 | None |
| Hundreds | 5 | 0 | 3 | None |
| Best score | 10 | 30 | 100 | None |

| Bowling criterion | Weight | Poor mark | Excellent mark | Minimum sample |
|---|---:|---:|---:|---:|
| Career wickets | 35 | 0 | 120 | None |
| Economy | 15 | 10.0 | 7.0 | 50 overs |
| Bowling average | 15 | 35 | 18 | 50 overs |
| Bowling strike rate | 10 | 28 | 14 | 50 overs |
| Best figures | 10 | 2 wickets | 5 wickets | None |
| 4-wicket hauls | 7 | 0 | 4 | None |
| 5-wicket hauls | 8 | 0 | 2 | None |

The overall rating is the higher index plus 30% of the lower one. That gives genuine all-rounders credit for both skills. The player card's “Earned by” label shows whether batting, bowling, or both contributed most.

Players can qualify for a tier in either of two ways: by their PSL rating rank, or by their whole-T20-career rating. The better tier is used; T20 data does not push a player down.

| Tier | PSL rating rank | Whole-T20 rating | Base price | Retention price |
|---|---:|---:|---:|---:|
| Platinum | 1-24 | 88 or higher | 8 Cr | 12 Cr |
| Gold | 25-60 | 58 or higher | 4 Cr | 8 Cr |
| Silver | 61-112 | 38 or higher | 2 Cr | 4 Cr |
| Emerging | Everyone else, including new entries | - | 0.5 Cr | 1 Cr |

The rank ranges and T20 thresholds are defaults held in `tier_rules`; the commissioner can change them during setup. The Platinum limit is three per team, so a team cannot simply buy every top-ranked player.

### Whole-T20 career data

`data/t20_career_cricinfo.json` contains T20 career figures for 38 established players, covering T20 internationals and leagues. The file keeps source links, dates, and the original source rows alongside the parsed numbers. The supplied figures were checked for internal consistency and are dated through 1 December 2026.

The `t20_career_stats` table has checks for impossible combinations of career statistics. A player with only a short PSL record can therefore be rated using a broader T20 career. New entries are always Emerging and cannot be given career stats. Like other rating settings, T20 data can only be changed during setup.

An admin can add an established player or enter, correct, or remove a player's T20 stats from the **Add player / T20 stats** screen. A not-out best score can be entered with an asterisk, for example `120*`.

## Draft and auction

The draft moves through setup, retention, auction, and completed phases.

1. The commissioner opens the retention phase. Each team can retain up to three eligible players who played for it in PSL 2025 or 2026. The tier's retention price comes out of the team's purse. Retentions can be undone before the auction begins.
2. The auction runs in rounds. Each team can acquire one player per round. Nomination rotates among the teams still waiting to pick.
3. Teams raise the bid by at least 0.25 Cr or pass. When the price changes, a previous pass no longer applies. A lot nominated by a bot team waits for human teams that can still afford to bid.
4. The draft ends when squads are full or a team has reached the minimum squad size and cannot afford another player.

Each team starts with a 100 Cr budget and must finish with 16-20 players. A reserve is kept so a team cannot spend money it still needs to reach the minimum squad size. A player can belong to only one squad.

These rules are enforced in the database, not just in the screens. Constraints, indexes, and triggers check squad size, Platinum limits, prices, budgets, retentions, bids, and phase changes. Auction money is stored as integer lakh (100 lakh = 1 crore) to avoid floating-point rounding.

Teams can register up to two debutants each before the auction. The admin can also register new players. They start in Emerging and enter the player pool.

Admins can rename players or teams, and a team owner can rename their own team. Triggers save each change to `player_name_history` or `team_name_history`. Searches can still find a player by a previous name.

## The simulated season

Once the commissioner completes the draft, the Season screen can schedule and run PSL 2027:

- Choose a start date, one or two matches per day, and whether each team meets once or twice.
- Confirm 11 fit players per team for each match, or use the auto-pick option. Bot teams choose automatically.
- Simulate matches ball by ball. Player skill, experience, innings phase, and the required rate when chasing affect outcomes. Bowlers are limited to four overs and cannot bowl consecutive overs.
- Review scorecards, the points table, net run rate, and season leaders. These stats come from the simulated scorecards and do not change real PSL career stats or tiers.
- Record injuries and sign a replacement from the injured player's tier. The database enforces the tier match.
- Play the final and record the winner.

The **Play all remaining** option runs the rest of the season. **Reset season** clears the season results and returns the squads to fit status.

After matches, the app refreshes `season_player_stats`. Use **Save player stats...** in the GUI Season tab, or option `s` in the text season menu, to export:

- `psl_2027_player_stats.csv`, which can be opened in a spreadsheet.
- `psl_2027_player_stats.json`, grouped by team.

Resetting the season clears its saved stats. `test_player_stats.py` checks the saved figures against the scorecards and verifies the exports.

## The “How it works” screen

The GUI's **How it works** tab and the text app's `h` menu explain parts of the system and let you inspect the live database:

- Run example queries, such as a player's rating breakdown.
- Try a rule violation and see the database reject it; the attempted change is rolled back.
- Show the SQL definitions of views and triggers from SQLite's `sqlite_master` catalog.
- Use the SQL playground for `SELECT` queries on a read-only connection.

The schema is a useful place to see SQL in action: DDL defines tables, views, indexes, and triggers; DML changes rows; and SELECT queries calculate stats and ratings. SQLite does not provide SQL `GRANT` and `REVOKE` commands for server-style user permissions. The app handles admin/team roles in Python, while database constraints and triggers enforce data rules.

## Files you'll work with

| File | What it does |
|---|---|
| `schema.sql` | Defines the SQLite tables, views, indexes, and triggers. This is where the database structure and most hard rules live. |
| `psl_engine.py` | Handles login, player search and ratings, retentions, auction actions, team rules, renames, bot teams, and SQL helpers. |
| `season.py` | Builds the schedule, validates playing XIs, simulates matches, handles injuries and replacements, and exports season stats. |
| `gui.py` | Tkinter desktop interface. |
| `app.py` | Text-menu interface for the same system. |
| `load_data.py` | Reads Cricsheet match JSON, stores match facts, and uses SQL to build career stats. |
| `upgrade_db.py` | Moves an older database to the current schema when raw match files are not available. It keeps selected data and resets the draft. |
| `security.py` | Hashes and verifies passwords with PBKDF2-HMAC-SHA256 and a per-password salt. |
| `explain.py` | Supplies the content shown in the “How it works” screen and menu. |
| `data/t20_career_cricinfo.json` | Source-linked whole-T20 career data for established players. |
| `test_rules.py` | Exercises database rules, ratings, draft and auction workflows, and season behavior using a temporary database copy. |
| `test_player_stats.py` | Checks saved season stats and CSV/JSON exports. |
| `test_gui.py` | Drives the real Tkinter windows to check GUI workflows. |
| `psl.db` | The included, ready-to-use SQLite database. |
| `gui_settings.json` | Remembers GUI preferences such as dark mode and text size. |
| `psl_2027_player_stats.csv` / `psl_2027_player_stats.json` | Example season-stat export files. |
| `build_exe.bat` / `psl.spec` | Windows PyInstaller build helper and its packaging configuration. |
| `SQL VIVA.md` / `SQL VIVA.pdf` | Short SQL viva notes. |
| `PSL Project Structure and SQL Viva Guide.pdf` | Longer walkthrough of the project and its SQL viva topics. |

## Tests

Run the database and season checks with:

```text
python test_rules.py
python test_player_stats.py
```

The GUI test needs Tkinter and a display:

```text
python test_gui.py
```

On a headless Linux machine, run the GUI test with `xvfb-run python3 test_gui.py`.
The automated tests use temporary database copies, so they do not overwrite the included `psl.db`.

## Build a Windows executable

On Windows with Python 3.10 or later and Tcl/Tk available, run `build_exe.bat`, or use:

```text
python -m pip install pyinstaller
pyinstaller --noconfirm --clean psl.spec
```

The executable is written to `dist\PSL2027.exe`. On its first run, it creates a writable `psl.db`, `gui_settings.json`, and `exports` folder beside itself so that changes persist between runs.
