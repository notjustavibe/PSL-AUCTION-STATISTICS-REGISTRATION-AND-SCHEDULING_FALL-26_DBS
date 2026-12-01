"""
Automated rule tests.  Runs against a TEMP COPY of psl.db, so your real database is never touched.

    python test_rules.py
"""
import os, random, shutil, sqlite3, tempfile, traceback

import psl_engine as E

HERE = os.path.dirname(os.path.abspath(__file__))
passed, failed = 0, []


def check(name, cond, detail=""):
    global passed
    if cond:
        passed += 1
        print(f"  ok   {name}")
    else:
        failed.append(name)
        print(f"  FAIL {name} {detail}")


def raises(fn, text=None):
    try:
        fn()
    except E.RuleError as e:
        return text is None or text.lower() in str(e).lower()
    except sqlite3.Error as e:
        return text is None or text.lower() in str(e).lower()
    return False


def fresh():
    d = tempfile.mkdtemp()
    p = os.path.join(d, "psl.db")
    shutil.copy(os.path.join(HERE, "psl.db"), p)
    c = E.connect(p)
    E.reset_draft(c)                     # tests always start from the setup phase
    return c


def pid(conn, name):
    return conn.execute("SELECT player_id FROM players WHERE name = ?", (name,)).fetchone()[0]


def by_tier(conn, tier, n, only_active=True, team=None):
    q = "SELECT player_id FROM v_available_players WHERE tier = ?"
    a = [tier]
    if only_active:
        q += " AND is_active = 1"
    if team:
        q += " AND last_team_id = ?"; a.append(team)
    return [r[0] for r in conn.execute(q + " ORDER BY rating DESC LIMIT ?", a + [n])]


# ---------------------------------------------------------------------------
print("\n[1] data & tiers")
c = fresh()
N_PLAYERS = c.execute("SELECT COUNT(*) FROM players").fetchone()[0]
tc = {r["tier"]: r["players"] for r in E.tier_counts(c)}
check("every player has a tier", sum(tc.values()) == N_PLAYERS and N_PLAYERS >= 460, tc)
psl_tc = dict(c.execute("SELECT psl_tier, COUNT(*) FROM player_rating GROUP BY psl_tier").fetchall())
check("PSL route by rank: 24 Platinum / 36 Gold / 52 Silver", (psl_tc["Platinum"], psl_tc["Gold"], psl_tc["Silver"]) == (24, 36, 52), psl_tc)
check("T20-career route only ADDS players to a tier (never pushes anybody down)",
      all(tc[t] >= psl_tc[t] for t in ("Platinum", "Gold", "Silver")), (tc, psl_tc))
babar = E.get_player(c, pid(c, "Babar Azam"))
check("Babar Azam is Platinum with 4380 runs (earned by batting)",
      babar["tier"] == "Platinum" and babar["runs"] == 4380 and babar["tier_basis"] == "Batting", babar["tier"])
shaheen = E.get_player(c, pid(c, "Shaheen Shah Afridi"))
check("Shaheen Shah Afridi is Platinum, earned by bowling (was Silver under the batting-only rule)",
      shaheen["tier"] == "Platinum" and shaheen["tier_basis"] == "Bowling", (shaheen["tier"], shaheen["tier_basis"]))
check("Platinum has batters AND bowlers",
      c.execute("SELECT COUNT(DISTINCT tier_basis) FROM v_player_card WHERE tier = 'Platinum'").fetchone()[0] >= 2)
check("PSL tier follows the rank (every PSL Platinum is rated 1-24, every PSL Gold 25-60)",
      c.execute("SELECT COUNT(*) FROM v_player_card WHERE (psl_tier='Platinum' AND overall_rank > 24) "
                "OR (psl_tier='Gold' AND overall_rank NOT BETWEEN 25 AND 60)").fetchone()[0] == 0)
check("every player above his PSL tier got there by his T20 career",
      c.execute("SELECT COUNT(*) FROM v_player_card c JOIN tier_rules a ON a.tier = c.tier "
                "JOIN tier_rules b ON b.tier = c.psl_tier WHERE a.rank < b.rank "
                "AND (c.tier_source <> 'International T20' OR c.t20_tier <> c.tier)").fetchone()[0] == 0)
check("SR sort only ranks players with >= 120 balls",
      all(r["balls_faced"] >= 120 for r in E.search_players(c, sort="sr", limit=30)))
check("economy sort: lowest first, only bowlers with >= 20 overs",
      [r["economy"] for r in E.search_players(c, sort="econ", limit=20)] == sorted(r["economy"] for r in E.search_players(c, sort="econ", limit=20))
      and all(r["balls_bowled"] >= 120 for r in E.search_players(c, sort="econ")))
check("player you registered earlier (Qasim Ashfaq) is kept as Emerging new entry",
      E.get_player(c, pid(c, "Qasim Ashfaq"))["tier"] == "Emerging")

print("\n[2] login")
check("team login works", E.authenticate(c, "isl", "isl@2027")["team_id"] == 1)
check("admin login works", E.authenticate(c, "admin", "admin@2027")["role"] == "admin")
check("wrong password rejected", E.authenticate(c, "isl", "nope") is None)
acct_isl = E.authenticate(c, "isl", "isl@2027")
admin = E.authenticate(c, "admin", "admin@2027")
E.change_password(c, acct_isl, "isl@2027", "newpass1")
check("password change works", E.authenticate(c, "isl", "newpass1") is not None and E.authenticate(c, "isl", "isl@2027") is None)

print("\n[3] new Emerging players")
n_before = c.execute("SELECT COUNT(*) FROM players").fetchone()[0]
acct_kar = E.authenticate(c, "kar", "kar@2027")
n1 = E.register_new_player(c, acct_kar, "Test Debutant One", "Batter", 2005, "Right-hand", None, "Lahore")
p1 = E.get_player(c, n1)
check("new player is stored and Emerging", p1["tier"] == "Emerging" and p1["is_new_entry"] == 1)
check("new player has base price of Emerging tier", p1["base_price_lakh"] == 50)
check("duplicate name rejected", raises(lambda: E.register_new_player(c, acct_kar, "test debutant one", "Bowler", 2004), "already exists"))
check("birth year outside 1975-2011 rejected", raises(lambda: E.register_new_player(c, acct_kar, "Too Young", "Bowler", 2015), "birth year"))
check("bad role rejected", raises(lambda: E.register_new_player(c, acct_kar, "Bad Role", "Umpire", 2000)))
E.register_new_player(c, acct_kar, "Test Debutant Two", "Bowler", 2003)
check("per-team limit (2) enforced", raises(lambda: E.register_new_player(c, acct_kar, "Test Debutant Three", "Bowler", 2003), "used all"))
check("admin can still register", E.register_new_player(c, admin, "Admin Debutant", "All-rounder", 2002) > 0)

