"""
PSL 2027 Draft & Auction  -  interactive program

    python app.py

Log in as any team (isl / kar / lhr / mul / pes / que / hyd / rwp) or as the commissioner (admin).
Default passwords are shown in README.md - change them from the menu.
"""
import sys

import explain as X
import psl_engine as E
import season as S
from psl_engine import RuleError, cr

SESSION = {"acct": None, "bots": set()}
PAGE = 20


# ---------------------------------------------------------------- helpers
def ask(prompt=""):
    try:
        return input(prompt).strip()
    except EOFError:
        print()
        raise SystemExit(0)


def pause():
    ask("\n  [Enter] to continue...")


def line(ch="-", n=110):
    print(ch * n)


def header(title):
    print()
    line("=")
    print(f"  {title}")
    line("=")


def trunc(s, n):
    s = str(s)
    return s if len(s) <= n else s[: n - 1] + "~"


def safe(fn, *a, **k):
    """Run an engine call; show rule violations as friendly messages."""
    try:
        return fn(*a, **k)
    except RuleError as e:
        print(f"\n  ✗ {e}")
        return None


def attempt(fn, *a, **k):
    """Like safe(), but returns True/False so void functions can report success."""
    try:
        fn(*a, **k)
        return True
    except RuleError as e:
        print(f"\n  ✗ {e}")
        return False


def dash(v, unknown="-"):
    return unknown if v is None else v


def players_table(data, show_price=False):
    print(f"  {'ID':>4}  {'Player':<30} {'Tier':<9} {'Earned by':<10} {'Rate':>5} {'M':>3} {'Runs':>5} {'SR':>6} "
          f"{'Avg':>6} {'HS':>4} {'50/100':>6} | {'Wk':>3} {'Econ':>5} {'BAvg':>5} {'Best':>5} {'4w/5w':>6}  {'Last team':<16}"
          + ("  Base" if show_price else ""))
    line("-", 156 if show_price else 148)
    for r in data:
        bowled = r["balls_bowled"] > 0
        hauls = f"{dash(r['four_wkt_hauls'], '?')}/{dash(r['five_wkt_hauls'], '?')}" if bowled else "-"
        print(f"  {r['player_id']:>4}  {trunc(r['display_name'], 30):<30} {r['tier']:<9} {trunc('Intl T20' if r['tier_source'] == 'International T20' else r['tier_basis'], 10):<10} "
              f"{r['rating']:>5.1f} {r['matches']:>3} {r['runs']:>5} {r['strike_rate']:>6.1f} {str(dash(r['batting_avg'])):>6} "
              f"{r['best_bat']:>4} {str(r['fifties']) + '/' + str(r['hundreds']):>6} | {r['wickets']:>3} "
              f"{str(dash(r['economy'])):>5} {str(dash(r['bowling_avg'])):>5} {r['best_bowl']:>5} {hauls:>6}  "
              f"{trunc(r['last_team'] or ('NEW' if r['is_new_entry'] else '-'), 16):<16}"
              + (f"  {cr(r['base_price_lakh'])}" if show_price else ""))


def show_tier_legend(conn):
    parts = []
    for t in E.tier_definitions(conn):
        ranks = (f"rated {t['from_rank']}-{t['top_n']}" + (f" or T20 career {t['min_t20_rating']:g}+" if t["min_t20_rating"] is not None else "")
                 if t["top_n"] else "everyone else + new entries")
        parts.append(f"{t['tier']} ({ranks}, base {cr(t['base_price_lakh'])}, retain {cr(t['retention_price_lakh'])})")
    print("  Tiers by rating:  " + "   ".join(parts))


def show_player(conn, player_id):
    p = safe(E.get_player, conn, player_id)
    if not p:
        return
    header(f"{p['display_name']}   [{p['tier']}]" + ("   *NEW ENTRY*" if p["is_new_entry"] else ""))
    print(f"  Role: {p['role'] or '-'}   Bat: {p['batting_style'] or '-'}   Bowl: {p['bowling_style'] or '-'}   "
          f"Born: {p['birth_year'] or '-'}   City: {p['city'] or '-'}")
    print(f"  Matches {p['matches']}  Inns {p['innings']}  Runs {p['runs']}  Balls {p['balls_faced']}  "
          f"SR {p['strike_rate']:.2f}  Avg {p['batting_avg'] if p['batting_avg'] is not None else '-'}  HS {p['high_score']}")
    print(f"  50s {p['fifties']}  100s {p['hundreds']}  4s {p['fours']}  6s {p['sixes']}  Best {p['best_bat']}  "
          f"Ducks {dash(p['ducks'], 'n/a')}")
    print(f"  BOWLING  Wickets {p['wickets']}  Economy {dash(p['economy'])}  Average {dash(p['bowling_avg'])}  "
          f"Strike rate {dash(p['bowling_sr'])}  Best figures {p['best_bowl']}  "
          f"4w hauls {dash(p['four_wkt_hauls'], 'n/a')}  5w hauls {dash(p['five_wkt_hauls'], 'n/a')}")
    print(f"  Base price {cr(p['base_price_lakh'])}   Retention price {cr(p['retention_price_lakh'])}")
    if not p["is_new_entry"]:
        print(f"\n  PSL RATING {p['rating']:g}  (batting index {p['bat_index']:g}, bowling index {p['bowl_index']:g})   "
              f"rank {p['overall_rank']}  ->  {p['psl_tier']}"
              + (f", earned by {p['tier_basis'].lower()}" if p["tier_source"] == "PSL record" else ""))
        for scale in ("batting", "bowling"):
            items = []
            for b in (x for x in p["breakdown"] if x["scale"] == scale):
                if not b["available"]:
                    items.append(f"{b['label']} n/a")
                else:
                    items.append(f"{b['label']} {b['points']:g}/{b['weight']:g}")
            print(f"    {scale:<8} " + ", ".join(items))
    if p["has_t20"]:
        print(f"\n  INTERNATIONAL T20 DATA  (T20Is + T20 leagues worldwide; source: {p['t20_source']}{', as of ' + p['t20_as_of'] if p['t20_as_of'] else ''})")
        print(f"    M {p['t20_matches']}  Runs {p['t20_runs']}  SR {dash(p['t20_strike_rate'])}  Avg {dash(p['t20_batting_avg'])}  "
              f"Best {p['t20_best_bat']}  50s/100s {p['t20_fifties']}/{p['t20_hundreds']}   Wkts {p['t20_wickets']}  "
              f"Econ {dash(p['t20_economy'])}  Best {dash(p['t20_best_bowl'])}  4w/5w {dash(p['t20_four_wkt'])}/{dash(p['t20_five_wkt'])}")
        print(f"    T20 rating {p['t20_rating']:g} (bat {p['t20_bat_index']:g}, bowl {p['t20_bowl_index']:g})  ->  "
              f"{p['t20_tier'] or 'no tier'}" + ("   <- classified on international T20 data" if p["tier_source"] == "International T20" else ""))
    if p["squad"]:
        print(f"  Currently in squad: {p['squad']['name']} ({p['squad']['acquired_via']}, {cr(p['squad']['price_lakh'])})")
    if p["seasons"]:
        print("\n  Season       Team                 M   Runs  Balls  Wkts")
        for s in p["seasons"]:
            print(f"  {s['season']:<12} {trunc(s['team'], 20):<20} {s['matches']:>2} {s['runs']:>6} {s['balls']:>6} {s['wickets']:>5}")
    if p["history"]:
        print("\n  Name history:")
        for h in p["history"]:
            print(f"    {h['changed_at']} UTC  '{h['old_name']}' -> '{h['new_name']}'  (by {h['changed_by']})")


