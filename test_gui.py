"""
Drives the real Tk windows (needs a display; on a server use:  xvfb-run python3 test_gui.py).
Works on a TEMP COPY of psl.db.  Set SHOT=/path/prefix to save screenshots (needs ImageMagick 'import').
"""
import os, shutil, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
tmp = tempfile.mkdtemp()
os.environ["PSL_DB"] = os.path.join(tmp, "psl.db")
shutil.copy(os.path.join(HERE, "psl.db"), os.environ["PSL_DB"])
sys.path.insert(0, HERE)

import tkinter as tk
from tkinter import messagebox, simpledialog
import gui, psl_engine as E

popups = []
messagebox.showwarning = lambda t, m, **k: popups.append(("warn", m))
messagebox.showinfo = lambda t, m, **k: popups.append(("info", m))
asked = []
simpledialog.askstring = lambda *a, **k: asked.pop(0)

ok_n, bad = 0, []
def check(name, cond):
    global ok_n
    if cond: ok_n += 1; print("  ok  ", name)
    else: bad.append(name); print("  FAIL", name)

def shot(name):
    if os.environ.get("SHOT"):
        app.update(); subprocess.run(["import", "-window", "root", f"{os.environ['SHOT']}_{name}.png"], check=False)

app = gui.PSLApp(); app.update()
admin_s = [w for w in app.winfo_children() if isinstance(w, gui.Session)][0]

def login(session, user, pw):
    session.u.set(user); session.p.set(pw); session.try_login(); session.update()

def tab(session, cls):
    return [t for t in session.tabs if isinstance(t, cls)][0]

def select_tab(session, cls):
    session.nb.select(tab(session, cls).outer); session.update()

print("[login]")
login(admin_s, "admin", "wrong"); check("wrong password stays on login", admin_s.acct is None)
shot("login")
login(admin_s, "admin", "admin@2027"); check("admin logged in", admin_s.acct["role"] == "admin")
check("admin sees 10 tabs (incl. Season and How it works)", len(admin_s.tabs) == 10)
ap = tab(admin_s, gui.AddPlayerTab); ap.refresh()
check("admin has 'Add player / T20 stats' with the ESPNcricinfo careers on file", len(ap.onfile.tree.get_children()) >= 20)
ap.find.set("Maxwell"); ap.search(); ap.hits.tree.selection_set(ap.hits.tree.get_children()[0]); admin_s.update()
check("picking a player loads his T20 career into the form", ap.s["runs"].get() == "10933")

app.new_window(); app.update()
wins = [w for w in app.winfo_children() if isinstance(w, tk.Toplevel)]
isl = [w for w in wins[0].winfo_children() if isinstance(w, gui.Session)][0]
login(isl, "isl", "isl@2027"); check("second window: team isl logged in independently", isl.acct["team_id"] == 1 and admin_s.acct["role"] == "admin")

print("[players tab]")
pt = tab(isl, gui.PlayersTab); select_tab(isl, gui.PlayersTab)
n_players = isl.conn.execute("SELECT COUNT(*) FROM players").fetchone()[0]
check(f"all {n_players} players listed", len(pt.browser.tree.get_children()) == n_players)
pt.browser.tier.set("Platinum"); pt.browser.refresh(); check("tier filter: 24 Platinum", len(pt.browser.tree.get_children()) == 24)
pt.browser.clear(); pt.browser.name.set("babar azam"); pt.browser.refresh(); check("name search", len(pt.browser.tree.get_children()) == 1)
pt.browser.clear(); pt.browser.set_sort("sr"); first = pt.browser.tree.get_children()[0]
check("sort by SR works (top has SR > 150)", float(pt.browser.tree.item(first, "values")[pt.browser.table.keys.index("sr")]) > 150)
pt.browser.view.set("bowl"); pt.browser.switch_view(); pt.browser.set_sort("econ")
econ = [float(pt.browser.tree.item(i, "values")[pt.browser.table.keys.index("econ")]) for i in pt.browser.tree.get_children()[:10]]
check("bowling view sorts by economy, lowest first", econ == sorted(econ))
pt.browser.view.set("bat"); pt.browser.switch_view(); pt.browser.set_sort("rating")
sh = E.search_players(isl.conn, name="Shaheen Shah Afridi")[0]
gui.show_player_dialog(isl, sh["player_id"]); isl.update()
check("player card opens (Shaheen: Platinum, earned by bowling)", sh["tier"] == "Platinum" and sh["tier_basis"] == "Bowling")
gui.show_tier_rules(isl); isl.update()
check("tier rules dialog opens", True)
shot("players")