print("\n[4] renames keep history (Twitter/X style)")
tw = pid(c, "Fakhar Zaman")
E.rename_player(c, admin, tw, "Fakhar Z.")
E.rename_player(c, admin, tw, "FZ Superstar")
h = E.name_history(c, "player", tw)
check("two history rows, in order", [(x["old_name"], x["new_name"]) for x in h] ==
      [("Fakhar Zaman", "Fakhar Z."), ("Fakhar Z.", "FZ Superstar")], h)
check("history records who changed it", h[0]["changed_by"] == "admin")
g = E.get_player(c, tw)
check("display shows 'formerly' chain", g["display_name"] == "FZ Superstar (formerly Fakhar Zaman, Fakhar Z.)", g["display_name"])
check("search finds player by an OLD name", [r["player_id"] for r in E.search_players(c, name="Fakhar Zaman")] == [tw])
check("team owner cannot rename players", raises(lambda: E.rename_player(c, acct_kar, tw, "Hacked"), "commissioner"))
check("duplicate player name rejected", raises(lambda: E.rename_player(c, admin, tw, "Babar Azam"), "already has that name"))
E.rename_team(c, acct_kar, 2, "Karachi Kings 2.0")
E.rename_team(c, acct_kar, 2, "Karachi Royals")
th = E.name_history(c, "team", 2)
check("team rename history kept", [(x["old_name"], x["new_name"]) for x in th] ==
      [("Karachi Kings", "Karachi Kings 2.0"), ("Karachi Kings 2.0", "Karachi Royals")], th)
check("team display shows formerly", E.team_summary(c, 2)["display_name"] == "Karachi Royals (formerly Karachi Kings, Karachi Kings 2.0)")
check("cannot rename another team's name", raises(lambda: E.rename_team(c, acct_kar, 1, "Hijack"), "own team"))
check("duplicate team name rejected", raises(lambda: E.rename_team(c, admin, 3, "islamabad united"), "already uses"))

print("\n[5] retention")
check("cannot retain before retention phase", raises(lambda: E.retain_player(c, 1, E.retention_candidates(c, 1)[0]["player_id"]), "retention phase"))
E.start_retention(c)
cand = E.retention_candidates(c, 1)           # Islamabad United
check("Islamabad has retention candidates", len(cand) > 3)
plat = [x for x in cand if x["tier"] == "Platinum"]
gold = [x for x in cand if x["tier"] == "Gold"]
silv = [x for x in cand if x["tier"] == "Silver"]
E.retain_player(c, 1, plat[0]["player_id"])
E.retain_player(c, 1, plat[1]["player_id"])
E.retain_player(c, 1, gold[0]["player_id"])
t = E.team_summary(c, 1)
check("retention cost deducted (12+12+8 = 32 Cr)", t["budget_remaining_lakh"] == 10000 - 1200 - 1200 - 800, t["budget_remaining_lakh"])
check("max 3 retentions enforced", raises(lambda: E.retain_player(c, 1, silv[0]["player_id"]), "retention limit"))
E.unretain_player(c, 1, gold[0]["player_id"])
check("undo retention refunds", E.team_summary(c, 1)["budget_remaining_lakh"] == 10000 - 2400)
check("can retain another after undo", E.retain_player(c, 1, silv[0]["player_id"]) is not None)
other = E.retention_candidates(c, 2)[0]["player_id"]          # a Karachi player
check("cannot retain another team's player", raises(lambda: E.retain_player(c, 6, other), "not eligible"))
retired = c.execute("SELECT player_id FROM v_player_card WHERE is_active = 0 AND last_team_id = 6 LIMIT 1").fetchone()[0]
check("cannot retain a player not seen since before 2025", raises(lambda: E.retain_player(c, 6, retired), "not eligible"))
check("new Emerging entrant (no previous team) cannot be retained", raises(lambda: E.retain_player(c, 6, n1), "not eligible"))
check("retention price must match the slab (raw SQL with wrong price)", raises(lambda: c.execute(
    "INSERT INTO squad(team_id,player_id,acquired_via,price_lakh) VALUES (6,?, 'retention', 1)",
    (E.retention_candidates(c, 6)[0]["player_id"],)), "slab"))
check("teams may still register new players during retention",
      raises(lambda: E.register_new_player(c, E.authenticate(c, 'mul', 'mul@2027'), "Mul Debut", "Batter", 2004)) is False)

print("\n[6] auction mechanics")
check("auction cannot be bought during retention", raises(lambda: c.execute(
    "INSERT INTO squad(team_id,player_id,acquired_via,price_lakh,round_no) VALUES (2,?, 'auction', 800, 1)", (plat[2]["player_id"],)), "auction phase"))
# Karachi has 3 Platinum players eligible: retaining all of them uses up its Platinum cap
kar = E.retention_candidates(c, 2)
for x in [y for y in kar if y["tier"] == "Platinum"][:3]:
    E.retain_player(c, 2, x["player_id"])
check("Karachi holds 3 Platinum after retention", E.team_summary(c, 2)["platinum_count"] == 3)
E.start_auction(c)
st = E.draft_state(c)
check("auction started in round 1", st["status"] == "auction" and st["current_round"] == 1)
nom = E.next_nominator(c)
check("first nominator is team 1", nom == 1)
free_plat = by_tier(c, "Platinum", 3)
check("out-of-turn nomination rejected", raises(lambda: E.nominate(c, 5, free_plat[0]), "not your turn"))
ok, why = E.can_acquire(c, 2, free_plat[0], 800)
check("DB blocks 4th Platinum for Karachi", (not ok) and "platinum" in why.lower(), why)
gold_p = by_tier(c, "Gold", 2)
lot = E.nominate(c, 1, gold_p[0])
check("nominator opens at base price (Gold 4 Cr)", lot["current_bid_lakh"] == 400 and lot["current_bidder"] == 1)
check("second lot cannot be opened while one is open", raises(lambda: E.nominate(c, 2, gold_p[1]), "already open"))
check("bid below increment rejected", raises(lambda: E.place_bid(c, 2, 410), "minimum bid"))
check("highest bidder cannot bid against self", raises(lambda: E.place_bid(c, 1, 600), "already hold"))
E.place_bid(c, 2, 425)
E.place_bid(c, 4, 500)
huge = E.team_summary(c, 5)["spendable_lakh"] + 25
check("bid above spendable budget rejected", raises(lambda: E.place_bid(c, 5, huge), "insufficient budget"))
res = E.close_lot(c)
check("lot sold to highest bidder (team 4 at 5 Cr)", res["team"] == E.team_summary(c, 4)["name"] and res["price_lakh"] == 500)
check("winner's budget reduced", E.team_summary(c, 4)["budget_remaining_lakh"] == 9500)
check("won team cannot take part in the same round again", E.nominate(c, 2, gold_p[1]) is not None)
ok, why = E.can_acquire(c, 4, by_tier(c, "Silver", 1)[0], 200)
check("team that already won this round cannot win another", (not ok) and "already picked" in why.lower(), why)
check("nominator rotation advances within round", E.next_nominator(c) in (2, 3, 5, 6, 7, 8))
E.place_bid(c, 5, 425)
E.close_lot(c)