# ---------------------------------------------------------------- browsing
def browse_players(conn, available_only=False, pick=False):
    """Interactive stats browser. With pick=True returns the chosen player id (or None)."""
    f = {"tier": None, "name": None, "role": None, "active_only": False, "sort": "rating", "last_team_id": None}
    page = 0
    while True:
        total = E.count_players(conn, available_only=available_only, **f)
        pages = max(1, (total + PAGE - 1) // PAGE)
        page = min(page, pages - 1)
        data = E.search_players(conn, available_only=available_only, limit=PAGE, offset=page * PAGE, **f)
        header(("AVAILABLE PLAYERS" if available_only else "ALL PSL PLAYERS - career stats") +
               f"   ({total} shown, page {page + 1}/{pages})")
        show_tier_legend(conn)
        flt = [f"{k}={v}" for k, v in f.items() if v and k != "sort"]
        print(f"  Sorted by: {f['sort']}    Filters: {', '.join(flt) if flt else 'none'}"
              + (f"    (only players with {E.SORT_MINIMUM[f['sort']][1]})" if f["sort"] in E.SORT_MINIMUM else ""))
        line()
        players_table(data, show_price=available_only)
        line()
        print("  n/p = next/prev page | t <tier> | s <" + "|".join(E.SORTS) + "> | f <name> | r <role>")
        print("  a = active-only toggle | tm <team id> | c = clear")
        print("  d <id> = player details | x = export CSV" + (" | PICK <id> = choose player" if pick else "") + " | q = back")
        cmd = ask("  > ").split(maxsplit=1)
        if not cmd:
            continue
        c, arg = cmd[0].lower(), (cmd[1].strip() if len(cmd) > 1 else "")
        if c == "q":
            return None
        elif c == "n":
            page = min(page + 1, pages - 1)
        elif c == "p":
            page = max(page - 1, 0)
        elif c == "t":
            f["tier"] = arg.capitalize() if arg else None; page = 0
        elif c == "s" and arg in E.SORTS:
            f["sort"] = arg; page = 0
        elif c == "f":
            f["name"] = arg or None; page = 0
        elif c == "r":
            f["role"] = {"batter": "Batter", "bowler": "Bowler", "all-rounder": "All-rounder",
                         "wicketkeeper": "Wicketkeeper"}.get(arg.lower()); page = 0
        elif c == "a":
            f["active_only"] = not f["active_only"]; page = 0
        elif c == "tm":
            f["last_team_id"] = int(arg) if arg.isdigit() else None; page = 0
        elif c == "c":
            f.update(tier=None, name=None, role=None, active_only=False, last_team_id=None); page = 0
        elif c == "d" and arg.isdigit():
            show_player(conn, int(arg)); pause()
        elif c == "x":
            path = arg or "psl_players_export.csv"
            n = E.export_players_csv(conn, path, available_only=available_only, sort=f["sort"],
                                     **{k: v for k, v in f.items() if k != "sort"})
            print(f"  Exported {n} players to {path}")
        elif c == "pick" and pick and arg.isdigit():
            return int(arg)
        else:
            print("  (unknown command)")


# ---------------------------------------------------------------- teams
def show_teams(conn):
    header("TEAMS")
    print(f"  {'ID':>2}  {'Team':<52} {'Squad':>5} {'Plat':>4} {'Ret':>3}  {'Budget left':>12}  {'Max next bid':>12}")
    line()
    for t in E.all_teams(conn):
        print(f"  {t['team_id']:>2}  {trunc(t['display_name'], 52):<52} {t['squad_size']:>5} {t['platinum_count']:>4} "
              f"{t['retained_count']:>3}  {cr(t['budget_remaining_lakh']):>12}  {cr(E.spendable(conn, t['team_id'])):>12}")


def show_squad(conn, team_id):
    t = E.team_summary(conn, team_id)
    header(f"{t['display_name']}   [{t['short_code']}]")
    st = E.draft_state(conn)
    print(f"  Budget left: {cr(t['budget_remaining_lakh'])}   |   Squad {t['squad_size']}/{E.rule(conn, 'squad_max')} "
          f"(min {E.rule(conn, 'squad_min')})   |   Platinum {t['platinum_count']}/{E.rule(conn, 'max_platinum')}   |   "
          f"Retained {t['retained_count']}/{E.rule(conn, 'max_retentions')}   |   Draft phase: {st['status'].upper()}")
    sq = E.squad(conn, team_id)
    if not sq:
        print("\n  (no players yet)")
        return
    print(f"\n  {'Player':<30} {'Tier':<9} {'Role':<11} {'Rating':>6}  {'Why this tier':<28} {'How':<9} {'Rd':>3} {'Price':>11}")
    line("-", 118)
    cards = {c["player_id"]: c for c in E.search_players(conn)}
    for r in sq:
        print(f"  {trunc(r['player'], 30):<30} {r['tier']:<9} {trunc(r['role'] or '-', 11):<11} {r['rating']:>6.1f}  "
              f"{trunc(E.headline(cards[r['player_id']]), 28):<28} {r['acquired_via']:<9} {r['round_no'] or '-':>3} "
              f"{cr(r['price_lakh']):>11}")


def all_squads(conn):
    for t in E.all_teams(conn):
        show_squad(conn, t["team_id"])
    pause()


# ---------------------------------------------------------------- renames / history
def show_histories(conn):
    header("NAME CHANGE HISTORY")
    th = conn.execute("SELECT * FROM team_name_history ORDER BY history_id").fetchall()
    ph = conn.execute("SELECT * FROM player_name_history ORDER BY history_id").fetchall()
    print("  TEAMS")
    for h in th:
        print(f"    {h['changed_at']} UTC  '{h['old_name']}' -> '{h['new_name']}'   (by {h['changed_by']})")
    if not th:
        print("    (no team has been renamed)")
    print("\n  PLAYERS")
    for h in ph:
        print(f"    {h['changed_at']} UTC  '{h['old_name']}' -> '{h['new_name']}'   (by {h['changed_by']})")
    if not ph:
        print("    (no player has been renamed)")


def rename_team_flow(conn, acct):
    if acct["role"] == "team":
        tid = acct["team_id"]
    else:
        show_teams(conn)
        s = ask("  Team id to rename: ")
        if not s.isdigit():
            return
        tid = int(s)
    t = safe(E.team_summary, conn, tid)
    if not t:
        return
    print(f"\n  Current name: {t['display_name']}")
    new = ask("  New name (blank to cancel): ")
    if new and attempt(E.rename_team, conn, acct, tid, new):
        print(f"\n  ✓ Team is now: {E.team_summary(conn, tid)['display_name']}")


def rename_player_flow(conn, acct):
    print("\n  Find the player to rename:")
    pid = browse_players(conn, pick=True)
    if pid is None:
        return
    p = E.get_player(conn, pid)
    print(f"\n  Current name: {p['display_name']}")
    new = ask("  New name (blank to cancel): ")
    if new:
        try:
            E.rename_player(conn, acct, pid, new)
            print(f"\n  ✓ Player is now: {E.get_player(conn, pid)['display_name']}")
        except RuleError as e:
            print(f"\n  ✗ {e}")


# ---------------------------------------------------------------- the season
TROPHY = r"""
              ___________
             '._==_==_=_.'
             .-\:      /-.
            | (|:.     |) |
             '-|:.     |-'
               \::.    /
                '::. .'
                  ) (
                _.' '._
               '-------'
"""


def show_trophy(conn):
    st = S.state(conn)
    if st["champion"]:
        print(TROPHY)
        print(f"        PSL 2027 CHAMPIONS:  {st['champion'].upper()}\n")


def season_menu(conn, acct):
    admin = acct["role"] == "admin"
    while True:
        header("PSL 2027 SEASON")
        st = S.state(conn)
        if not st["draft_done"]:
            print("  The season starts once the draft is complete and the squads are final.")
        elif st["status"] == "not_started":
            print("  Squads are final. " + ("Create the schedule (option 8)." if admin else "Waiting for the commissioner's schedule."))
        elif st["status"] in ("league", "final"):
            nm = S.next_match(conn)
            print(f"  {st['played']} of {st['fixtures']} matches played.  Next: match {nm['match_no']}"
                  f"{' (FINAL)' if nm['stage'] == 'final' else ''} {nm['home']} v {nm['away']}, {nm['match_date']} "
                  f"{S.SLOT_TIME[nm['slot']]}   XIs: {nm['home_code']} {'ok' if nm['home_xi'] == 11 else 'NOT confirmed'}, "
                  f"{nm['away_code']} {'ok' if nm['away_xi'] == 11 else 'NOT confirmed'}")
        else:
            show_trophy(conn)
        print("\n   1) Team ratings (average of each squad)")
        print("   2) Schedule & results")
        print("   3) Points table & season leaders")
        print("   4) Confirm a playing XI")
        print("   5) Scorecard of a match")
        print("   6) Injuries & replacements")
        print("   s) Save every player's season stats (database + CSV/JSON files)")
        if admin:
            print("   7) SIMULATE the next match")
            print("   8) Create the schedule")
            print("   9) Play all remaining matches (all teams auto-pick)")
            print("   r) Reset the season")
        print("   0) Back")
        c = ask("  > ")
        if c == "1": season_ratings(conn); pause()
        elif c == "2": season_fixtures(conn); pause()
        elif c == "3": season_table(conn); pause()
        elif c == "4": xi_flow(conn, acct); pause()
        elif c.lower() == "s":
            res = S.export_season_stats(conn)
            print(f"  Saved {res['players']} player rows to the database table season_player_stats." if res["players"]
                  else "  No matches played yet - nothing to save.")
            if res["players"]:
                print(f"  Files:  {res['csv']}\n          {res['json']}")
            pause()
        elif c == "5":
            no = ask("  Match number: ")
            f = next((x for x in S.fixtures(conn) if str(x["match_no"]) == no), None)
            print_scorecard(conn, f["match_id"]) if f else print("  No such match")
            pause()
        elif c == "6": injury_flow(conn, acct); pause()
        elif admin and c == "7": simulate_flow(conn, acct); pause()
        elif admin and c == "8":
            d = ask("  First match day (YYYY-MM-DD) [2027-02-14]: ") or "2027-02-14"
            m = ask("  Matches per day, 1 or 2 [2]: ") or "2"
            l = ask("  Each pair meets 1 or 2 times [1]: ") or "1"
            n = safe(S.create_schedule, conn, acct, d, m, l)
            if n:
                print(f"  ✓ {n} league matches scheduled (max {m} a day), then the final")
            pause()
        elif admin and c == "9":
            res = safe(S.play_all, conn, acct)
            if res is not None:
                for r in res:
                    print("  " + r["result"] + (f"   [injury: {r['injury']['player']}]" if r["injury"] else ""))
                show_trophy(conn)
            pause()
        elif admin and c == "r":
            if ask("  Type RESET to delete the schedule, results and injuries: ") == "RESET":
                if attempt(S.reset_season, conn, acct):
                    print("  ✓ Season reset")
            pause()
        elif c == "0":
            return


def season_ratings(conn):
    print(f"\n  {'#':>2} {'Team':<24} {'Avg':>6} {'Best XI':>8} {'Bat':>6} {'Bowl':>6} {'Exp':>5} {'Squad':>6} {'Inj':>4}")
    for i, t in enumerate(S.team_ratings(conn), start=1):
        print(f"  {i:>2} {trunc(t['name'], 24):<24} {dash(t['avg_rating']):>6} {dash(t['best_xi_rating']):>8} "
              f"{dash(t['avg_batting']):>6} {dash(t['avg_bowling']):>6} {dash(t['avg_experience']):>5} "
              f"{t['squad_size']:>6} {t['injured'] or 0:>4}")
    print("\n  Avg = average rating of the fit players (the better of PSL and international T20 rating).")
    print("  Best XI = the 11 highest rated.  Exp = T20 matches played.  The simulator uses these skills.")


def season_fixtures(conn):
    for f in S.fixtures(conn):
        what = f"{'FINAL: ' if f['stage'] == 'final' else ''}{f['home_code']} v {f['away_code']}"
        if f["status"] == "played":
            res = (f"{f['home_code']} {S.score_text(f['home_runs'], f['home_wkts'], f['home_balls'])}, "
                   f"{f['away_code']} {S.score_text(f['away_runs'], f['away_wkts'], f['away_balls'])} - {f['result_text']}")
        else:
            res = f"XI: {'ok' if f['home_xi'] == 11 else '-'}/{'ok' if f['away_xi'] == 11 else '-'}   {f['venue']}"
        print(f"  {f['match_no']:>3}  {f['match_date']} {S.SLOT_TIME[f['slot']]:>7}  {what:<17} {res}")


def season_table(conn):
    print(f"\n  {'Pos':>3} {'Team':<24} {'P':>3} {'W':>3} {'L':>3} {'Pts':>4} {'NRR':>7}")
    for i, t in enumerate(S.points_table(conn), start=1):
        print(f"  {i:>3} {trunc(t['name'], 24):<24} {t['played']:>3} {t['won']:>3} {t['lost']:>3} {t['points']:>4} {t['nrr']:>+7.3f}")
    bat, bowl = S.leaders(conn, 5)
    print("\n  MOST RUNS" + " " * 30 + "MOST WICKETS")
    for i in range(max(len(bat), len(bowl))):
        a = f"{trunc(bat[i]['name'], 22):<22} {bat[i]['runs']:>4} (SR {dash(bat[i]['strike_rate'])})" if i < len(bat) else ""
        b = f"{trunc(bowl[i]['name'], 22):<22} {bowl[i]['wickets']:>3} (econ {dash(bowl[i]['economy'])})" if i < len(bowl) else ""
        print(f"  {a:<39}{b}")
    show_trophy(conn)


def _pick_match(conn):
    nm = S.next_match(conn)
    no = ask(f"  Match number [{nm['match_no'] if nm else ''}]: ") or (str(nm["match_no"]) if nm else "")
    return next((x for x in S.fixtures(conn) if str(x["match_no"]) == no), None)


def xi_flow(conn, acct):
    f = _pick_match(conn)
    if not f or f["status"] != "scheduled":
        print("  Pick a match that has not been played"); return
    if acct["role"] == "admin":
        side = ask(f"  Which team? 1) {f['home']}  2) {f['away']}: ")
        tid = f["home_id"] if side == "1" else f["away_id"] if side == "2" else None
    else:
        tid = acct["team_id"] if acct["team_id"] in (f["home_id"], f["away_id"]) else None
    if not tid:
        print("  Your team is not playing in that match"); return
    sq = S.fit_squad(conn, tid)
    print(f"\n  {'#':>3} {'Player':<24} {'Role':<13} {'Tier':<9} {'Rtg':>5} {'Bat':>5} {'Bowl':>5} {'Exp':>4}")
    for i, p in enumerate(sq, start=1):
        print(f"  {i:>3} {trunc(p['name'], 24):<24} {p['role'] or '-':<13} {p['tier']:<9} {p['strength']:>5g} "
              f"{p['bat_skill']:>5g} {p['bowl_skill']:>5g} {p['experience']:>4}")
    v = ask("\n  Type 11 numbers in batting order (e.g. 3 1 5 ...), or 'a' to auto-pick: ")
    if v.lower() == "a":
        ids = safe(S.auto_xi, conn, tid)
    else:
        try:
            ids = [sq[int(x) - 1]["player_id"] for x in v.replace(",", " ").split()]
        except (ValueError, IndexError):
            print("  ✗ Use the numbers from the list"); return
    if ids and attempt(S.confirm_xi, conn, acct, f["match_id"], tid, ids):
        print("  ✓ XI confirmed:")
        for p in S.get_xi(conn, f["match_id"], tid):
            print(f"     {p['bat_order']:>2}. {p['name']} ({p['role'] or '-'})")


def simulate_flow(conn, acct):
    nm = S.next_match(conn)
    if not nm:
        print("  No match to play"); return
    auto = set()
    for side in ("home", "away"):
        if nm[f"{side}_xi"] != 11 and ask(f"  {nm[side]} has no XI. Auto-pick it? (y/n): ").lower() == "y":
            auto.add(nm[f"{side}_id"])
    res = safe(S.simulate_match, conn, acct, nm["match_id"], None, auto)
    if not res:
        return
    print_scorecard(conn, nm["match_id"])
    if res["injury"]:
        print(f"\n  INJURY: {res['injury']['player']} ({res['injury']['team']}) - {res['injury']['note']}.")
        print("  He is out for the season; sign a same-tier replacement in option 6.")
    if res["news"] == "final":
        print("\n  The league stage is over: the top two meet in the FINAL.")
    if res["news"] == "champion":
        show_trophy(conn)


def print_scorecard(conn, match_id):
    sc = S.scorecard(conn, match_id)
    f = sc["fixture"]
    print(f"\n  Match {f['match_no']}{' - FINAL' if f['stage'] == 'final' else ''}: {f['home']} v {f['away']}, {f['venue']}")
    if f["status"] != "played":
        print("  Not played yet"); return
    print(f"  {f['result_text']}   (player of the match: {f['potm']})")
    for inn in sc["innings"]:
        print(f"\n  {inn['team'].upper()}  {inn['score']}")
        for b in inn["batting"]:
            if b["batted"]:
                print(f"    {trunc(b['name'], 22):<22} {trunc(b['how_out'] or 'not out', 34):<34} {b['runs']:>4} ({b['balls']})")
        dnb = [b["name"] for b in inn["batting"] if not b["batted"]]
        if dnb:
            print("    Did not bat: " + ", ".join(dnb))
        for w in inn["bowling"]:
            print(f"      {trunc(w['name'], 22):<22} {w['balls'] // 6}.{w['balls'] % 6} ov  {w['runs']:>3} runs  {w['wickets']} wkt")


def injury_flow(conn, acct):
    inj = S.all_injuries(conn)
    for i in inj:
        print(f"  [{i['injury_id']}] {i['team']}: {i['name']} ({i['tier']}) - {i['note']}  ->  "
              f"{i['replacement'] or 'REPLACEMENT NEEDED'}")
    if not inj:
        print("  No injuries")
    c = ask("\n  1) Report an injury   2) Sign a replacement   (Enter = back): ")
    if c == "1":
        tid = acct["team_id"] if acct["role"] == "team" else None
        if tid is None:
            teams = E.all_teams(conn)
            for t in teams:
                print(f"   {t['team_id']}) {t['name']}")
            v = ask("  Team: ")
            tid = int(v) if v.isdigit() else None
        if not tid:
            return
        sq = S.fit_squad(conn, tid)
        for i, p in enumerate(sq, start=1):
            print(f"   {i:>2}) {p['name']} ({p['tier']})")
        v = ask("  Injured player number: ")
        if v.isdigit() and 1 <= int(v) <= len(sq):
            if safe(S.report_injury, conn, acct, tid, sq[int(v) - 1]["player_id"], ask("  Injury: ") or "injury"):
                print("  ✓ Recorded. He is out for the season; now sign a replacement from the same tier.")
    elif c == "2":
        v = ask("  Injury number [..]: ")
        pend = {str(i["injury_id"]): i for i in S.pending_injuries(conn)}
        if v not in pend:
            print("  That injury does not need a replacement"); return
        opts = S.replacement_options(conn, int(v), limit=15)
        print(f"\n  Unsigned {pend[v]['tier']} players (only the same tier is allowed):")
        for i, p in enumerate(opts, start=1):
            print(f"   {i:>2}) {trunc(p['name'], 24):<24} {p['role'] or '-':<13} rating {p['strength']:g}")
        w = ask("  Sign number: ")
        if w.isdigit() and 1 <= int(w) <= len(opts):
            if attempt(S.sign_replacement, conn, acct, int(v), opts[int(w) - 1]["player_id"]):
                print(f"  ✓ {opts[int(w) - 1]['name']} joins {pend[v]['team']}")


# ---------------------------------------------------------------- admin: add player / T20 career
def add_player_flow(conn, acct):
    header("ADD PLAYER / T20 CAREER STATS")
    print("  A proven player with little PSL data is stuck in Emerging on his PSL record. Give him his whole T20")
    print("  career (internationals + every league, e.g. the 'T20s' row on ESPNcricinfo) and he can reach a tier on it.\n")
    print("   1) Add a DEBUTANT (no stats, always Emerging)")
    print("   2) Add an ESTABLISHED player who is not in the database, then enter his T20 career")
    print("   3) Enter / edit the T20 career of a player already in the database")
    print("   4) Remove a player's T20 career")
    print("   5) List players with a T20 career on file")
    c = ask("  > ")
    if c in ("1", "2"):
        name = ask("  Full name: ")
        roles = ["Batter", "Bowler", "All-rounder", "Wicketkeeper"]
        r = ask("  Role 1) Batter 2) Bowler 3) All-rounder 4) Wicketkeeper: ")
        by = ask("  Birth year" + (" (1975-2011): " if c == "1" else " (blank if unknown): "))
        bat = {"1": "Right-hand", "2": "Left-hand"}.get(ask("  Batting 1) Right-hand 2) Left-hand (blank skip): "))
        bowl = ask("  Bowling style (blank skip): ") or None
        city = ask("  City / country (blank skip): ") or None
        pid = safe(E.add_player, conn, acct, name, "debutant" if c == "1" else "established",
                      roles[int(r) - 1] if r in ("1", "2", "3", "4") else None,
                      int(by) if by.isdigit() else None, bat, bowl, city)
        if pid is None:
            return
        print(f"  ✓ Added {E.get_player(conn, pid)['name']} (id {pid}) as Emerging")
        if c == "2":
            t20_stats_form(conn, acct, pid)
    elif c in ("3", "4"):
        print("\n  Find the player:")
        pid = browse_players(conn, pick=True)
        if pid is None:
            return
        if c == "3":
            t20_stats_form(conn, acct, pid)
        elif ask("  Remove his T20 career? (y/n): ").lower() == "y":
            if attempt(E.delete_t20_stats, conn, acct, pid):
                print("  ✓ Removed - he is back on his PSL tier")
    elif c == "5":
        print(f"\n  {'Player':<24} {'Tier':<9} {'PSL alone':<9} {'T20 rtg':>7}  {'M':>4} {'Runs':>6} {'Wkts':>5}  Source")
        for r in E.t20_players(conn):
            mark = " *" if r["tier_source"] == "International T20" else ""
            print(f"  {trunc(r['name'], 24):<24} {r['tier']:<9} {r['psl_tier']:<9} {r['t20_rating']:>7g}  "
                  f"{r['t20_matches']:>4} {r['t20_runs']:>6} {r['t20_wickets']:>5}  {r['t20_source']}{mark}")
        print("\n  * = classified Platinum/Gold/Silver based on international T20 data")


def t20_stats_form(conn, acct, pid):
    old = E.get_t20_stats(conn, pid) or {}
    print(f"\n  T20 career of {E.get_player(conn, pid)['name']}.  Enter keeps the current value, '-' clears it.")
    print("  Highest score: type 120* for not out.  Blank bowling hauls are left out of his index.\n")
    raw = {}
    for key, label, req in E.T20_FIELDS:
        if key == "high_score_not_out":
            continue
        cur = old.get(key)
        if key == "high_score" and old.get("high_score_not_out"):
            cur = f"{cur}*"
        v = ask(f"  {label}{' *' if req else ''} [{'' if cur is None else cur}]: ")
        raw[key] = "" if v == "-" else (v if v else ("" if cur is None else str(cur)))
    src = ask(f"  Source [{old.get('source', 'Entered by admin')}]: ") or old.get("source", "Entered by admin")
    url = ask(f"  Link [{old.get('source_url') or ''}]: ") or old.get("source_url")
    asof = ask(f"  As of (date) [{old.get('as_of') or ''}]: ") or old.get("as_of")
    p = safe(E.set_t20_stats, conn, acct, pid, raw, src, url, asof)
    if p:
        print(f"\n  ✓ T20 rating {p['t20_rating']:g} -> {p['t20_tier'] or 'no tier'}.   Tier now: {p['tier']} "
              f"({'based on international T20 data' if p['tier_source'] == 'International T20' else 'PSL record'}), base {cr(p['base_price_lakh'])}")


# ---------------------------------------------------------------- new (Emerging) player
def register_player_flow(conn, acct):
    header("REGISTER A NEW PLAYER  (enters the pool as EMERGING)")
    if acct["role"] == "team":
        print(f"  Entries left for your team: {E.new_entries_left(conn, acct['team_id'])}")
    name = ask("  Full name: ")
    if not name:
        return
    roles = {"1": "Batter", "2": "Bowler", "3": "All-rounder", "4": "Wicketkeeper"}
    r = ask("  Role  1) Batter  2) Bowler  3) All-rounder  4) Wicketkeeper: ")
    by = ask("  Birth year (1975-2011): ")
    bat = ask("  Batting style  R) Right-hand  L) Left-hand  (blank = unknown): ").upper()
    bowl = ask("  Bowling style (e.g. Right-arm fast) (blank = none): ")
    city = ask("  City: ")
    if r not in roles or not by.isdigit():
        print("  ✗ Role and birth year are required.")
        return
    try:
        pid = E.register_new_player(conn, acct, name, roles[r], int(by),
                                    {"R": "Right-hand", "L": "Left-hand"}.get(bat), bowl, city)
        p = E.get_player(conn, pid)
        print(f"\n  ✓ Registered '{p['name']}' (id {pid}) as {p['tier']} - base price {cr(p['base_price_lakh'])}. "
              f"Stored in the database.")
    except RuleError as e:
        print(f"\n  ✗ {e}")


# ---------------------------------------------------------------- retention
def retention_menu(conn, acct):
    tid = acct["team_id"]
    while True:
        st = E.draft_state(conn)
        t = E.team_summary(conn, tid)
        header(f"RETENTION - {t['display_name']}   (phase: {st['status'].upper()})")
        print(f"  Retained {t['retained_count']}/{E.rule(conn, 'max_retentions')}   |   Platinum in squad {t['platinum_count']}/"
              f"{E.rule(conn, 'max_platinum')}   |   Budget left {cr(t['budget_remaining_lakh'])}")
        print("  Eligible = played for your franchise in PSL 2025 or 2026 (your most recent team). "
              "Cost is deducted from your purse.")
        line()
        mine = {r["player_id"] for r in E.squad(conn, tid)}
        print(f"  {'ID':>4}  {'Player':<28} {'Tier':<9} {'Rating':>6}  {'Why this tier':<28} {'Retain cost':>11}  Status")
        for c in E.retention_candidates(conn, tid):
            status = "RETAINED" if c["player_id"] in mine else ("taken" if c["taken"] else "")
            print(f"  {c['player_id']:>4}  {trunc(c['display_name'], 28):<28} {c['tier']:<9} {c['rating']:>6.1f}  "
                  f"{trunc(E.headline(c), 28):<28} {cr(c['retention_price_lakh']):>11}  {status}")
        line()
        print("  r <id> = retain | u <id> = undo retention | d <id> = details | q = back")
        cmd = ask("  > ").split()
        if not cmd:
            continue
        if cmd[0] == "q":
            return
        if len(cmd) == 2 and cmd[1].isdigit():
            pid = int(cmd[1])
            if cmd[0] == "r":
                if st["status"] != "retention":
                    print("\n  ✗ Retention is not open right now (the commissioner opens it).")
                else:
                    p = safe(E.retain_player, conn, tid, pid)
                    if p:
                        print(f"\n  ✓ Retained {p['name']} for {cr(p['retention_price_lakh'])}")
            elif cmd[0] == "u":
                if attempt(E.unretain_player, conn, tid, pid):
                    print("\n  ✓ Retention undone, purse refunded")
            elif cmd[0] == "d":
                show_player(conn, pid); pause()


# ---------------------------------------------------------------- auction room
def print_room(conn, acct):
    st = E.draft_state(conn)
    header(f"AUCTION ROOM - {st['season_label']}   Round {st['current_round']}   [{st['status'].upper()}]")
    print("  Round progress (nomination order):")
    for r in E.round_status(conn):
        mark = {"picked": "✓ picked", "waiting": "  waiting", "finished": "  squad complete"}[r["state"]]
        extra = f"  {r['player']} @ {cr(r['price_lakh'])}" if r["player"] else ""
        me = " <- you" if acct["role"] == "team" and acct["team_id"] == r["team_id"] else ""
        print(f"    {r['name']:<22} {mark}{extra}{me}")
    nom = E.next_nominator(conn)
    lot = E.current_lot(conn)
    line()
    if lot:
        print(f"  ON THE BLOCK:  {lot['player']}   [{lot['tier']}, rating {lot['rating']:g}, earned by {lot['tier_basis'].lower()}]"
              f"  {lot['role'] or ''}   {lot['runs']} runs @ SR {lot['strike_rate']:.1f}, best {lot['best_bat']}   |   "
              f"{lot['wickets']} wkts, econ {dash(lot['economy'])}, best {lot['best_bowl']}   ({lot['matches']} matches)")
        print(f"  Nominated by {lot['nominator']}   |   Base {cr(lot['base_price_lakh'])}   |   "
              f"CURRENT BID {cr(lot['current_bid_lakh'])} by {lot['bidder']}   |   next minimum bid {cr(E.min_next_bid(conn))}")
        log = E.bid_log(conn, limit=4)
        print("  Recent bids: " + "  <  ".join(f"{b['team']} {cr(b['amount_lakh'])}" for b in log))
        names = {t["team_id"]: t["name"] for t in E.all_teams(conn)}
        if lot["nominated_by"] in SESSION["bots"]:
            waiting = E.humans_to_act(conn, SESSION["bots"])
            print("  Bot lot - " + ("waiting for: " + ", ".join(names[t] for t in waiting) + " (bid or pass)"
                                    if waiting else "nobody else can bid; run bots to sell it"))
        else:
            print(f"  {lot['nominator']} closes this lot when the bidding stops.")
    elif st["status"] == "auction" and nom:
        n = next(t for t in E.all_teams(conn) if t["team_id"] == nom)
        print(f"  No lot open.  Next to nominate: {n['name']}")
    if acct["role"] == "team":
        t = E.team_summary(conn, acct["team_id"])
        print(f"  YOUR TEAM: budget {cr(t['budget_remaining_lakh'])} (can bid up to {cr(t['spendable_lakh'])}) | squad "
              f"{t['squad_size']}/{E.rule(conn, 'squad_max')} | Platinum {t['platinum_count']}/{E.rule(conn, 'max_platinum')}")
    sold = E.lot_history(conn, 4)
    if sold:
        print("  Last sold: " + "  |  ".join(f"{s['player']} -> {s['team']} {cr(s['price_lakh'])}" for s in sold))
    line()


def run_bots(conn):
    if SESSION["bots"] and E.draft_state(conn)["status"] == "auction":
        ev = E.autoplay(conn, SESSION["bots"])
        for e in ev[-12:]:
            print(f"    [bots] {e}")
        if len(ev) > 12:
            print(f"    [bots] ... and {len(ev) - 12} earlier events")


def choose_bots(conn):
    show_teams(conn)
    print("\n  Choose the BOT teams (auto-played). Enter team ids separated by commas, 'all', or blank for none.")
    s = ask("  Bot teams: ").lower()
    ids = {t["team_id"] for t in E.all_teams(conn)}
    if s == "all":
        SESSION["bots"] = ids
    elif not s:
        SESSION["bots"] = set()
    else:
        try:
            SESSION["bots"] = {int(x) for x in s.replace(" ", "").split(",") if x} & ids
        except ValueError:
            print("  ✗ numbers only"); return
    print(f"  Bot teams: {sorted(SESSION['bots']) or 'none (fully manual)'}")


def auction_room(conn, acct):
    while True:
        st = E.draft_state(conn)
        print_room(conn, acct)
        if st["status"] != "auction":
            msg = {"setup": "The auction has not started (the commissioner must open retention, then the auction).",
                   "retention": "Retention is still open - the commissioner starts the auction when ready.",
                   "completed": "The draft is complete! See squads from the main menu."}[st["status"]]
            print("  " + msg)
            pause()
            return
        lot = E.current_lot(conn)
        nom = E.next_nominator(conn)
        opts = []
        if acct["role"] == "team":
            if not lot and nom == acct["team_id"]:
                opts.append("n) NOMINATE a player (your turn)")
            if lot and lot["current_bidder"] != acct["team_id"]:
                opts.append("b) place a BID")
                if not E.has_passed(conn, acct["team_id"], lot):
                    opts.append("x) PASS (not at this price)")
        can_close = E.can_close_lot(conn, acct, SESSION["bots"])
        if can_close:
            opts.append("c) CLOSE lot - sell to highest bidder")
        opts.append("r) run bot teams   v) view squads   a) browse available players   l) sale history   q) leave room")
        print("  " + "\n  ".join(opts))
        cmd = ask("  > ").lower()
        if cmd == "q":
            return
        elif cmd == "n" and acct["role"] == "team" and not lot and nom == acct["team_id"]:
            pid = browse_players(conn, available_only=True, pick=True)
            if pid:
                p = E.get_player(conn, pid)
                s = ask(f"  Opening price in crore [{p['base_price_lakh'] / 100:g} = base for {p['tier']}]: ")
                try:
                    price = E.to_lakh(s) if s else None
                    E.nominate(conn, acct["team_id"], pid, price)
                    print(f"\n  ✓ {p['name']} is on the block!")
                    run_bots(conn)
                except RuleError as e:
                    print(f"\n  ✗ {e}")
                    pause()
        elif cmd == "b" and acct["role"] == "team" and lot:
            s = ask(f"  Your bid in crore [{E.min_next_bid(conn) / 100:g} = minimum]: ")
            try:
                amt = E.to_lakh(s) if s else E.min_next_bid(conn)
                E.place_bid(conn, acct["team_id"], amt)
                print(f"\n  ✓ You lead with {cr(amt)}")
                run_bots(conn)
            except RuleError as e:
                print(f"\n  ✗ {e}")
                pause()
        elif cmd == "x" and acct["role"] == "team" and lot:
            if safe(E.pass_lot, conn, acct["team_id"]):
                print(f"\n  You passed at {cr(lot['current_bid_lakh'])}")
                run_bots(conn)
        elif cmd == "c" and can_close:
            res = safe(E.close_lot, conn)
            if res:
                print(f"\n  🔨 SOLD! {res['player']} -> {res['team']} for {cr(res['price_lakh'])}")
                if res["new_round"]:
                    print(f"  --- Round {res['new_round']} begins ---")
                if res["draft_completed"]:
                    print("  *** ALL SQUADS ARE COMPLETE - draft finished ***")
                run_bots(conn)
        elif cmd == "r":
            if not SESSION["bots"]:
                choose_bots(conn)
            run_bots(conn)
        elif cmd == "v":
            all_squads(conn)
        elif cmd == "a":
            browse_players(conn, available_only=True)
        elif cmd == "l":
            header("SALES SO FAR")
            for s in reversed(E.lot_history(conn, 200)):
                print(f"  Rd {s['round_no']:>2}  {s['player']:<30} {s['tier']:<9} -> {s['team']:<24} {cr(s['price_lakh']):>11}")
            pause()


# ---------------------------------------------------------------- admin
def draft_control(conn):
    while True:
        st = E.draft_state(conn)
        show_teams(conn)
        print(f"\n  Draft phase: {st['status'].upper()}   Round: {st['current_round']}   Bot teams: {sorted(SESSION['bots']) or 'none'}")
        print("  1) Open RETENTION   2) Start AUCTION   3) Finalize draft (all squads >= minimum)   "
              "4) RESET draft   5) Choose bot teams   6) Edit rules   q) back")
        c = ask("  > ")
        if c == "q":
            return
        elif c == "1":
            if attempt(E.start_retention, conn):
                print("  ✓ Retention window open")
        elif c == "2":
            if attempt(E.start_auction, conn):
                print("  ✓ Auction started - round 1")
        elif c == "3":
            if attempt(E.finalize_draft, conn):
                print("  ✓ Draft finalized")
        elif c == "4":
            if ask("  Type RESET to wipe all squads/retentions/lots and refund all budgets: ") == "RESET":
                E.reset_draft(conn)
                print("  ✓ Draft reset (players, stats, new entries and name history are kept)")
        elif c == "5":
            choose_bots(conn)
        elif c == "6":
            edit_rules(conn)


def edit_rules(conn):
    for r in conn.execute("SELECT * FROM rules").fetchall():
        v = r["value"]
        shown = f"{v} lakh ({v / 100:g} Cr)" if r["key"].endswith("_lakh") else str(v)
        print(f"   {r['key']:<28} {shown:<22} {r['description']}")
    print("\n  Tier thresholds / prices are in table tier_rules (edit with SQL, e.g. DB Browser for SQLite).")
    print("  Change a rule: type  key value   (blank to leave)")
    s = ask("  > ").split()
    if len(s) == 2 and s[1].lstrip("-").isdigit():
        if E.draft_state(conn)["status"] not in ("setup",):
            print("  ✗ Rules can only be changed while the draft is in the setup phase.")
            return
        n = conn.execute("UPDATE rules SET value = ? WHERE key = ?", (int(s[1]), s[0])).rowcount
        if n and s[0] == "budget_lakh":
            conn.execute("UPDATE teams SET budget_remaining_lakh = ?", (int(s[1]),))
        print("  ✓ updated" if n else "  ✗ no such rule")


# ---------------------------------------------------------------- how it works
def print_rows(cols, data, truncated=False):
    widths = [min(34, max([len(str(c))] + [len(str("NULL" if r[i] is None else r[i])) for r in data])) for i, c in enumerate(cols)]
    print("  " + "  ".join(f"{str(c)[:w]:<{w}}" for c, w in zip(cols, widths)))
    print("  " + "  ".join("-" * w for w in widths))
    for r in data:
        print("  " + "  ".join(f"{str('NULL' if v is None else v)[:w]:<{w}}" for v, w in zip(r, widths)))
    print(f"  ({len(data)} rows{', first 500 shown' if truncated else ''})")


def how_it_works(conn):
    while True:
        header("HOW IT WORKS - and the role of SQL")
        for i, t in enumerate(X.TOPICS, start=1):
            print(f"   {i}) {t['title'].split('. ', 1)[1]}")
        print("   s) SQL playground (read-only)")
        print("   0) back")
        c = ask("  > ").lower()
        if c == "0":
            return
        if c == "s":
            print("  Type a SELECT query (one line). Blank line = back. Examples:")
            for q in X.PLAYGROUND_EXAMPLES:
                print("    " + q)
            while True:
                q = ask("  sql> ")
                if not q:
                    break
                try:
                    print_rows(*E.run_select(conn, q))
                except RuleError as e:
                    print(f"  ✗ {e}")
            continue
        if not c.isdigit() or not 1 <= int(c) <= len(X.TOPICS):
            continue
        topic = X.TOPICS[int(c) - 1]
        while True:
            header(topic["title"])
            for line_ in topic["text"]:
                print("  " + line_)
            print()
            for i, it in enumerate(topic["items"], start=1):
                verb = {"query": "run", "break": "try", "schema": "show SQL", "code": "show"}[it[0]]
                print(f"   {i}) {verb}: {it[1]}")
            print("   0) back")
            k = ask("  > ")
            if k == "0" or not k:
                break
            if not k.isdigit() or not 1 <= int(k) <= len(topic["items"]):
                continue
            it = topic["items"][int(k) - 1]
            print()
            if it[0] == "query":
                print("  SQL: " + it[2] + "\n")
                try:
                    print_rows(*E.run_select(conn, it[2]))
                except RuleError as e:
                    print(f"  ✗ {e}")
            elif it[0] == "break":
                print("  SQL: " + it[2] + "\n")
                blocked, msg = E.try_rule_break(conn, it[2])
                print(("  REFUSED by the database: " if blocked else "  ") + msg)
            elif it[0] == "schema":
                objs = {o["name"]: o for o in E.schema_objects(conn)}
                for n in it[2]:
                    print(objs[n]["sql"] + ";\n")
            else:
                print(it[2])
            pause()


# ---------------------------------------------------------------- menus
def team_menu(conn, acct):
    while True:
        t = E.team_summary(conn, acct["team_id"])
        st = E.draft_state(conn)
        header(f"{t['display_name']}  -  logged in as '{acct['username']}'   |   draft phase: {st['status'].upper()}")
        print("   1) My squad & budget")
        print("   2) Browse all players (career stats)")
        print("   3) Retention")
        print("   4) AUCTION ROOM")
        print("   5) Register a new (Emerging) player")
        print("   6) Rename my team (history is kept)")
        print("   7) Name-change history")
        print("   8) View all teams")
        print("   s) SEASON: ratings, schedule, playing XI, results, injuries")
        print("   9) Change password")
        print("   h) How it works (and the role of SQL)")
        print("   0) Log out")
        c = ask("  > ").lower()
        if c == "1": show_squad(conn, acct["team_id"]); pause()
        elif c == "2": browse_players(conn)
        elif c == "3": retention_menu(conn, acct)
        elif c == "4": auction_room(conn, acct)
        elif c == "5": register_player_flow(conn, acct); pause()
        elif c == "6": rename_team_flow(conn, acct); pause()
        elif c == "7": show_histories(conn); pause()
        elif c == "8": show_teams(conn); pause()
        elif c == "s": season_menu(conn, acct)
        elif c == "9": change_password_flow(conn, acct)
        elif c == "h": how_it_works(conn)
        elif c == "0": return


def admin_menu(conn, acct):
    while True:
        st = E.draft_state(conn)
        header(f"COMMISSIONER  -  draft phase: {st['status'].upper()}")
        print("   1) Draft control (retention / auction / reset / bots / rules)")
        print("   2) Auction room (close lots, run bots)")
        print("   3) Browse all players")
        print("   4) All squads")
        print("   5) Edit a PLAYER name")
        print("   6) Edit a TEAM name")
        print("   7) Register a new (Emerging) player")
        print("   8) Name-change history")
        print("   9) Export squads to CSV")
        print("   a) Add player / T20 career stats")
        print("   s) SEASON: ratings, schedule, XIs, simulate matches, injuries, trophy")
        print("   p) Change password")
        print("   h) How it works (and the role of SQL)")
        print("   0) Log out")
        c = ask("  > ").lower()
        if c == "1": draft_control(conn)
        elif c == "2": auction_room(conn, acct)
        elif c == "3": browse_players(conn)
        elif c == "4": all_squads(conn)
        elif c == "5": rename_player_flow(conn, acct); pause()
        elif c == "6": rename_team_flow(conn, acct); pause()
        elif c == "7": register_player_flow(conn, acct); pause()
        elif c == "8": show_histories(conn); pause()
        elif c == "9":
            n = E.export_squads_csv(conn, "psl_squads_export.csv")
            print(f"  ✓ Exported {n} rows to psl_squads_export.csv"); pause()
        elif c == "a": add_player_flow(conn, acct); pause()
        elif c == "s": season_menu(conn, acct)
        elif c == "p": change_password_flow(conn, acct)
        elif c == "h": how_it_works(conn)
        elif c == "0": return


def change_password_flow(conn, acct):
    old, new = ask("  Current password: "), ask("  New password (min 6 chars): ")
    try:
        E.change_password(conn, acct, old, new)
        print("  ✓ Password changed")
    except RuleError as e:
        print(f"  ✗ {e}")
    pause()


def login(conn):
    codes = ", ".join(t["short_code"].lower() for t in E.all_teams(conn))
    print(f"\n  Usernames: {codes}, admin")
    for _ in range(3):
        u, p = ask("  Username: "), ask("  Password: ")
        acct = E.authenticate(conn, u, p)
        if acct:
            return acct
        print("  ✗ Wrong username or password")
    return None


def main():
    conn = E.connect()
    header("PSL 2027 - DRAFT & AUCTION SYSTEM")
    while True:
        counts = E.tier_counts(conn)
        print("\n  Players in database: " + "   ".join(f"{c['tier']} {c['players']}" for c in counts))
        print("   1) Log in to a team / commissioner")
        print("   2) Browse every PSL player's stats (public)")
        print("   3) View teams")
        print("   4) How it works (and the role of SQL)")
        print("   0) Exit")
        c = ask("  > ")
        if c == "1":
            acct = login(conn)
            if acct:
                SESSION["acct"] = acct
                (admin_menu if acct["role"] == "admin" else team_menu)(conn, acct)
                SESSION["acct"] = None
        elif c == "2": browse_players(conn)
        elif c == "3": show_teams(conn)
        elif c == "4": how_it_works(conn)
        elif c == "0": return


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nBye!")