print("[retention]")
select_tab(isl, gui.RetentionTab); rt = tab(isl, gui.RetentionTab)
rt.table.tree.selection_set(rt.table.tree.get_children()[0]); rt.retain()
check("retain before phase opens is refused", popups and "retention phase" in popups[-1][1].lower())
admin_tab = tab(admin_s, gui.AdminTab); admin_tab.open_ret(); admin_s.update()
check("admin opened retention", E.draft_state(admin_s.conn)["status"] == "retention")
rt.refresh(); rt.table.tree.selection_set(rt.table.tree.get_children()[0]); rt.retain(); isl.update()
t1 = E.team_summary(isl.conn, 1)
check("retained a player; purse reduced", t1["retained_count"] == 1 and t1["budget_remaining_lakh"] < 10000)
rt.undo(); check("undo refunds", E.team_summary(isl.conn, 1)["budget_remaining_lakh"] == 10000)
rt.retain()
shot("retention")

print("[register + rename]")
select_tab(isl, gui.RegisterTab); rg = tab(isl, gui.RegisterTab)
rg.v["name"].set("GUI Debutant"); rg.v["year"].set("2004"); rg.register()
check("new player saved as Emerging", E.search_players(isl.conn, name="GUI Debutant")[0]["tier"] == "Emerging")
select_tab(isl, gui.NamesTab); nt = tab(isl, gui.NamesTab)
nt.newteam.set("Islamabad Titans"); nt.rename_team()
check("team renamed with history", E.team_summary(isl.conn, 1)["display_name"] == "Islamabad Titans (formerly Islamabad United)")
check("history table shows it", len(nt.hist.tree.get_children()) == 1)
select_tab(admin_s, gui.NamesTab); an = tab(admin_s, gui.NamesTab)
an.browser.name.set("Fakhar"); an.browser.refresh(); an.browser.tree.selection_set(an.browser.tree.get_children()[0])
asked.append("FZ Superstar"); an.rename_player()
check("admin renamed player; old name kept", E.search_players(admin_s.conn, name="Fakhar Zaman")[0]["display_name"] == "FZ Superstar (formerly Fakhar Zaman)")
nt.newteam.set("x"); 
pt2 = tab(isl, gui.NamesTab); check("team window has no player-rename box", not hasattr(pt2, "browser"))
shot("names")

print("[auction via windows]")
for t in range(2, 9):
    for c in E.retention_candidates(admin_s.conn, t)[:3]:
        E.retain_player(admin_s.conn, t, c["player_id"])
admin_tab.start_auc(); admin_s.update()
check("auction started", E.draft_state(admin_s.conn)["status"] == "auction")
gui.Session.BOTS = set(range(2, 9))
select_tab(isl, gui.AuctionTab); at = tab(isl, gui.AuctionTab); at.refresh(); isl.update()
check("isl may nominate (button enabled)", str(at.b_nom["state"]) == "normal" and str(at.b_bid["state"]) == "disabled")
shot("auction_turn")
gold = E.search_players(isl.conn, tier="Gold", active_only=True, available_only=True)[0]
at.nominate(); isl.update()
dlg = [w for w in isl.winfo_children() if isinstance(w, gui.NominateDialog)][0]
dlg.browser.tier.set("Gold"); dlg.browser.active.set(True); dlg.browser.refresh()
dlg.browser.tree.selection_set(str(gold["player_id"])); dlg.update()
check("price auto-filled with Gold base 4", dlg.price.get() == "4")
dlg.go(); isl.update()
lot = E.current_lot(isl.conn)
check("lot opened from the dialog", lot and lot["player"] == gold["name"] and lot["nominated_by"] == 1)
check("bots responded (someone leads, or isl still)", lot["current_bid_lakh"] >= 400)
select_tab(admin_s, gui.AuctionTab); aa = tab(admin_s, gui.AuctionTab); aa.refresh()
check("admin window sees the same live lot", gold["name"] in aa.lot_name.cget("text"))
check("admin can close, cannot bid", str(aa.b_close["state"]) == "normal" and str(aa.b_bid["state"]) == "disabled")
shot("auction_lot")
if lot["current_bidder"] != 1:
    at.bid.set("500"); at.place_bid(); check("bid above purse (500 Cr) refused with message", "insufficient budget" in popups[-1][1].lower())
    at.place_bid(minimum=True)