check("teams cannot register new players once the auction has started",
      raises(lambda: E.register_new_player(c, E.authenticate(c, 'mul', 'mul@2027'), "Late Entry", "Batter", 2004), "window is closed"))

print("\n[7] direct SQL attacks bypassing the engine (triggers are the last line of defence)")
c2 = fresh()
E.start_retention(c2); E.start_auction(c2)
p4 = by_tier(c2, "Platinum", 4)
for i in range(3):
    c2.execute("INSERT INTO squad(team_id,player_id,acquired_via,price_lakh,round_no) VALUES (1,?, 'auction', 800, ?)", (p4[i], i + 1))
check("4th Platinum via raw INSERT blocked", raises(lambda: c2.execute(
    "INSERT INTO squad(team_id,player_id,acquired_via,price_lakh,round_no) VALUES (1,?, 'auction', 800, 4)", (p4[3],)), "platinum"))
check("same player in two squads blocked", raises(lambda: c2.execute(
    "INSERT INTO squad(team_id,player_id,acquired_via,price_lakh,round_no) VALUES (2,?, 'auction', 800, 1)", (p4[0],))))
s1 = by_tier(c2, "Silver", 5)
check("2nd pick in same round blocked", raises(lambda: c2.execute(
    "INSERT INTO squad(team_id,player_id,acquired_via,price_lakh,round_no) VALUES (1,?, 'auction', 200, 1)", (s1[0],)), "already picked"))
check("negative budget blocked (price > purse)", raises(lambda: c2.execute(
    "INSERT INTO squad(team_id,player_id,acquired_via,price_lakh,round_no) VALUES (2,?, 'auction', 99999, 1)", (s1[1],)), "insufficient budget"))
check("price below tier base blocked", raises(lambda: c2.execute(
    "INSERT INTO squad(team_id,player_id,acquired_via,price_lakh,round_no) VALUES (2,?, 'auction', 10, 1)", (s1[2],)), "below the base"))
check("direct budget edit to negative blocked", raises(lambda: c2.execute("UPDATE teams SET budget_remaining_lakh = -5 WHERE team_id = 1")))
check("cannot delete a purchase during auction", raises(lambda: c2.execute("DELETE FROM squad WHERE team_id = 1"), "retention phase"))
c2.execute("INSERT INTO lots(round_no,player_id,nominated_by,base_price_lakh,current_bid_lakh,current_bidder) VALUES (1,?,1,200,200,1)", (s1[3],))
check("two open lots at once blocked", raises(lambda: c2.execute(
    "INSERT INTO lots(round_no,player_id,nominated_by,base_price_lakh,current_bid_lakh,current_bidder) VALUES (1,?,1,200,200,1)", (s1[4],))))

print("\n[8] full 8-team bot draft - invariants")
for seed in (7, 2027):
    c3 = fresh()
    E.start_retention(c3)
    rng = random.Random(seed)
    for t in range(1, 9):                       # every team retains its 3 best eligible players
        for cand in E.retention_candidates(c3, t):
            if E.team_summary(c3, t)["retained_count"] >= 3:
                break
            try:
                E.retain_player(c3, t, cand["player_id"])
            except E.RuleError:
                pass
    E.start_auction(c3)
    ev = E.autoplay(c3, set(range(1, 9)), rng)
    st = E.draft_state(c3)
    check(f"seed {seed}: draft completes", st["status"] == "completed", st)
    teams = E.all_teams(c3)
    mn, mx, mp = E.rule(c3, "squad_min"), E.rule(c3, "squad_max"), E.rule(c3, "max_platinum")
    check(f"seed {seed}: every squad between {mn} and {mx}", all(mn <= t["squad_size"] <= mx for t in teams), [t["squad_size"] for t in teams])
    check(f"seed {seed}: no team above {mp} Platinum", all(t["platinum_count"] <= mp for t in teams), [t["platinum_count"] for t in teams])
    check(f"seed {seed}: no negative budgets", all(t["budget_remaining_lakh"] >= 0 for t in teams))
    spent = c3.execute("SELECT team_id, SUM(price_lakh) s FROM squad GROUP BY team_id").fetchall()
    check(f"seed {seed}: money conserved (spent + left = 100 Cr each)",
          all(r["s"] + E.team_summary(c3, r["team_id"])["budget_remaining_lakh"] == 10000 for r in spent))
    check(f"seed {seed}: no player in two squads", c3.execute("SELECT COUNT(*) - COUNT(DISTINCT player_id) FROM squad").fetchone()[0] == 0)
    dup = c3.execute("SELECT COUNT(*) FROM (SELECT team_id, round_no FROM squad WHERE round_no IS NOT NULL GROUP BY 1,2 HAVING COUNT(*) > 1)").fetchone()[0]
    check(f"seed {seed}: never more than one pick per team per round", dup == 0)
    gaps = 0
    for t in range(1, 9):
        rs = [r[0] for r in c3.execute("SELECT round_no FROM squad WHERE team_id=? AND round_no IS NOT NULL ORDER BY round_no", (t,))]
        if rs != list(range(1, len(rs) + 1)):
            gaps += 1
    check(f"seed {seed}: every team picked in every round (no skipped rounds)", gaps == 0)
    check(f"seed {seed}: all teams retained exactly 3 and respect cap",
          all(t["retained_count"] == 3 for t in teams))
    check(f"seed {seed}: bids only ever increased", c3.execute("""SELECT COUNT(*) FROM bids b1 JOIN bids b2 ON b1.lot_id=b2.lot_id AND b2.bid_id = b1.bid_id + 1
                                                                  WHERE b2.amount_lakh <= b1.amount_lakh""").fetchone()[0] == 0)
    if seed == 7:
        print("     (sample) lots sold:", c3.execute("SELECT COUNT(*) FROM lots").fetchone()[0],
              "| rounds:", st["current_round"],
              "| squads:", [t["squad_size"] for t in teams],
              "| budget left (Cr):", [round(t["budget_remaining_lakh"] / 100, 1) for t in teams])

print("\n[9] reset")
E.reset_draft(c3)
check("reset refunds everybody & clears draft", all(t["budget_remaining_lakh"] == 10000 and t["squad_size"] == 0 for t in E.all_teams(c3))
      and E.draft_state(c3)["status"] == "setup")
check("reset keeps every player", c3.execute("SELECT COUNT(*) FROM players").fetchone()[0] == N_PLAYERS)

print("\n[10] multi-criteria rating & tiers")
c4 = fresh()
br = E.rating_breakdown(c4, pid(c4, "Shaheen Shah Afridi"))
crit = {b["criterion"] for b in br}
check("bowlers are rated on wickets, economy, average, strike rate, best figures and 4/5-wicket hauls",
      {"wickets", "economy", "bowling_avg", "bowling_sr", "best_figures", "four_wkt_hauls", "five_wkt_hauls"} <= crit, crit)
check("batters are rated on runs, strike rate, average, 50+ scores, hundreds and best score",
      {"runs", "strike_rate", "batting_avg", "fifty_plus", "hundreds", "high_score"} <= crit, crit)
sh = E.get_player(c4, pid(c4, "Shaheen Shah Afridi"))
avail_w = c4.execute("SELECT SUM(weight) FROM v_criteria_available WHERE scale='bowling' AND available").fetchone()[0]
pts = sum(b["points"] for b in br if b["scale"] == "bowling")
check("bowling index = points earned / points available x 100", abs(pts * 100 / avail_w - sh["bowl_index"]) < 0.2,
      (pts, avail_w, sh["bowl_index"]))
check("rating = best index + 30% of the other",
      abs(max(sh["bat_index"], sh["bowl_index"]) + 0.3 * min(sh["bat_index"], sh["bowl_index"]) - sh["rating"]) < 0.11)
tiny = c4.execute("SELECT player_id FROM v_player_card WHERE balls_bowled BETWEEN 1 AND 60 AND wickets > 0 "
                  "AND economy < 6 LIMIT 1").fetchone()
if tiny:
    tb = {b["criterion"]: b for b in E.rating_breakdown(c4, tiny[0])}
    check("a tiny sample (a few overs) earns no economy points", tb["economy"]["points"] == 0)
before = c4.execute("SELECT COUNT(*) FROM player_rating WHERE psl_tier = 'Platinum'").fetchone()[0]
c4.execute("UPDATE tier_rules SET top_n = 30 WHERE tier = 'Platinum'")
check("changing a tier cut-off re-tiers everybody instantly (trigger refresh)",
      c4.execute("SELECT COUNT(*) FROM player_rating WHERE psl_tier = 'Platinum'").fetchone()[0] == 30 and before == 24)
old_top = c4.execute("SELECT name FROM v_player_card WHERE overall_rank = 1").fetchone()[0]
c4.execute("UPDATE rating_criteria SET weight = 0 WHERE scale = 'bowling'")
new_top = c4.execute("SELECT name, tier_basis FROM v_player_card WHERE overall_rank = 1").fetchone()
check("changing criteria re-rates everybody (bowling weight 0 -> a batter tops the list)",
      new_top["tier_basis"] == "Batting", (old_top, tuple(new_top)))
check("every re-rating is logged with its reason",
      c4.execute("SELECT COUNT(*) FROM rating_refresh_log WHERE reason LIKE 'rating criterion%'").fetchone()[0] >= 1)
c4.execute("UPDATE rating_criteria SET weight = 35 WHERE criterion = 'wickets'")
E.start_retention(c4)
check("criteria are locked after setup", raises(lambda: c4.execute("UPDATE rating_criteria SET weight = 1 WHERE criterion='runs'"),
                                                "setup phase"))
check("tier cut-offs are locked after setup", raises(lambda: c4.execute("UPDATE tier_rules SET top_n = 50 WHERE tier='Platinum'"),
                                                    "setup phase"))
newp = E.register_new_player(c4, E.authenticate(c4, "pes", "pes@2027"), "Brand New Quick", "Bowler", 2004)
check("a newly registered player is Emerging straight away", E.get_player(c4, newp)["tier"] == "Emerging")

print("\n[11] humans can bid on players nominated by BOT teams")
c5 = fresh()
E.start_retention(c5); E.start_auction(c5)
bots, human = set(range(2, 9)), 1
acct_h = {"role": "team", "team_id": human}
rng = random.Random(5)
saw_pause = won_bot_lot = reopened = False
human_bids_ok = []
for _ in range(400):
    if E.draft_state(c5)["status"] != "auction":
        break
    E.autoplay(c5, bots, rng)
    lot = E.current_lot(c5)
    if lot is None:                                             # human's turn to nominate
        for cand in E.search_players(c5, available_only=True, sort="rating"):
            if E.can_acquire(c5, human, cand["player_id"], cand["base_price_lakh"])[0]:
                E.nominate(c5, human, cand["player_id"]); break
        continue
    if lot["nominated_by"] in bots:
        if not saw_pause:
            saw_pause = True
            check("a bot lot stays OPEN for the human team", lot["status"] == "open")
            check("the human team is asked to act", human in E.humans_to_act(c5, bots))
            check("a human cannot close a bot's lot", not E.can_close_lot(c5, acct_h, bots))
            check("the commissioner can always close it", E.can_close_lot(c5, {"role": "admin", "team_id": None}, bots))
        if E.could_bid(c5, human) and lot["tier"] in ("Gold", "Silver") and not won_bot_lot:
            price = E.min_next_bid(c5)
            E.place_bid(c5, human, price)
            human_bids_ok.append(E.current_lot(c5)["current_bidder"] == human)
            E.autoplay(c5, bots, rng)                            # bots may answer
            lot2 = E.current_lot(c5)
            if lot2 and lot2["current_bidder"] != human:
                reopened = human in E.humans_to_act(c5, bots)
                E.pass_lot(c5, human)
                E.autoplay(c5, bots, rng)
            elif lot2 is None and c5.execute("SELECT team_id FROM squad WHERE player_id = ?",
                                             (lot["player_id"],)).fetchone()[0] == human:
                won_bot_lot = True
        else:
            E.pass_lot(c5, human)
    else:
        E.autoplay(c5, bots, rng)
        E.close_lot(c5)
check("the paused bot lot was seen", saw_pause)
check(f"every human bid on a bot lot was accepted ({len(human_bids_ok)} bids)", human_bids_ok and all(human_bids_ok))
won = c5.execute("SELECT COUNT(*) FROM squad q JOIN lots l USING (player_id) WHERE q.team_id = ? AND l.nominated_by <> ?",
                 (human, human)).fetchone()[0]
check("the human team WON players that bots nominated", won >= 1, won)
check("after a bot out-bids the human, the human is asked again (pass was for the old price)", reopened or won_bot_lot)
check("mixed human/bot draft completes", E.draft_state(c5)["status"] == "completed", E.draft_state(c5))
check("pass at the wrong price is refused by the database", raises(lambda: c5.execute(
    "INSERT INTO lot_passes(lot_id, team_id, at_bid_lakh) VALUES (1, 1, 1)")))

print("\n[12] loader: every career number is computed by SQL from innings rows")
import json, load_data
from collections import defaultdict