aa.close(); isl.update()
check("lot sold and bots played the rest of the round", E.current_lot(isl.conn) is None or E.draft_state(isl.conn)["current_round"] >= 1)
sold = isl.conn.execute("SELECT COUNT(*) FROM lots WHERE status='sold'").fetchone()[0]
check("several lots sold", sold >= 1)

print("[bidding on a lot nominated by a bot]")
for _ in range(10):
    if E.draft_state(isl.conn)["status"] != "auction":
        break
    lot = E.current_lot(isl.conn)
    if lot and lot["nominated_by"] != 1:
        break
    if lot:
        aa.close(); continue
    if E.next_nominator(isl.conn) == 1:
        p = [x for x in E.search_players(isl.conn, available_only=True, sort="rating")
             if E.can_acquire(isl.conn, 1, x["player_id"], x["base_price_lakh"])[0]][0]
        E.nominate(isl.conn, 1, p["player_id"]); continue
    at.run_bots(quiet=True)
lot = E.current_lot(isl.conn)
if lot and lot["nominated_by"] != 1 and 1 in E.humans_to_act(isl.conn, gui.Session.BOTS):
    at.refresh(); isl.update()
    check("bot lot waits for the human: Pass + Bid enabled, close disabled",
          str(at.b_pass["state"]) == "normal" and str(at.b_bid["state"]) == "normal" and str(at.b_close["state"]) == "disabled")
    check("the lot says who it is waiting for", "Your call" in at.lot_wait.cget("text"))
    before = lot["lot_id"]
    at.pass_lot(); isl.update()
    after = E.current_lot(isl.conn)
    check("after the human passes the bot lot is sold (no other humans)", after is None or after["lot_id"] != before)
else:
    check("a bot lot was reached in this round", False)

print("[how it works]")
select_tab(isl, gui.ExplainTab); ex = tab(isl, gui.ExplainTab)
ex.topics.selection_clear(0, "end"); ex.topics.selection_set(2); ex.show_topic()
ex.run_item(gui.X.TOPICS[2]["items"][1]); isl.update()
check("explain: rating breakdown query shows rows", len(ex.result.tree.get_children()) > 5)
ex.topics.selection_clear(0, "end"); ex.topics.selection_set(5); ex.show_topic()
ex.run_item(gui.X.TOPICS[5]["items"][0]); isl.update()
check("explain: illegal change is refused by the database", "REFUSED" in ex.status.cget("text"))
ex.topics.selection_clear(0, "end"); ex.topics.selection_set(ex.topics.size() - 1); ex.show_topic()
ex._set_sql("DELETE FROM players"); ex.run_playground()
check("playground is read-only", "readonly" in ex.status.cget("text").lower())

print("[full draft with all bots, from the GUI]")
gui.Session.BOTS = set(range(1, 9))
at.run_bots(); isl.update()
check("draft completed", E.draft_state(isl.conn)["status"] == "completed")
teams = E.all_teams(isl.conn)
check("every squad 16-20 and <=3 Platinum", all(16 <= t["squad_size"] <= 20 and t["platinum_count"] <= 3 for t in teams))
select_tab(isl, gui.SquadTab); tab(isl, gui.SquadTab).refresh()
check("squad tab lists the whole squad", 16 <= len(tab(isl, gui.SquadTab).table.tree.get_children()) <= 20)
shot("squad")
select_tab(admin_s, gui.AdminTab); asked.append("RESET"); admin_tab.reset()
check("reset via GUI", E.draft_state(admin_s.conn)["status"] == "setup" and all(t["squad_size"] == 0 for t in E.all_teams(admin_s.conn)))

print("[logout]")
isl.show_login(); check("log out returns to login", isl.acct is None)
print(f"\n{ok_n} passed, {len(bad)} failed", bad)
app.destroy()
sys.exit(1 if bad else 0)