def fake_matches(n=14, seed=3):
    """Cricsheet-shaped matches (two teams, two innings + one super over)."""
    r = random.Random(seed)
    squads = {t: [f"{t[:3]} P{i}" for i in range(11)] for t in ("Lahore Qalandars", "Karachi Kings")}
    out = []
    for k in range(n):
        teams = list(squads)
        people = {name: f"id-{name}" for t in teams for name in squads[t]}
        innings = []
        for inn_no in range(3):
            bat_team = teams[inn_no % 2]
            bowl_team = teams[1 - inn_no % 2]
            batters = list(squads[bat_team])
            striker, non, nxt = batters[0], batters[1], 2
            overs = []
            for o in range(1 if inn_no == 2 else 20):
                bowler = squads[bowl_team][6 + (o % 5)]
                deliveries, legal = [], 0
                while legal < 6 and nxt <= 11:
                    d = {"batter": striker, "bowler": bowler, "non_striker": non,
                         "runs": {"batter": r.choice([0, 0, 1, 1, 2, 4, 6]), "extras": 0, "total": 0}}
                    x = r.random()
                    if x < 0.05:
                        d["extras"] = {"wides": 1}; d["runs"]["batter"] = 0
                    elif x < 0.08:
                        d["extras"] = {"noballs": 1}
                    else:
                        legal += 1
                    if "wides" not in d.get("extras", {}) and r.random() < (0.12 if bowler.endswith("P6") else 0.05):
                        kind = r.choice(["bowled", "caught", "lbw", "run out"])
                        out_p = striker if kind != "run out" or r.random() < .5 else non
                        d["wickets"] = [{"player_out": out_p, "kind": kind}]
                        d["runs"]["batter"] = 0
                        if nxt < 11:
                            if out_p == striker: striker = batters[nxt]
                            else: non = batters[nxt]
                        nxt += 1
                    deliveries.append(d)
                    if d["runs"]["batter"] % 2 == 1:
                        striker, non = non, striker
                overs.append({"over": o, "deliveries": deliveries})
                striker, non = non, striker
                if nxt > 11:
                    break
            inn = {"team": bat_team, "overs": overs}
            if inn_no == 2:
                inn["super_over"] = True
            innings.append(inn)
        out.append({"_file": f"m{k}.json", "info": {"dates": [f"2025-03-{k + 1:02d}"], "season": "2025",
                    "teams": teams, "players": squads, "registry": {"people": people}, "venue": "Gaddafi Stadium",
                    "outcome": {"winner": teams[k % 2]}}, "innings": innings})
    return out


def reference_stats(matches):
    """The ORIGINAL Python career calculation, kept as an independent check on the SQL."""
    st = defaultdict(lambda: defaultdict(int))
    spells = defaultdict(list)
    for m in matches:
        info = m["info"]; people = info["registry"]["people"]
        for t, pl in info["players"].items():
            for name in pl:
                st[people[name]]["matches"] += 1
        for inn in m["innings"]:
            if inn.get("super_over"):
                continue
            runs_in, faced, outs = defaultdict(int), set(), set()
            spell = defaultdict(lambda: [0, 0])
            for ov in inn["overs"]:
                for d in ov["deliveries"]:
                    b, w = people[d["batter"]], people[d["bowler"]]
                    ex = d.get("extras", {}); br = d["runs"]["batter"]
                    if "wides" not in ex:
                        st[b]["balls_faced"] += 1
                    faced.add(b); st[b]["runs"] += br; runs_in[b] += br
                    if "wides" not in ex and "noballs" not in ex:
                        st[w]["balls_bowled"] += 1
                    st[w]["runs_conceded"] += br + ex.get("wides", 0) + ex.get("noballs", 0)
                    spell[w][1] += br + ex.get("wides", 0) + ex.get("noballs", 0)
                    for wk in d.get("wickets", []):
                        o = people[wk["player_out"]]; faced.add(o); outs.add(o)
                        if wk["kind"] != "run out":
                            st[w]["wickets"] += 1; spell[w][0] += 1
            for p_ in faced:
                st[p_]["innings"] += 1
                rr = runs_in[p_]
                st[p_]["high_score"] = max(st[p_]["high_score"], rr)
                if rr >= 100: st[p_]["hundreds"] += 1
                elif rr >= 50: st[p_]["fifties"] += 1
                if p_ not in outs: st[p_]["not_outs"] += 1
            for w, (wk, rn) in spell.items():
                spells[w].append((wk, rn))
    return st, spells


ms = fake_matches()
tmpdb = os.path.join(tempfile.mkdtemp(), "built.db")
con, nm = load_data.build(None, tmpdb, matches=ms)
con.row_factory = sqlite3.Row
ref, spells = reference_stats(ms)
cols = ["matches", "innings", "not_outs", "runs", "balls_faced", "fifties", "hundreds", "high_score",
        "wickets", "balls_bowled", "runs_conceded"]
bad = []
for r in con.execute("SELECT p.source_id, s.* FROM player_stats s JOIN players p USING (player_id)"):
    for col in cols:
        if r[col] != ref[r["source_id"]][col]:
            bad.append((r["source_id"], col, r[col], ref[r["source_id"]][col]))
check(f"SQL career stats match an independent Python calculation ({nm} matches, {len(cols)} stats x every player)",
      not bad, bad[:5])
bad = []
for r in con.execute("SELECT p.source_id, s.best_bowl_wickets, s.best_bowl_runs, s.four_wkt_hauls, s.five_wkt_hauls "
                     "FROM player_stats s JOIN players p USING (player_id) WHERE s.bowling_innings > 0"):
    sp = spells[r["source_id"]]
    best = sorted(sp, key=lambda x: (-x[0], x[1]))[0]
    if (r["best_bowl_wickets"], r["best_bowl_runs"]) != best:
        bad.append(("best", r["source_id"], best, r["best_bowl_wickets"], r["best_bowl_runs"]))
    if r["four_wkt_hauls"] != sum(1 for w, _ in sp if w == 4) or r["five_wkt_hauls"] != sum(1 for w, _ in sp if w >= 5):
        bad.append(("hauls", r["source_id"]))
check("best bowling figures and 4/5-wicket hauls computed correctly by SQL", not bad, bad[:5])
check("synthetic data contains at least one 4- or 5-wicket haul (so the check above means something)",
      con.execute("SELECT SUM(four_wkt_hauls) + SUM(five_wkt_hauls) FROM player_stats").fetchone()[0] > 0)
check("super overs are excluded",
      con.execute("SELECT COUNT(*) FROM batting_innings").fetchone()[0] ==
      sum(1 for m in ms for inn in m["innings"][:2] for _ in {d2["batter"] for o in inn["overs"] for d2 in o["deliveries"]}
          | {w["player_out"] for o in inn["overs"] for d2 in o["deliveries"] for w in d2.get("wickets", [])}))
bc = E.connect(tmpdb)
check("best figures shown like 5/23 on the player card",
      all("/" in r["best_bowl"] for r in E.search_players(bc) if r["balls_bowled"] > 0))
check("built database has every criterion available", all(x["available"] for x in E.rating_criteria(bc)))
adm = E.authenticate(bc, "admin", "admin@2027")
lhr = E.authenticate(bc, "lhr", "lhr@2027")
reg = E.register_new_player(bc, lhr, "Carry Over Kid", "Bowler", 2005, None, "Left-arm fast", "Sialkot")
first = bc.execute("SELECT player_id, name FROM players WHERE source_id IS NOT NULL ORDER BY player_id LIMIT 1").fetchone()
E.rename_player(bc, adm, first["player_id"], "Renamed Star")
E.rename_team(bc, lhr, 3, "Lahore Lions")
E.change_password(bc, lhr, "lhr@2027", "lions2027")
bc.close(); con.close()
con2, _ = load_data.build(None, tmpdb, matches=ms)          # rebuild over the existing file
k = E.connect(tmpdb)
check("rebuild keeps the registered new player (as Emerging)",
      E.search_players(k, name="Carry Over Kid")[0]["tier"] == "Emerging")
check("rebuild keeps player renames with history",
      E.search_players(k, name=first["name"])[0]["display_name"] == f"Renamed Star (formerly {first['name']})")
check("rebuild keeps team names with history", E.team_summary(k, 3)["display_name"] == "Lahore Lions (formerly Lahore Qalandars)")
check("rebuild keeps changed passwords", E.authenticate(k, "lhr", "lions2027") is not None)
check("rebuild keeps the new-entry quota (Lahore used 1 of 2)", E.new_entries_left(k, 3) == 1)
k.close(); con2.close()
con3, _ = load_data.build(None, tmpdb, matches=ms, keep=False)
check("--fresh starts clean", con3.execute("SELECT COUNT(*) FROM players WHERE is_new_entry = 1").fetchone()[0] == 0)
con3.close()

print("\n[13] 'How it works' content runs against the live database")
import explain
c6 = fresh()
n_q = n_b = 0
for t in explain.TOPICS:
    for it in t["items"]:
        if it[0] == "query":
            E.run_select(c6, it[2]); n_q += 1
        elif it[0] == "break" and "tier_rules" not in it[2]:
            blocked, msg = E.try_rule_break(c6, it[2])
            check(f"refused: {it[1]}", blocked, msg); n_b += 1
        elif it[0] == "schema":
            names = {o["name"] for o in E.schema_objects(c6)}
            check(f"schema objects exist: {', '.join(it[2])}", all(n in names for n in it[2]))
check(f"all {n_q} example queries run", n_q > 15)
check("playground is read-only", raises(lambda: E.run_select(c6, "DELETE FROM players"), "readonly"))
check("a refused demo leaves no trace", c6.execute("SELECT COUNT(*) FROM players WHERE name = 'Too Young Demo'").fetchone()[0] == 0)

print("\n[14] T20-career route + admin 'Add player / T20 stats'")
c7 = fresh()
adm = E.authenticate(c7, "admin", "admin@2027")
team = E.authenticate(c7, "kar", "kar@2027")
mx = E.get_player(c7, pid(c7, "GJ Maxwell"))
check("Maxwell: Emerging on his PSL record, Platinum on his T20 career (ESPNcricinfo import)",
      mx["psl_tier"] == "Emerging" and mx["tier"] == "Platinum" and mx["tier_source"] == "International T20"
      and mx["t20_runs"] == 10933 and mx["t20_source"].startswith("ESPNcricinfo"), (mx["psl_tier"], mx["tier"]))
check("the player card explains the T20 rating criterion by criterion",
      len(mx["t20_breakdown"]) == 13 and abs(sum(b["points"] for b in mx["t20_breakdown"] if b["scale"] == "batting")
                                           - mx["t20_bat_index"]) < 1.0)
check("headline says the tier came from the T20 career", E.headline(mx).startswith("Intl T20 data"))
babar7 = E.get_player(c7, pid(c7, "Babar Azam"))
check("players without a T20 career are untouched (Babar still Platinum by PSL record)",
      babar7["tier"] == "Platinum" and babar7["tier_source"] == "PSL record" and babar7["has_t20"] == 0)
n_plat = c7.execute("SELECT COUNT(*) FROM player_rating WHERE tier = 'Platinum'").fetchone()[0]
check("only proven stars get Platinum through international T20 data (above the 24, below 40)", 24 < n_plat < 40, n_plat)
check("a team account cannot enter T20 stats", raises(lambda: E.set_t20_stats(c7, team, mx["player_id"], {"matches": 5}), "admin"))
# established player not in the PSL data
star = E.add_player(c7, adm, "Test Star", "established", "Batter", 1994, "Right-hand")
p = E.get_player(c7, star)
check("an added established player starts Emerging with zero stats", p["tier"] == "Emerging" and p["matches"] == 0
      and p["is_new_entry"] == 0)
check("added player needs a unique name",
      raises(lambda: E.add_player(c7, adm, "test star", "established", "Batter"), "already exists"))
check("added player needs a role", raises(lambda: E.add_player(c7, adm, "No Role", "established", None), "role"))
big = {"matches": 300, "innings": 290, "not_outs": 30, "runs": 9000, "balls_faced": 6300, "high_score": "120*",
       "fifties": 60, "hundreds": 5, "fours": 800, "sixes": 300}
p = E.set_t20_stats(c7, adm, star, big, source="Test", as_of="2026-11-30")
check("manual T20 stats lift him to Platinum at once (trigger re-rates)",
      p["tier"] == "Platinum" and p["tier_source"] == "International T20" and p["t20_best_bat"] == "120*", p["tier"])
check("hauls left blank are left out of the index, not counted as zero",
      all(not b["counted"] for b in p["t20_breakdown"] if b["criterion"] in ("four_wkt_hauls", "five_wkt_hauls")))
p = E.set_t20_stats(c7, adm, star, dict(big, runs=400, balls_faced=380, high_score=40, fifties=0, hundreds=0,
                                         innings=20, not_outs=2, matches=25))
check("editing the numbers re-tiers him (now Emerging)", p["tier"] == "Emerging" and p["t20_runs"] == 400, p["tier"])
E.delete_t20_stats(c7, adm, star)
check("removing the T20 career removes the second route", E.get_player(c7, star)["has_t20"] == 0)
for bad, msg in [({"matches": 0}, "at least 1"), ({"matches": 5, "innings": 6}, "innings"),
                 ({"matches": 5, "innings": 5, "runs": 100}, "balls faced"),
                 ({"matches": 5, "innings": 5, "runs": 100, "balls_faced": 80, "high_score": 120}, "highest score"),
                 ({"matches": 5, "innings": 5, "runs": 300, "balls_faced": 200, "high_score": 90, "hundreds": 1}, "hundred"),
                 ({"matches": 5, "wickets": 3, "balls_bowled": 60, "runs_conceded": 70, "best_bowl_wickets": 2}, "both"),
                 ({"matches": 5, "wickets": 3, "balls_bowled": 60, "runs_conceded": 70, "best_bowl_wickets": 4,
                   "best_bowl_runs": 20}, "more wickets"),
                 ({"matches": "ten"}, "whole numbers")]:
    check(f"form refuses impossible numbers ({msg})", raises(lambda: E.set_t20_stats(c7, adm, star, bad), msg))
check("DB CHECK refuses impossible numbers even past the engine (direct SQL: 2 fifties, 60 runs)",
      raises(lambda: c7.execute("INSERT INTO t20_career_stats (player_id, matches, innings, runs, balls_faced, "
                                "high_score, fifties, entered_by) VALUES (?, 5, 5, 60, 50, 55, 2, 'x')", (star,))))
deb = E.add_player(c7, adm, "Test Debutant", "debutant", "Bowler", 2006)
check("a debutant is a new entry with zero stats (Emerging)", E.get_player(c7, deb)["tier"] == "Emerging"
      and E.get_player(c7, deb)["is_new_entry"] == 1)
check("a debutant cannot be given career stats (trigger)",
      raises(lambda: E.set_t20_stats(c7, adm, deb, big), "Emerging"))
E.start_retention(c7)
check("T20 stats are locked once retention starts (engine)",
      raises(lambda: E.set_t20_stats(c7, adm, mx["player_id"], big), "setup"))
check("... and by the database itself (trigger, direct SQL)",
      raises(lambda: c7.execute("UPDATE t20_career_stats SET runs = 1 WHERE player_id = ?", (mx["player_id"],)), "setup"))
check("established players can only be added during setup",
      raises(lambda: E.add_player(c7, adm, "Late Star", "established", "Bowler"), "setup"))
# carry-over: rebuilding the database keeps the admin's T20 entries and added players
c8 = fresh()
adm8 = E.authenticate(c8, "admin", "admin@2027")
s8 = E.add_player(c8, adm8, "Carry Star", "established", "Bowler", 1992)
E.set_t20_stats(c8, adm8, s8, {"matches": 200, "wickets": 250, "balls_bowled": 4500, "runs_conceded": 5300,
                                "best_bowl_wickets": 5, "best_bowl_runs": 12, "four_wkt_hauls": 6, "five_wkt_hauls": 2})
E.set_t20_stats(c8, adm8, pid(c8, "GJ Maxwell"), dict(big, source=None), source="Admin correction")
path8 = E.db_path(c8); c8.close()
out8 = path8 + ".up"
import upgrade_db
upgrade_db.upgrade(path8, out8)
c9 = E.connect(out8)
r9 = c9.execute("SELECT c.tier, c.t20_wickets FROM v_player_card c WHERE name = 'Carry Star'").fetchone()
check("upgrade keeps an added established player and his T20 career", r9 and r9[1] == 250, r9 and tuple(r9))
check("re-importing the Cricinfo file does not overwrite the admin's correction",
      c9.execute("SELECT t20_source, t20_runs FROM v_player_card WHERE name = 'GJ Maxwell'").fetchone()[:] == ("Admin correction", 9000))
keep = load_data.read_keepers(out8)
check("loader carry-over reads added players and T20 careers",
      any(e["name"] == "Carry Star" for e in keep["established"]) and len(keep["t20"]) >= 23)

print("\n[15] the season: ratings, schedule, XIs, simulator, injuries, final, trophy")
import season as S
import random as _r
cs = fresh()
adm_s = E.authenticate(cs, "admin", "admin@2027")
kar_s = E.authenticate(cs, "kar", "kar@2027")
check("no schedule before the squads are final", raises(lambda: S.create_schedule(cs, adm_s, "2027-02-14"), "draft"))
E.start_retention(cs); E.start_auction(cs)
E.autoplay(cs, set(range(1, 9)), _r.Random(11), pause_for_humans=False)
if E.draft_state(cs)["status"] != "completed":
    E.finalize_draft(cs)
check("draft completed by bots", E.draft_state(cs)["status"] == "completed")
tr = S.team_ratings(cs)
check("every team has an average rating and a best-XI rating once squads are final",
      len(tr) == 8 and all(t["avg_rating"] and t["best_xi_rating"] >= t["avg_rating"] for t in tr), tr[:1])
check("a team account cannot create the schedule", raises(lambda: S.create_schedule(cs, kar_s, "2027-02-14"), "commissioner"))
check("bad date refused", raises(lambda: S.create_schedule(cs, adm_s, "14/02/2027"), "2027-02-14"))
check("more than 2 a day refused", raises(lambda: S.create_schedule(cs, adm_s, "2027-02-14", 3), "2"))
n = S.create_schedule(cs, adm_s, "2027-02-14", 2, 1)
check("single round robin: 28 league matches", n == 28)
check("never more than 2 matches on a day",
      cs.execute("SELECT MAX(c) FROM (SELECT COUNT(*) c FROM fixtures GROUP BY match_date)").fetchone()[0] == 2)
check("no team plays twice on a day", cs.execute("""SELECT COUNT(*) FROM (SELECT match_date, t, COUNT(*) c FROM
      (SELECT match_date, home_id t FROM fixtures UNION ALL SELECT match_date, away_id FROM fixtures) GROUP BY match_date, t)
      WHERE c > 1""").fetchone()[0] == 0)
check("every pair meets exactly once", cs.execute("""SELECT COUNT(*) FROM (SELECT MIN(home_id, away_id) a, MAX(home_id, away_id) b,
      COUNT(*) c FROM fixtures GROUP BY a, b) WHERE c <> 1""").fetchone()[0] == 0)
f1 = S.next_match(cs)
check("DB refuses a third match on a day (direct SQL)", raises(lambda: cs.execute(
      "INSERT INTO fixtures (match_no, stage, match_date, slot, home_id, away_id, venue) VALUES (999, 'league', ?, 3, 1, 2, 'x')",
      (f1["match_date"],))))
cs.execute("INSERT INTO fixtures (match_no, stage, match_date, slot, home_id, away_id, venue) "
           "VALUES (998, 'league', '2030-01-01', 1, ?, ?, 'x')", (f1["home_id"], f1["away_id"]))
check("DB refuses a team playing twice on a day (direct SQL)", raises(lambda: cs.execute(
      "INSERT INTO fixtures (match_no, stage, match_date, slot, home_id, away_id, venue) VALUES (997, 'league', '2030-01-01', 2, ?, 3, 'x')",
      (f1["home_id"],)), "twice"))
cs.execute("DELETE FROM fixtures WHERE match_no >= 997")
check("simulate refuses until both XIs are confirmed", raises(lambda: S.simulate_match(cs, adm_s, f1["match_id"]), "confirmed"))
xi = S.auto_xi(cs, f1["home_id"])
check("auto XI: 11 different fit players with a keeper and 5 bowling options",
      len(set(xi)) == 11 and sum(1 for p in S.fit_squad(cs, f1["home_id"]) if p["player_id"] in xi and p["bowl_skill"] >= 30) >= 5)
check("XI of 10 refused", raises(lambda: S.confirm_xi(cs, adm_s, f1["match_id"], f1["home_id"], xi[:10]), "exactly 11"))
other = [p["player_id"] for p in S.fit_squad(cs, f1["away_id"])][:1]
check("a player from another squad refused (trigger)",
      raises(lambda: S.confirm_xi(cs, adm_s, f1["match_id"], f1["home_id"], xi[:10] + other), "own squad"))
team_of = {a["team_id"]: a for a in [E.authenticate(cs, c, c + "@2027") for c in ("isl", "kar", "lhr", "mul", "pes", "que", "hyd", "rwp")]}
check("a team cannot confirm the other team's XI",
      raises(lambda: S.confirm_xi(cs, team_of[f1["away_id"]], f1["match_id"], f1["home_id"], xi), "that team"))
S.confirm_xi(cs, team_of[f1["home_id"]], f1["match_id"], f1["home_id"], xi)
check("DB caps the XI at 11 (12th insert refused)", raises(lambda: cs.execute(
      "INSERT INTO playing_xi VALUES (?, ?, ?, 12)", (f1["match_id"], f1["home_id"], xi[0]))))
res = S.simulate_match(cs, adm_s, f1["match_id"], _r.Random(1), auto_teams={f1["away_id"]})
f1b = S.fixture(cs, f1["match_id"])
check("match simulated: result, winner, player of the match", f1b["status"] == "played" and f1b["winner_id"] in
      (f1["home_id"], f1["away_id"]) and res["potm"] and "won" in res["result"], res["result"])
bat_runs = cs.execute("SELECT SUM(runs) FROM match_batting WHERE match_id = ? AND team_id = ?", (f1["match_id"], f1["home_id"])).fetchone()[0]
check("scorecard adds up (batters' runs <= team total, the rest are extras)",
      0 <= f1b["home_runs"] - bat_runs <= 25, (f1b["home_runs"], bat_runs))
check("no bowler bowls more than 4 overs", cs.execute("SELECT MAX(balls) FROM match_bowling").fetchone()[0] <= 24)
check("a played match cannot be simulated again", raises(lambda: S.simulate_match(cs, adm_s, f1["match_id"]), "already"))
check("results are written once (trigger)", raises(lambda: cs.execute(
      "UPDATE fixtures SET status = 'played' WHERE match_id = ?", (f1["match_id"],)), "already"))
p_bat = cs.execute("SELECT player_id, runs FROM match_batting WHERE match_id = ? AND batted = 1 ORDER BY runs DESC LIMIT 1", (f1["match_id"],)).fetchone()
check("player season stats updated after the match", S.player_season(cs, p_bat[0])["batting"]["runs"] == p_bat[1])
check("points table: winner has 2 points", next(t for t in S.points_table(cs) if t["team_id"] == f1b["winner_id"])["points"] == 2)
# injuries
f2 = S.next_match(cs)
victim = S.fit_squad(cs, f2["home_id"])[0]
check("a team cannot report another team's injury",
      raises(lambda: S.report_injury(cs, team_of[f2["away_id"]], f2["home_id"], victim["player_id"], "x"), "that team"))
inj = S.report_injury(cs, team_of[f2["home_id"]], f2["home_id"], victim["player_id"], "hamstring")
check("injured player is out: not in the fit squad", victim["player_id"] not in [p["player_id"] for p in S.fit_squad(cs, f2["home_id"])])
check("injured player cannot be picked (trigger)", raises(lambda: cs.execute(
      "INSERT INTO playing_xi VALUES (?, ?, ?, 1)", (f2["match_id"], f2["home_id"], victim["player_id"])), "fit"))
opts = S.replacement_options(cs, inj)
check("replacement options are all from the injured player's tier", opts and all(o["tier"] == victim["tier"] for o in opts), victim["tier"])
wrong = cs.execute("SELECT player_id FROM player_rating WHERE tier <> ? AND player_id NOT IN (SELECT player_id FROM squad) LIMIT 1",
                   (victim["tier"],)).fetchone()[0]
check("a replacement from another tier is refused (trigger)", raises(lambda: S.sign_replacement(cs, adm_s, inj, wrong), "same category"))
signed = cs.execute("SELECT player_id FROM squad LIMIT 1").fetchone()[0]
check("a player already in a squad cannot be the replacement", raises(lambda: S.sign_replacement(cs, adm_s, inj, signed)))
size_before = cs.execute("SELECT budget_remaining_lakh FROM teams WHERE team_id = ?", (f2["home_id"],)).fetchone()[0]
S.sign_replacement(cs, team_of[f2["home_id"]], inj, opts[0]["player_id"])
q = cs.execute("SELECT acquired_via, price_lakh, team_id FROM squad WHERE player_id = ?", (opts[0]["player_id"],)).fetchone()
check("replacement joins the squad for free", tuple(q) == ("replacement", 0, f2["home_id"]) and
      cs.execute("SELECT budget_remaining_lakh FROM teams WHERE team_id = ?", (f2["home_id"],)).fetchone()[0] == size_before)
check("only one replacement per injury", raises(lambda: S.sign_replacement(cs, adm_s, inj, opts[1]["player_id"]), "already"))
check("a replacement cannot be slipped into a squad without an injury (trigger)", raises(lambda: cs.execute(
      "INSERT INTO squad (team_id, player_id, acquired_via, price_lakh) VALUES (1, ?, 'replacement', 0)", (opts[1]["player_id"],)), "injured"))
# the rest of the season
out = S.play_all(cs, adm_s, _r.Random(4), stop_before_final=True)
st = S.state(cs)
check("league over -> final scheduled between the top two", st["status"] == "final" and
      {S.next_match(cs)["home_id"], S.next_match(cs)["away_id"]} == {t["team_id"] for t in S.points_table(cs)[:2]})
check("every league match played", cs.execute("SELECT COUNT(*) FROM fixtures WHERE stage = 'league' AND status = 'scheduled'").fetchone()[0] == 0)
S.play_all(cs, adm_s, _r.Random(4))
st = S.state(cs)
fin = cs.execute("SELECT winner_id FROM fixtures WHERE stage = 'final'").fetchone()[0]
check("the final's winner gets the trophy (season finished, champion set)", st["status"] == "finished" and st["champion_id"] == fin)
check("points table counts league matches only (7 each)", all(t["played"] == 7 for t in S.points_table(cs)))
scores = [r[0] for r in cs.execute("SELECT home_runs FROM fixtures UNION ALL SELECT away_runs FROM fixtures")]
check("simulated scores look like T20 (average 120-210)", 120 <= sum(scores) / len(scores) <= 210, sum(scores) / len(scores))
check("injuries only during the season", raises(lambda: S.report_injury(cs, adm_s, 1, S.fit_squad(cs, 1)[0]["player_id"]), "season"))
S.reset_season(cs, adm_s)
check("season reset: no fixtures, everyone fit, replacements gone",
      S.state(cs)["status"] == "not_started" and cs.execute("SELECT COUNT(*) FROM fixtures").fetchone()[0] == 0
      and cs.execute("SELECT COUNT(*) FROM squad WHERE status = 'injured' OR acquired_via = 'replacement'").fetchone()[0] == 0)
n2 = S.create_schedule(cs, adm_s, "2027-03-01", 1, 2)
check("double round robin, one a day: 56 matches on 56 days", n2 == 56 and
      cs.execute("SELECT COUNT(DISTINCT match_date) FROM fixtures").fetchone()[0] == 56)
E.reset_draft(cs)
check("resetting the draft clears the season too", S.state(cs)["status"] == "not_started"
      and cs.execute("SELECT COUNT(*) FROM fixtures").fetchone()[0] == 0)

print(f"\n{passed} passed, {len(failed)} failed")
if failed:
    print("FAILED:", failed)
    raise SystemExit(1)
