"""
PSL 2027 Draft & Auction  -  Tkinter interface

    python gui.py

Same engine / database as app.py, so every rule (3-Platinum cap, budget, one pick per round,
retention, name history ...) is enforced by the SQL triggers.

* Text size: use the slider in the top bar (or Ctrl + / Ctrl - / Ctrl 0). Everything scales.
* "New window" lets you log in to several teams at once; auction screens refresh every 2 s.
"""
import json
import math
import os
import weakref

try:
    import tkinter as tk
    from tkinter import filedialog, font as tkfont, messagebox, simpledialog, ttk
except ModuleNotFoundError:
    raise SystemExit(
        "Tkinter is not installed for this Python.\n"
        "  Debian/Ubuntu:  sudo apt install python3-tk\n"
        "  Arch/Manjaro:   sudo pacman -S tk\n"
        "  Fedora:         sudo dnf install python3-tkinter\n"
        "(A custom-built Python in ~/.local needs to be built with Tk support; the system python3 works.)")

import explain as X
import psl_engine as E
import season as S
from psl_engine import RuleError, cr

HERE = os.path.dirname(os.path.abspath(__file__))
SETTINGS = os.path.join(E.APP_DIR, "gui_settings.json")
REFRESH_MS = 2000

LIGHT = dict(bg="#f2f5f7", card="#ffffff", ink="#1c2733", muted="#6a7684", line="#dbe1e7",
             hdr="#0d3b38", hdr2="#176058", accent="#0f766e", accent_dark="#0a5651", accent_soft="#d6eeea",
             hammer="#c2410c", hammer_dark="#9a3412", good="#0f7a3d", head="#e8eef2", stripe="#f8fafb",
             on_accent="#ffffff", field="#ffffff", btn="#e4eaef", btn_active="#d3dce4", btn_off="#eef1f4",
             btn_off_fg="#a3acb6", accent_off="#b7d2cf", hammer_off="#e6c4b5", hdr_active="#22827a",
             tab="#dde4ea", head_active="#dbe4ea", trough="#2f7f77", scroll="#d3dce4", code_bg="#f6f8fa",
             code_fg="#24292f", bad="#b42318", hdr_sub="#9fd0ca", new_bg="#fde7f3", new_fg="#9d174d",
             gold="#d4a017", gold_dark="#8a6508", gold_light="#f7d774")
DARK = dict(bg="#13181d", card="#1c232a", ink="#e2e8ee", muted="#95a2af", line="#2d3741",
            hdr="#0a2422", hdr2="#145049", accent="#26a596", accent_dark="#62d2c3", accent_soft="#1c3d39",
            hammer="#dd6a35", hammer_dark="#f18b5c", good="#52cf8a", head="#222b34", stripe="#192027",
            on_accent="#ffffff", field="#151b21", btn="#29323c", btn_active="#36414d", btn_off="#20272e",
            btn_off_fg="#5e6975", accent_off="#28463f", hammer_off="#4a3328", hdr_active="#1d6c63",
            tab="#222a32", head_active="#2d3741", trough="#1f5d57", scroll="#36414d", code_bg="#0f1418",
            code_fg="#d6dde4", bad="#ff8b7b", hdr_sub="#8fc7bf", new_bg="#4a1f33", new_fg="#f6a8d0",
            gold="#e2b53a", gold_dark="#a77c12", gold_light="#f9df8c")
TIERS_LIGHT = ({"Platinum": ("#e8e2ff", "#4326a3"), "Gold": ("#ffefb3", "#7a5800"),
                "Silver": ("#e6e9ed", "#4a5360"), "Emerging": ("#dff2e8", "#1f6b45")},
               {"Platinum": "#f1edff", "Gold": "#fff7d9", "Silver": "#f3f5f8"})
TIERS_DARK = ({"Platinum": ("#352b66", "#cdbfff"), "Gold": ("#4a3c0c", "#ffd966"),
               "Silver": ("#2f3741", "#c9d1da"), "Emerging": ("#173a2a", "#80e2aa")},
              {"Platinum": "#252040", "Gold": "#2c2713", "Silver": "#212830"})
PAL = dict(LIGHT)
TIER_STYLE = dict(TIERS_LIGHT[0])
ROW_TINT = dict(TIERS_LIGHT[1])


def load_settings():
    try:
        with open(SETTINGS, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_settings(**kw):
    d = load_settings()
    d.update(kw)
    try:
        with open(SETTINGS, "w", encoding="utf-8") as f:
            json.dump(d, f)
    except OSError:
        pass


class Theme:
    """Light / dark.  Switching rebuilds every open window with the other palette."""
    dark = False

    @classmethod
    def set(cls, dark, root=None, save=True):
        cls.dark = bool(dark)
        PAL.clear(); PAL.update(DARK if cls.dark else LIGHT)
        TIER_STYLE.clear(); TIER_STYLE.update((TIERS_DARK if cls.dark else TIERS_LIGHT)[0])
        ROW_TINT.clear(); ROW_TINT.update((TIERS_DARK if cls.dark else TIERS_LIGHT)[1])
        if save:
            save_settings(dark=cls.dark)
        if root is not None:
            make_style(root)
            root.configure(bg=PAL["bg"])
            for s in list(Session.instances):
                try:
                    s.rethemed()
                except tk.TclError:
                    pass
FONTS = {}


# =====================================================================  fonts (the text-size slider)
class Fonts:
    size = 13
    MIN, MAX, BASE_FOR_WIDTHS = 9, 30, 11          # column widths below were designed for ~11 pt
    named = ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont", "TkCaptionFont", "TkTooltipFont")
    deltas = {"body": (0, "normal"), "bold": (0, "bold"), "small": (-2, "normal"), "small_b": (-2, "bold"),
              "h2": (3, "bold"), "h1": (8, "bold"), "tile": (5, "bold"), "huge": (20, "bold")}
    style = None

    @classmethod
    def setup(cls, root):
        try:
            cls.size = max(cls.MIN, min(cls.MAX, int(load_settings().get("font_size", cls.size))))
        except (TypeError, ValueError):
            pass
        fam = tkfont.nametofont("TkDefaultFont").actual("family")
        for k, (d, w) in cls.deltas.items():
            FONTS[k] = tkfont.Font(root=root, family=fam, size=cls.size + d, weight=w)
        cls.style = ttk.Style(root)
        cls.apply(cls.size, save=False)

    @classmethod
    def apply(cls, size, save=True):
        size = max(cls.MIN, min(cls.MAX, int(size)))
        cls.size = size
        for n in cls.named:
            tkfont.nametofont(n).configure(size=size)
        tkfont.nametofont("TkFixedFont").configure(size=max(8, size - 1))
        for k, (d, w) in cls.deltas.items():
            FONTS[k].configure(size=size + d)
        rh = int(tkfont.nametofont("TkDefaultFont").metrics("linespace") * 1.5) + 6
        cls.style.configure("Treeview", rowheight=rh)
        cls.style.configure("Treeview.Heading", font=FONTS["bold"])
        cls.style.configure("TNotebook.Tab", font=FONTS["bold"])
        for t in list(Table.instances):
            try:
                t.rescale(size / cls.BASE_FOR_WIDTHS)
            except tk.TclError:
                pass
        if save:
            save_settings(font_size=size)


def make_style(root):
    s = ttk.Style(root)
    if "clam" in s.theme_names():
        s.theme_use("clam")
    P = PAL
    s.configure(".", background=P["bg"], foreground=P["ink"], bordercolor=P["line"], focuscolor=P["accent"])
    s.configure("TFrame", background=P["bg"])
    s.configure("TLabel", background=P["bg"], foreground=P["ink"])
    s.configure("TButton", padding=(14, 7), background=P["btn"], foreground=P["ink"], borderwidth=1, relief="flat")
    s.map("TButton", background=[("active", P["btn_active"]), ("disabled", P["btn_off"])], foreground=[("disabled", P["btn_off_fg"])])
    s.configure("Accent.TButton", background=P["accent"], foreground=P["on_accent"], borderwidth=0)
    s.map("Accent.TButton", background=[("active", P["accent_dark"]), ("disabled", P["accent_off"])],
          foreground=[("disabled", P["on_accent"])])
    s.configure("Hammer.TButton", background=P["hammer"], foreground=P["on_accent"], borderwidth=0)
    s.map("Hammer.TButton", background=[("active", P["hammer_dark"]), ("disabled", P["hammer_off"])],
          foreground=[("disabled", P["on_accent"])])
    s.configure("Header.TButton", background=P["hdr2"], foreground=P["on_accent"], borderwidth=0, padding=(12, 6))
    s.map("Header.TButton", background=[("active", P["hdr_active"])])
    s.configure("Seg.Toolbutton", background=P["card"], foreground=P["ink"], padding=(18, 7), borderwidth=0, relief="flat")
    s.map("Seg.Toolbutton", background=[("selected", P["accent"]), ("active", P["accent_soft"])],
          foreground=[("selected", P["on_accent"])])
    s.configure("TEntry", padding=6, fieldbackground=P["field"])
    s.configure("TCombobox", padding=5, fieldbackground=P["field"], arrowsize=16)
    s.configure("TCheckbutton", background=P["bg"])
    s.configure("TNotebook", background=P["bg"], borderwidth=0, tabmargins=(0, 6, 0, 0))
    s.configure("TNotebook.Tab", padding=(12, 9), background=P["tab"], foreground=P["muted"], borderwidth=0)
    s.map("TNotebook.Tab", background=[("selected", P["card"])], foreground=[("selected", P["accent_dark"])])
    s.configure("Treeview", background=P["field"], fieldbackground=P["field"], foreground=P["ink"], borderwidth=0)
    s.map("Treeview", background=[("selected", P["accent"])], foreground=[("selected", P["on_accent"])])
    s.configure("Treeview.Heading", background=P["head"], foreground=P["ink"], relief="flat", padding=(8, 7))
    s.map("Treeview.Heading", background=[("active", P["head_active"])])
    s.configure("Header.Horizontal.TScale", background=P["hdr"], troughcolor=P["trough"])
    s.configure("TEntry", foreground=P["ink"], insertcolor=P["ink"])
    s.configure("TCombobox", foreground=P["ink"])
    s.map("TCombobox", fieldbackground=[("readonly", P["field"])], foreground=[("readonly", P["ink"])],
          selectbackground=[("readonly", P["field"])], selectforeground=[("readonly", P["ink"])])
    s.configure("TRadiobutton", background=P["card"], foreground=P["ink"])
    s.map("TRadiobutton", background=[("active", P["card"])])
    s.map("TCheckbutton", background=[("active", P["bg"])])
    s.configure("TCheckbutton", foreground=P["ink"])
    s.configure("Horizontal.TScrollbar", background=P["scroll"], troughcolor=P["bg"], borderwidth=0, arrowsize=14)
    s.configure("Horizontal.TScale", background=P["bg"], troughcolor=P["line"])
    root.option_add("*TCombobox*Listbox.background", P["field"])
    root.option_add("*TCombobox*Listbox.foreground", P["ink"])
    s.configure("Vertical.TScrollbar", background=P["scroll"], troughcolor=P["bg"], borderwidth=0, arrowsize=14)


# =====================================================================  small building blocks
def T(parent, text="", font="body", fg=None, bg=None, **kw):
    """Label that inherits the parent's background."""
    bg = bg or parent.cget("bg")
    return tk.Label(parent, text=text, font=FONTS[font], fg=fg or PAL["ink"], bg=bg, **kw)


class Card(tk.Frame):
    """White panel with a hairline border and an optional small caption."""

    def __init__(self, master, title=None, pad=14, **kw):
        super().__init__(master, bg=PAL["card"], highlightbackground=PAL["line"], highlightthickness=1, **kw)
        if title:
            T(self, title.upper(), "small_b", PAL["muted"], PAL["card"], anchor="w").pack(fill="x", padx=pad, pady=(pad - 2, 0))
        self.body = tk.Frame(self, bg=PAL["card"])
        self.body.pack(fill="both", expand=True, padx=pad, pady=(6 if title else pad, pad))


class Tile(tk.Frame):
    """Caption + big value."""

    def __init__(self, master, caption, value="-", accent=False, font="tile"):
        super().__init__(master, bg=master.cget("bg"))
        self.v = T(self, value, font, PAL["accent"] if accent else PAL["ink"], anchor="w")
        self.c = T(self, caption, "small", PAL["muted"], anchor="w")
        self.v.pack(anchor="w")
        self.c.pack(anchor="w")

    def set(self, value):
        self.v.config(text=value)


def badge(parent, tier):
    bgc, fg = TIER_STYLE[tier]
    return tk.Label(parent, text=f" {tier.upper()} ", bg=bgc, fg=fg, font=FONTS["small_b"], padx=6, pady=2)


def set_badge(lbl, tier):
    bgc, fg = TIER_STYLE[tier]
    lbl.config(text=f" {tier.upper()} ", bg=bgc, fg=fg)


def autowrap(frame, *labels, margin=8):
    for l in labels:
        l._autowrap = True                              # the tab-level re-wrap below leaves these alone
        l.configure(width=1)                            # ask for little width: the label fills its row and wraps to it
    frame.bind("<Configure>", lambda e: [l.config(wraplength=max(120, e.width - margin)) for l in labels])


class Table(tk.Frame):
    """Treeview with scrollbar. columns = [(key, heading, width@11pt, anchor)]. Widths scale with the text size."""
    instances = weakref.WeakSet()

    def __init__(self, master, columns, height=10, flex=False):
        """flex=True: the table asks for only ~3 rows and then grows to fill whatever room the page has, so the page
        itself never has to scroll - only the table does, and only when it really has more rows than fit."""
        super().__init__(master, bg=PAL["card"], highlightbackground=PAL["line"], highlightthickness=1)
        self.rows, self.flex = height, flex
        self.grid_propagate(False)                     # our size is decided by _size(), not by the Treeview inside
        self.keys = [c[0] for c in columns]
        self.base = {c[0]: c[2] for c in columns}
        self.heads = {c[0]: c[1] for c in columns}
        self.tree = ttk.Treeview(self, columns=self.keys, show="headings", height=height, selectmode="browse")
        for key, text, width, anchor in columns:
            self.tree.heading(key, text=text, anchor="w" if anchor == "w" else "e")
            self.tree.column(key, width=width, minwidth=int(width * 0.55), anchor=anchor, stretch=True)
        sb = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        for t, c in ROW_TINT.items():
            self.tree.tag_configure(t, background=c)
        self.tree.tag_configure("stripe", background=PAL["stripe"])
        self.tree.tag_configure("muted", foreground=PAL["muted"])
        self.tree.tag_configure("good", foreground=PAL["good"])
        Table.instances.add(self)
        self.bind("<Configure>", lambda _e: self.fit())
        self.rescale(Fonts.size / Fonts.BASE_FOR_WIDTHS)

    def _size(self):
        f = Fonts.size / Fonts.BASE_FOR_WIDTHS
        try:
            rh = int(ttk.Style(self).lookup("Treeview", "rowheight") or 24)
        except (tk.TclError, ValueError):
            rh = 24
        rows = min(self.rows, 3) if self.flex else self.rows
        w = 120 if self.flex else int(sum(self.base.values()) * f) + 24
        self.configure(width=w, height=(rows + 1) * rh + 4)

    def fit(self):
        """Spread the columns over the width the table really has (no sideways scrolling needed)."""
        avail = self.tree.winfo_width()
        if avail <= 40:
            return
        f = Fonts.size / Fonts.BASE_FOR_WIDTHS
        disp = self.tree.cget("displaycolumns")
        disp = [disp] if isinstance(disp, str) else list(disp)
        shown = self.keys if (not disp or "#all" in disp) else [k for k in disp if k in self.base]
        total = sum(self.base[k] for k in shown) * f
        k = min(1.4, avail / total) if total else 1
        for key in self.keys:
            self.tree.column(key, width=int(self.base[key] * f * k), minwidth=int(self.base[key] * f * 0.4))

    def rescale(self, f):
        self._size()
        self.fit()

    def set_headings(self, mapping):
        for k, text in mapping.items():
            self.tree.heading(k, text=text)

    def load(self, items):
        """items: [(iid, values, tag or None)]"""
        sel = self.selected()
        self.tree.delete(*self.tree.get_children())
        for n, (iid, values, tag) in enumerate(items):
            tags = (tag,) if tag else (("stripe",) if n % 2 else ())
            self.tree.insert("", "end", iid=str(iid), values=values, tags=tags)
        if sel is not None and self.tree.exists(sel):
            self.tree.selection_set(sel)

    def selected(self):
        s = self.tree.selection()
        return s[0] if s else None


def segmented(parent, var, options, command):
    f = tk.Frame(parent, bg=PAL["line"], padx=1, pady=1)
    for text, val in options:
        ttk.Radiobutton(f, text=text, value=val, variable=var, style="Seg.Toolbutton", command=command).pack(side="left")
    return f


def center_on(win, parent, w, h):
    sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
    w, h = min(w, sw - 60), min(h, sh - 100)
    x = parent.winfo_rootx() + max(0, (parent.winfo_width() - w) // 2)
    y = parent.winfo_rooty() + 40
    win.geometry(f"{w}x{h}+{max(0, min(x, sw - w))}+{max(0, min(y, sh - h - 40))}")


def scaled(n):
    return int(n * Fonts.size / Fonts.BASE_FOR_WIDTHS)


class Scroller:
    """Puts a frame on a canvas with scroll bars that appear only when the content does not fit
    (large text sizes, small screens).  When it fits, the frame simply fills the window, so
    layouts that stretch (tables with expand=True) behave exactly as before."""
    by_canvas = weakref.WeakValueDictionary()        # canvas path -> Scroller (for the mouse wheel)

    def __init__(self, outer, bg):
        self.outer = outer
        self.canvas = tk.Canvas(outer, bg=bg, highlightthickness=0, bd=0)
        self.vsb = ttk.Scrollbar(outer, orient="vertical", command=self.canvas.yview)
        self.hsb = ttk.Scrollbar(outer, orient="horizontal", command=self.canvas.xview)
        self.canvas.configure(yscrollcommand=self.vsb.set, xscrollcommand=self.hsb.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        outer.rowconfigure(0, weight=1)
        outer.columnconfigure(0, weight=1)
        self.inner, self._win, self._shown = None, None, (False, False)
        Scroller.by_canvas[str(self.canvas)] = self

    def attach(self, inner):
        self.inner = inner
        self._win = self.canvas.create_window(0, 0, window=inner, anchor="nw")
        self.canvas.bind("<Configure>", self._fit)
        self.canvas.bind("<Map>", self._fit, add="+")
        inner.bind("<Configure>", self._fit, add="+")
        return inner

    def _fit(self, _e=None):
        try:
            cw, ch = self.canvas.winfo_width(), self.canvas.winfo_height()
        except tk.TclError:
            return                                    # window already closed
        if cw <= 1 or ch <= 1 or not self.canvas.winfo_ismapped():
            return
        rw, rh = self.inner.winfo_reqwidth(), self.inner.winfo_reqheight()
        w, h = max(cw, rw), max(ch, rh)
        self.canvas.itemconfigure(self._win, width=w, height=h)
        self.canvas.configure(scrollregion=(0, 0, w, h))
        need = (rh > (ch - 40 if self._shown[0] else ch + 1),          # hysteresis: a bar appearing narrows the page,
                rw > (cw - 4 if self._shown[1] else cw + 1))           # which can make the content taller - never flip back at once
        if need != self._shown:                       # show a bar only when it is needed
            self._shown = need
            (self.vsb.grid(row=0, column=1, sticky="ns") if need[0] else self.vsb.grid_remove())
            (self.hsb.grid(row=1, column=0, sticky="ew") if need[1] else self.hsb.grid_remove())
            if not need[0]:
                self.canvas.yview_moveto(0)
            if not need[1]:
                self.canvas.xview_moveto(0)

    @staticmethod
    def wheel(event):
        """Mouse wheel scrolls the page under the pointer, unless a table / text box handles it itself."""
        w = event.widget
        try:
            if w.winfo_class() in ("Treeview", "Text", "Listbox", "TCombobox"):
                return                                  # they scroll themselves
        except (AttributeError, tk.TclError):
            return                                      # e.g. a combobox drop-down (given as a string)
        sc = None
        while w is not None:                            # nearest scroll area that contains the pointer
            sc = Scroller.by_canvas.get(str(w))
            if sc is not None and sc._shown[0]:
                break
            sc, w = None, getattr(w, "master", None)
        if sc is None:
            return
        if getattr(event, "num", None) == 4 or getattr(event, "delta", 0) > 0:
            step = -1
        else:
            step = 1
        sc.canvas.yview_scroll(step * 3, "units")


def scroll_area(win, bg=None):
    """Fill a Toplevel with a scrollable area and return the frame to put the content in."""
    bg = bg or PAL["bg"]
    outer = tk.Frame(win, bg=bg)
    outer.pack(fill="both", expand=True)
    sc = Scroller(outer, bg)
    return sc.attach(tk.Frame(sc.canvas, bg=bg))


def install_wheel(root):
    for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
        root.bind_all(seq, Scroller.wheel, add="+")


# =====================================================================  player details & tier rules
def na(v, unknown="-"):
    """None -> '-' (not applicable) or 'n/a' (needs match-by-match data)."""
    return unknown if v is None else v


def fmt_num(v):
    if v is None:
        return "-"
    return f"{v:g}" if isinstance(v, float) else str(v)


def balls_text(n, scale):
    if not n:
        return "-"
    return f"{n}+ balls faced" if scale == "batting" else f"{n // 6}+ overs bowled"


def show_player_dialog(ui, pid):
    p = E.get_player(ui.conn, pid)
    d = tk.Toplevel(ui)
    d.title(p["name"])
    d.configure(bg=PAL["bg"])
    center_on(d, ui.winfo_toplevel(), scaled(1040), scaled(860))
    body = scroll_area(d)
    head = tk.Frame(body, bg=PAL["card"], highlightbackground=PAL["line"], highlightthickness=1)
    head.pack(fill="x", padx=16, pady=(16, 8))
    row = tk.Frame(head, bg=PAL["card"])
    row.pack(fill="x", padx=16, pady=(14, 2))
    T(row, p["display_name"], "h1", bg=PAL["card"]).pack(side="left")
    badge(row, p["tier"]).pack(side="left", padx=12)
    if p["is_new_entry"]:
        tk.Label(row, text=" NEW ENTRY ", bg=PAL["new_bg"], fg=PAL["new_fg"], font=FONTS["small_b"]).pack(side="left")
    T(head, f"{p['role'] or '-'}   |   bat: {p['batting_style'] or '-'}   |   bowl: {p['bowling_style'] or '-'}   |   born "
            f"{p['birth_year'] or '-'}   |   {p['city'] or '-'}   |   {p['matches']} matches "
            f"({p['first_season'] or '-'} to {p['last_season'] or '-'})", "body", PAL["muted"], PAL["card"]).pack(anchor="w", padx=16)
    if p["is_new_entry"]:
        why = "New entry - always Emerging until he has played"
    else:
        bonus = E.rule(ui.conn, "allrounder_bonus_pct")
        hi, lo = max(p["bat_index"], p["bowl_index"]), min(p["bat_index"], p["bowl_index"])
        why = (f"PSL rating {p['rating']:g} = best index {hi:g} + {bonus}% of the other ({lo:g})   ->   "
               f"rank {p['overall_rank']}   ->   {p['psl_tier']}"
               + (f"  (earned by {p['tier_basis'].lower()})" if p["tier_source"] == "PSL record" else ""))
    T(head, why, "bold", PAL["accent_dark"] if p["tier_source"] == "PSL record" else PAL["muted"], PAL["card"],
      wraplength=scaled(960), justify="left").pack(anchor="w", padx=16, pady=(4, 0))
    if p["has_t20"]:
        line = (f"Classified {p['tier']} based on international T20 data (T20Is + T20 leagues worldwide): "
                f"rating {p['t20_rating']:g}" if p["tier_source"] == "International T20" else
                f"International T20 data: rating {p['t20_rating']:g} -> {p['t20_tier'] or 'no tier'} "
                "(not higher than his PSL tier)")
        T(head, line, "bold", PAL["accent_dark"] if p["tier_source"] == "International T20" else PAL["muted"],
          PAL["card"]).pack(anchor="w", padx=16)
    T(head, f"Base price {cr(p['base_price_lakh'])}   -   retention {cr(p['retention_price_lakh'])}"
      + (f"   -   in squad: {p['squad']['name']} ({cr(p['squad']['price_lakh'])})" if p["squad"] else ""),
      "body", PAL["ink"], PAL["card"]).pack(anchor="w", padx=16, pady=(2, 14))

    cards = tk.Frame(body, bg=PAL["bg"])
    cards.pack(fill="x", padx=16)
    cards.columnconfigure((0, 1), weight=1, uniform="x")
    bat = Card(cards, f"Batting   (index {p['bat_index']:g} / 100)")
    bat.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
    bowl = Card(cards, f"Bowling   (index {p['bowl_index']:g} / 100)")
    bowl.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
    bt = [("Runs", p["runs"]), ("Strike rate", f"{p['strike_rate']:.1f}"), ("Average", na(p["batting_avg"])),
          ("BEST SCORE", p["best_bat"]), ("50s / 100s", f"{p['fifties']} / {p['hundreds']}"),
          ("4s / 6s", f"{p['fours']} / {p['sixes']}"), ("Innings / not out", f"{p['innings']} / {p['not_outs']}"),
          ("Ducks", na(p["ducks"], "n/a"))]
    bw = [("Wickets", p["wickets"]), ("Economy", na(p["economy"])), ("Average", na(p["bowling_avg"])),
          ("BEST FIGURES", p["best_bowl"]), ("Strike rate", na(p["bowling_sr"])),
          ("4-wkt hauls", na(p["four_wkt_hauls"], "n/a")), ("5-wkt hauls", na(p["five_wkt_hauls"], "n/a")),
          ("Overs", f"{p['balls_bowled'] // 6}.{p['balls_bowled'] % 6}")]
    for card, items in ((bat.body, bt), (bowl.body, bw)):
        for i, (cap, val) in enumerate(items):
            Tile(card, cap, str(val), accent=cap.startswith("BEST"), font="bold").grid(
                row=i // 4, column=i % 4, sticky="w", padx=(0, 18), pady=4)

    nb = ttk.Notebook(body)
    nb.pack(fill="both", expand=True, padx=16, pady=(10, 4))
    # -- rating breakdown: points per criterion
    br = tk.Frame(nb, bg=PAL["bg"], padx=8, pady=8)
    nb.add(br, text="  Why this tier  ")
    br.columnconfigure((0, 1), weight=1, uniform="b")
    for col, scale in enumerate(("batting", "bowling")):
        tb = Table(br, [("c", "Criterion", 190, "w"), ("v", "Value", 80, "e"), ("p", "Points", 90, "e")], height=7)
        tb.grid(row=0, column=col, sticky="nsew", padx=(0, 6) if col == 0 else (6, 0))
        items = []
        for i, b in enumerate(x for x in p["breakdown"] if x["scale"] == scale):
            if not b["available"]:
                val, pts, tag = "no data", "-", "muted"
            elif b["value"] is not None and b["sample"] < b["min_balls"]:
                val, pts, tag = fmt_num(round(b["value"], 2)), f"0 (needs {balls_text(b['min_balls'], scale)})", "muted"
            else:
                val = p["best_bowl"] if b["criterion"] == "best_figures" else fmt_num(
                    None if b["value"] is None else round(b["value"], 2))
                pts, tag = f"{b['points']:g} / {b['weight']:g}", None
            items.append((i, [b["label"], val, pts], tag))
        tb.load(items)
    T(br, "Each criterion scores from 0 (at the 'poor' value) to its full weight (at the 'excellent' value). "
          "Criteria marked 'no data' need the match files and are left out of the index.",
      "small", PAL["muted"], wraplength=scaled(940), justify="left").grid(row=1, column=0, columnspan=2, sticky="w", pady=(6, 0))
    # -- whole T20 career (internationals + leagues), the second route into a tier
    if p["has_t20"]:
        tf = tk.Frame(nb, bg=PAL["bg"], padx=8, pady=8)
        nb.add(tf, text="  International T20  ")
        tiles = tk.Frame(tf, bg=PAL["bg"])
        tiles.pack(fill="x", pady=(0, 6))
        for i, (cap, val) in enumerate([
                ("Matches", p["t20_matches"]), ("Runs", p["t20_runs"]), ("Strike rate", na(p["t20_strike_rate"])),
                ("Average", na(p["t20_batting_avg"])), ("Best", p["t20_best_bat"]),
                ("50s / 100s", f"{p['t20_fifties']} / {p['t20_hundreds']}"), ("Wickets", p["t20_wickets"]),
                ("Economy", na(p["t20_economy"])), ("Best figures", na(p["t20_best_bowl"])),
                ("4w / 5w", f"{na(p['t20_four_wkt'])} / {na(p['t20_five_wkt'])}")]):
            Tile(tiles, cap, str(val), font="bold").grid(row=0, column=i, sticky="w", padx=(0, 16))
        tf2 = tk.Frame(tf, bg=PAL["bg"])
        tf2.pack(fill="both", expand=True)
        tf2.columnconfigure((0, 1), weight=1, uniform="t")
        for col, scale in enumerate(("batting", "bowling")):
            idx = p["t20_bat_index"] if scale == "batting" else p["t20_bowl_index"]
            tb = Table(tf2, [("c", f"{scale.capitalize()} (index {idx:g})", 190, "w"), ("v", "Value", 80, "e"),
                             ("p", "Points", 90, "e")], height=6)
            tb.grid(row=0, column=col, sticky="nsew", padx=(0, 6) if col == 0 else (6, 0))
            items = []
            for i, b in enumerate(x for x in p["t20_breakdown"] if x["scale"] == scale):
                if not b["counted"]:
                    val, pts, tag = "not given", "left out", "muted"
                elif b["sample"] < b["min_balls"]:
                    val, pts, tag = fmt_num(round(b["value"], 2)), f"0 (needs {balls_text(b['min_balls'], scale)})", "muted"
                else:
                    val = p["t20_best_bowl"] if b["criterion"] == "best_figures" else fmt_num(round(b["value"], 2))
                    pts, tag = f"{b['points']:g} / {b['weight']:g}", None
                items.append((i, [b["label"], val, pts], tag))
            tb.load(items)
        src = f"Source: {p['t20_source']}" + (f"  -  {p['t20_source_url']}" if p["t20_source_url"] else "") \
              + (f"  -  as of {p['t20_as_of']}" if p["t20_as_of"] else "")
        T(tf, src, "small", PAL["muted"], wraplength=scaled(940), justify="left").pack(anchor="w", pady=(6, 0))
    # -- this season (simulated matches), updated after every match
    ss = S.player_season(ui.conn, pid)
    if ss["batting"] or ss["bowling"] or ss["injury"] or ss["replaced"]:
        sf = tk.Frame(nb, bg=PAL["bg"], padx=8, pady=8)
        nb.add(sf, text="  PSL 2027 season  ")
        if ss["injury"]:
            T(sf, f"INJURED: {ss['injury']['note']} - out for the season", "bold", PAL["bad"]).pack(anchor="w", pady=(0, 6))
        if ss["replaced"]:
            T(sf, f"Signed as injury replacement for {ss['replaced']['injured']}", "bold", PAL["accent_dark"]).pack(anchor="w", pady=(0, 6))
        tiles = tk.Frame(sf, bg=PAL["bg"])
        tiles.pack(fill="x")
        b, w = ss["batting"] or {}, ss["bowling"] or {}
        for i, (cap, val) in enumerate([("Matches", max(b.get("matches") or 0, w.get("matches") or 0)),
                                        ("Runs", b.get("runs", 0)), ("Strike rate", na(b.get("strike_rate"))),
                                        ("Average", na(b.get("average"))), ("Best", b.get("best", "-")),
                                        ("50s / 100s", f"{b.get('fifties', 0)} / {b.get('hundreds', 0)}"),
                                        ("Wickets", w.get("wickets", 0)), ("Economy", na(w.get("economy"))),
                                        ("Best figures", w.get("best") or "-")]):
            Tile(tiles, cap, str(val), font="bold").grid(row=0, column=i, sticky="w", padx=(0, 16))
        T(sf, "Built from the scorecards of the simulated matches (views v_season_batting and v_season_bowling), so it "
              "updates after every match. His real PSL record and his tier are not changed.",
          "small", PAL["muted"], wraplength=scaled(940), justify="left").pack(anchor="w", pady=(10, 0))
    # -- season by season
    if p["seasons"]:
        sf = tk.Frame(nb, bg=PAL["bg"], padx=8, pady=8)
        nb.add(sf, text="  Season by season  ")
        tb = Table(sf, [("season", "Season", 90, "w"), ("team", "Team", 190, "w"), ("m", "M", 50, "e"), ("runs", "Runs", 70, "e"),
                        ("balls", "Balls", 70, "e"), ("w", "Wkts", 60, "e")], height=7)
        tb.pack(fill="both", expand=True)
        tb.load([(i, [s["season"], s["team"], s["matches"], s["runs"], s["balls"], s["wickets"]], None)
                 for i, s in enumerate(p["seasons"])])
    # -- best innings (only when built from match files)
    if p["best_innings"] or p["best_spells"]:
        bf = tk.Frame(nb, bg=PAL["bg"], padx=8, pady=8)
        nb.add(bf, text="  Best performances  ")
        bf.columnconfigure((0, 1), weight=1, uniform="f")
        t1 = Table(bf, [("s", "Score", 70, "e"), ("b", "Balls", 60, "e"), ("o", "Against", 170, "w"), ("d", "Date", 100, "w")], height=6)
        t1.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        t1.load([(i, [f"{x['runs']}{'' if x['is_out'] else '*'}", x["balls"], x["opponent"], x["match_date"]], None)
                 for i, x in enumerate(p["best_innings"])])
        t2 = Table(bf, [("f", "Figures", 80, "e"), ("o", "Overs", 60, "e"), ("v", "Against", 170, "w"), ("d", "Date", 100, "w")], height=6)
        t2.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        t2.load([(i, [f"{x['wickets']}/{x['runs']}", f"{x['balls'] // 6}.{x['balls'] % 6}", x["opponent"], x["match_date"]], None)
                 for i, x in enumerate(p["best_spells"])])
    if p["history"]:
        T(body, "Name history: " + "   |   ".join(f"{h['old_name']} -> {h['new_name']} ({h['changed_at'][:10]})" for h in p["history"]),
          "small", PAL["muted"]).pack(anchor="w", padx=18)
    ttk.Button(body, text="Close", command=d.destroy).pack(pady=10)


def show_tier_rules(ui):
    d = tk.Toplevel(ui)
    d.title("How players are rated and tiered")
    d.configure(bg=PAL["bg"])
    center_on(d, ui.winfo_toplevel(), scaled(1060), scaled(800))
    body = scroll_area(d)
    bonus = E.rule(ui.conn, "allrounder_bonus_pct")
    T(body, "Every player gets a BATTING index and a BOWLING index (0-100) from several criteria.", "h2").pack(anchor="w", padx=18, pady=(16, 2))
    T(body, f"Rating = the better index + {bonus}% of the other (rewards all-rounders).  The best-rated players form the top tiers. "
         "Established players with little PSL data can also reach a tier through their whole T20 career (internationals and "
         "every league) - he gets the better of the two.  New entries are always Emerging.",
      "body", PAL["muted"], wraplength=scaled(1000), justify="left").pack(anchor="w", padx=18, pady=(0, 10))
    tb = Table(body, [("t", "Tier", 90, "w"), ("r", "PSL rating ranks", 130, "w"), ("t20", "or T20 rating", 100, "e"),
                   ("n", "Players", 70, "e"), ("range", "PSL rating range", 130, "e"), ("base", "Base price", 90, "e"),
                   ("ret", "Retention", 90, "e")], height=4)
    tb.pack(fill="x", padx=16)
    rows = []
    for t in E.tier_definitions(ui.conn):
        ranks = f"{t['from_rank']} - {t['top_n']}" if t["top_n"] else "everyone else"
        rng = (f"{t['lowest_rating']:g} - {t['highest_rating']:g}" if t["lowest_rating"] is not None else "-")
        t20 = f"{t['min_t20_rating']:g}+" if t["min_t20_rating"] is not None else "-"
        rows.append((t["tier"], [t["tier"], ranks, t20, t["players"], rng, cr(t["base_price_lakh"]),
                                 cr(t["retention_price_lakh"])], t["tier"]))
    tb.load(rows)
    T(body, "CRITERIA", "small_b", PAL["muted"]).pack(anchor="w", padx=18, pady=(14, 4))
    ct = Table(body, [("s", "Scale", 70, "w"), ("c", "Criterion", 200, "w"), ("w", "Weight", 60, "e"), ("p", "PSL: 0 pts at", 100, "e"),
                   ("e", "full at", 70, "e"), ("m", "Counts after", 140, "w"), ("a", "Data", 70, "w"),
                   ("xp", "T20: 0 pts at", 100, "e"), ("xe", "full at", 70, "e")], height=13)
    ct.pack(fill="both", expand=True, padx=16)
    ct.load([(c["criterion"], [c["scale"].capitalize(), c["label"], f"{c['weight']:g}", f"{c['poor']:g}", f"{c['excellent']:g}",
                               balls_text(c["min_balls"], c["scale"]) if c["min_balls"] else "always",
                               "yes" if c["available"] else "needs match files", f"{c['ext_poor']:g}",
                               f"{c['ext_excellent']:g}"], None if c["available"] else "muted")
             for c in E.rating_criteria(ui.conn)])
    T(body, "A whole T20 career is much bigger than a PSL record, so it is scored against bigger marks (the two T20 columns). "
         "All of this lives in the tables rating_criteria and tier_rules. Change a number (in the setup phase) and a trigger "
         "re-rates every player instantly. See the 'How it works' tab.", "small", PAL["muted"],
      wraplength=scaled(1000), justify="left").pack(anchor="w", padx=18, pady=10)
    ttk.Button(body, text="Close", command=d.destroy).pack(pady=(0, 12))


# =====================================================================  player browser
BROWSER_COLS = [
    ("name", "Player", 220, "w"), ("tier", "Tier", 78, "w"), ("via", "Earned by", 88, "w"), ("rating", "Rating", 62, "e"),
    ("m", "M", 42, "e"),
    ("runs", "Runs", 60, "e"), ("sr", "SR", 56, "e"), ("avg", "Avg", 56, "e"), ("best", "Best", 56, "e"),
    ("f", "50s/100s", 72, "e"), ("six", "6s", 44, "e"),
    ("wk", "Wkts", 52, "e"), ("bavg", "Avg", 56, "e"), ("econ", "Econ", 56, "e"), ("bsr", "SR", 52, "e"),
    ("bbest", "Best", 60, "e"), ("w4", "4w", 40, "e"), ("w5", "5w", 40, "e"),
    ("team", "Last team", 150, "w"), ("base", "Base price", 86, "e")]
VIEWS = {"bat": ["name", "tier", "via", "rating", "m", "runs", "sr", "avg", "best", "f", "six", "team"],
         "bowl": ["name", "tier", "via", "rating", "m", "wk", "econ", "bavg", "bsr", "bbest", "w4", "w5", "team"]}
HEAD_SORT = {"name": "name", "tier": "tier", "rating": "rating", "runs": "runs", "sr": "sr", "avg": "avg", "best": "hs",
             "f": "fifty", "wk": "wickets", "bavg": "bavg", "econ": "econ", "bsr": "bsr", "bbest": "best_bowl",
             "w4": "hauls", "w5": "hauls"}


class PlayerBrowser(tk.Frame):
    """Filterable, sortable stats table for every player, with a Batting / Bowling view."""

    def __init__(self, master, ui, available_only=False, show_base=False, height=14):
        super().__init__(master, bg=PAL["bg"])
        self.ui, self.available_only, self.show_base = ui, available_only, show_base
        self.view = tk.StringVar(value="bat")
        self.sort = "rating"
        self.tier, self.role, self.name = tk.StringVar(value="All"), tk.StringVar(value="All"), tk.StringVar()
        self.active = tk.BooleanVar(value=False)

        bar = tk.Frame(self, bg=PAL["bg"])
        bar.pack(fill="x", pady=(0, 8))
        segmented(bar, self.view, [("Batting", "bat"), ("Bowling", "bowl")], self.switch_view).pack(side="left", padx=(0, 10))
        T(bar, "Tier", fg=PAL["muted"]).pack(side="left")
        c1 = ttk.Combobox(bar, textvariable=self.tier, width=8, state="readonly", values=["All", "Platinum", "Gold", "Silver", "Emerging"])
        c1.pack(side="left", padx=(4, 8))
        T(bar, "Role", fg=PAL["muted"]).pack(side="left")
        c2 = ttk.Combobox(bar, textvariable=self.role, width=11, state="readonly",
                          values=["All", "Batter", "Bowler", "All-rounder", "Wicketkeeper"])
        c2.pack(side="left", padx=(4, 8))
        for c in (c1, c2):
            c.bind("<<ComboboxSelected>>", lambda _e: self.refresh())
        T(bar, "Search", fg=PAL["muted"]).pack(side="left")
        e = ttk.Entry(bar, textvariable=self.name, width=13)
        e.pack(side="left", padx=(4, 8))
        e.bind("<KeyRelease>", lambda _e: self._debounce())
        ttk.Checkbutton(bar, text="Active 2025+", variable=self.active, command=self.refresh).pack(side="left")
        ttk.Button(bar, text="Reset", command=self.clear).pack(side="left", padx=6)
        self.count = T(self, "", "small", PAL["muted"])
        self.count.pack(side="bottom", anchor="e", pady=(4, 0))
        self._job = None

        self.table = Table(self, BROWSER_COLS + [], height=height, flex=True)
        self.table.pack(fill="both", expand=True)
        self.tree = self.table.tree
        for col, srt in HEAD_SORT.items():
            self.tree.heading(col, command=lambda s=srt: self.set_sort(s))
        self.tree.bind("<Double-1>", lambda _e: self.details())
        self.switch_view(refresh=False)
        self.refresh()

    # -- view / sort
    def switch_view(self, refresh=True):
        cols = list(VIEWS[self.view.get()])
        if self.show_base:
            cols.append("base")
        self.tree.configure(displaycolumns=cols)
        self.table.fit()
        if self.sort not in ("rating", "name", "tier"):
            self.sort = "runs" if self.view.get() == "bat" else "wickets"
        if refresh:
            self.refresh()

    def set_sort(self, s):
        self.sort = s
        self.refresh()

    def _debounce(self):
        if self._job:
            self.after_cancel(self._job)
        self._job = self.after(250, self.refresh)

    def clear(self):
        self.tier.set("All"); self.role.set("All"); self.name.set(""); self.active.set(False)
        self.refresh()

    def filters(self):
        return dict(tier=None if self.tier.get() == "All" else self.tier.get(),
                    role=None if self.role.get() == "All" else self.role.get(),
                    name=self.name.get().strip() or None, active_only=self.active.get(),
                    available_only=self.available_only, sort=self.sort)

    def refresh(self):
        data = E.search_players(self.ui.conn, **self.filters())
        items = []
        for r in data:
            bowled = r["balls_bowled"] > 0
            v = {"name": r["display_name"], "tier": r["tier"],
                 "via": "Intl T20 data" if r["tier_source"] == "International T20" else r["tier_basis"], "rating": f"{r['rating']:g}",
                 "m": r["matches"], "runs": r["runs"],
                 "sr": f"{r['strike_rate']:.1f}", "avg": na(r["batting_avg"]),
                 "best": r["best_bat"], "f": f"{r['fifties']}/{r['hundreds']}", "six": r["sixes"], "wk": r["wickets"],
                 "bavg": na(r["bowling_avg"]), "econ": na(r["economy"]), "bsr": na(r["bowling_sr"]), "bbest": r["best_bowl"],
                 "w4": na(r["four_wkt_hauls"], "n/a") if bowled else "-",
                 "w5": na(r["five_wkt_hauls"], "n/a") if bowled else "-",
                 "team": r["last_team"] or "new entry", "base": cr(r["base_price_lakh"])}
            items.append((r["player_id"], [v[k] for k in self.table.keys], r["tier"]))
        self.table.load(items)
        arrow = {k: self.table.heads[k] + (" ▼" if HEAD_SORT.get(k) == self.sort else "") for k in self.table.keys}
        self.table.set_headings(arrow)
        note = f"  (ranks players with {E.SORT_MINIMUM[self.sort][1]})" if self.sort in E.SORT_MINIMUM else ""
        self.count.config(text=f"{len(data)} players{note}")

    def selected_id(self):
        s = self.table.selected()
        return int(s) if s else None

    def details(self):
        pid = self.selected_id()
        if pid:
            show_player_dialog(self.ui, pid)

    def export(self):
        path = filedialog.asksaveasfilename(parent=self, defaultextension=".csv", initialfile="psl_players.csv",
                                            filetypes=[("CSV", "*.csv")])
        if path:
            self.ui.say(f"Exported {E.export_players_csv(self.ui.conn, path, **self.filters())} players to {path}")


# =====================================================================  tabs
class Tab(tk.Frame):
    live = False

    def __init__(self, nb, ui):
        self.outer = tk.Frame(nb, bg=PAL["bg"])           # this is what the notebook shows
        self.scroller = Scroller(self.outer, PAL["bg"])
        super().__init__(self.scroller.canvas, bg=PAL["bg"], padx=18, pady=14)
        self.scroller.attach(self)
        self.outer.tab = self
        self.ui = ui
        self._wrap_w = None
        self.outer.bind("<Configure>", self._rewrap, add="+")

    def _rewrap(self, _e=None):
        """Long note labels were given a fixed wrap width; shrink it when the window is narrower than that."""
        ow = self.outer.winfo_width()                   # the outer frame keeps its size when a scroll bar comes and goes
        if ow <= 1 or ow == self._wrap_w:
            return
        self._wrap_w = ow
        room = max(260, ow - 26 - 110)                  # scroll bar + page and card padding
        stack = [self]
        while stack:
            w = stack.pop()
            stack.extend(w.winfo_children())
            if isinstance(w, tk.Label) and not getattr(w, "_autowrap", False):
                orig = getattr(w, "_orig_wrap", None)
                if orig is None:
                    orig = w._orig_wrap = int(w.cget("wraplength") or 0)
                if orig:
                    w.configure(wraplength=min(orig, room))
        self.after(60, self.scroller._fit)               # the page may now need less width: re-measure once layout settled

    @property
    def conn(self):
        return self.ui.conn

    def refresh(self):
        pass


def key_stat(r):
    """One short 'headline' per player: what earned his tier."""
    return E.headline(r)


class PlayersTab(Tab):
    def __init__(self, nb, ui):
        super().__init__(nb, ui)
        bar = tk.Frame(self, bg=PAL["bg"])
        bar.pack(fill="x", pady=(0, 8))
        self.browser = PlayerBrowser(self, ui, height=16)
        ttk.Button(bar, text="Player card", style="Accent.TButton", command=self.browser.details).pack(side="left")
        ttk.Button(bar, text="How tiers work", command=lambda: show_tier_rules(ui)).pack(side="left", padx=8)
        ttk.Button(bar, text="Export CSV...", command=self.browser.export).pack(side="left")
        T(bar, "Double-click a player for his full card. Click a column heading to sort.", "small", PAL["muted"]).pack(side="right")
        self.browser.pack(fill="both", expand=True)

    def refresh(self):
        self.browser.refresh()


class TeamsTab(Tab):
    live = True

    def __init__(self, nb, ui):
        super().__init__(nb, ui)
        T(self, "All franchises", "h2").pack(anchor="w", pady=(0, 8))
        self.table = Table(self, [("name", "Team", 300, "w"), ("squad", "Squad", 64, "e"), ("plat", "Platinum", 76, "e"),
                                  ("ret", "Retained", 76, "e"), ("budget", "Budget left", 100, "e"), ("max", "Max next bid", 110, "e"),
                                  ("avg", "Avg rating", 90, "e"), ("xi", "Best XI", 76, "e")], height=10, flex=True)
        self.table.pack(fill="both", expand=True)
        T(self, "Max next bid = budget minus the reserve needed to still fill the minimum squad.  Avg rating = average rating of "
                "the squad's fit players (the better of PSL and international T20 rating); Best XI = the 11 highest rated.",
          "small", PAL["muted"], wraplength=scaled(1100), justify="left").pack(anchor="w", pady=8)

    def refresh(self):
        rt = {r["team_id"]: r for r in S.team_ratings(self.conn)}
        self.table.load([(t["team_id"], [t["display_name"], t["squad_size"], f"{t['platinum_count']}/{E.rule(self.conn, 'max_platinum')}",
                                         t["retained_count"], cr(t["budget_remaining_lakh"]), cr(E.spendable(self.conn, t["team_id"])),
                                         na(rt[t["team_id"]]["avg_rating"]), na(rt[t["team_id"]]["best_xi_rating"])], None)
                         for t in E.all_teams(self.conn)])


class SquadTab(Tab):
    live = True

    def __init__(self, nb, ui):
        super().__init__(nb, ui)
        top = tk.Frame(self, bg=PAL["bg"])
        top.pack(fill="x")
        self.team = tk.StringVar()
        self.combo = ttk.Combobox(top, textvariable=self.team, state="readonly", width=34)
        self.combo.pack(side="left")
        self.combo.bind("<<ComboboxSelected>>", lambda _e: self.refresh())
        ttk.Button(top, text="Export all squads...", command=self.export).pack(side="right")
        self.name_lbl = T(self, "", "h1")
        self.name_lbl.pack(anchor="w", pady=(10, 6))
        strip = Card(self, pad=12)
        strip.pack(fill="x", pady=(0, 10))
        self.tiles = {}
        for i, cap in enumerate(("Budget left", "Squad size", "Platinum", "Retained", "Draft phase")):
            self.tiles[cap] = Tile(strip.body, cap, accent=(i == 0))
            self.tiles[cap].grid(row=0, column=i, padx=(0, 34), sticky="w")
        self.table = Table(self, [("player", "Player", 230, "w"), ("tier", "Tier", 80, "w"), ("role", "Role", 100, "w"),
                                  ("key", "Why this tier", 190, "w"), ("how", "How", 90, "w"), ("rd", "Round", 56, "e"), ("price", "Price", 96, "e")], height=18, flex=True)
        self.table.pack(fill="both", expand=True)
        self._ids = {}
        self._load_combo()

    def _load_combo(self):
        self._ids = {f"{t['team_id']}  -  {t['name']}": t["team_id"] for t in E.all_teams(self.conn)}
        self.combo.config(values=list(self._ids))
        want = self.ui.acct["team_id"] or 1
        if not self.team.get():
            for k, v in self._ids.items():
                if v == want:
                    self.team.set(k)

    def current_id(self):
        return self._ids.get(self.team.get())

    def refresh(self):
        sel = self.current_id()
        self._load_combo()
        for k, v in self._ids.items():
            if v == sel:
                self.team.set(k)
        tid = self.current_id()
        if not tid:
            return
        t = E.team_summary(self.conn, tid)
        self.name_lbl.config(text=t["display_name"])
        st = E.draft_state(self.conn)["status"]
        vals = {"Budget left": cr(t["budget_remaining_lakh"]),
                "Squad size": f"{t['squad_size']} / {E.rule(self.conn, 'squad_max')}",
                "Platinum": f"{t['platinum_count']} / {E.rule(self.conn, 'max_platinum')}",
                "Retained": f"{t['retained_count']} / {E.rule(self.conn, 'max_retentions')}", "Draft phase": st.capitalize()}
        for k, v in vals.items():
            self.tiles[k].set(v)
        rows = E.squad(self.conn, tid)
        cards = {r["player_id"]: r for r in E.search_players(self.conn)} if rows else {}
        self.table.load([(i, [r["player"], r["tier"], r["role"] or "-", key_stat(cards[r["player_id"]]),
                              "INJURED" if r["status"] == "injured" else r["acquired_via"],
                              r["round_no"] or "-", cr(r["price_lakh"]) if r["price_lakh"] else "free"],
                          "muted" if r["status"] == "injured" else r["tier"]) for i, r in enumerate(rows)])

    def export(self):
        path = filedialog.asksaveasfilename(parent=self, defaultextension=".csv", initialfile="psl_squads.csv", filetypes=[("CSV", "*.csv")])
        if path:
            self.ui.say(f"Exported {E.export_squads_csv(self.conn, path)} rows to {path}")


class RetentionTab(Tab):
    live = True

    def __init__(self, nb, ui):
        super().__init__(nb, ui)
        T(self, "Retention", "h1").pack(anchor="w")
        T(self, "Keep up to 3 players who played for you in 2025/26. Each costs its tier's retention price, taken from your purse.",
          "body", PAL["muted"]).pack(anchor="w", pady=(0, 8))
        strip = Card(self, pad=12)
        strip.pack(fill="x", pady=(0, 10))
        self.tiles = {}
        for i, cap in enumerate(("Phase", "Retained", "Platinum in squad", "Budget left")):
            self.tiles[cap] = Tile(strip.body, cap, accent=(i == 3))
            self.tiles[cap].grid(row=0, column=i, padx=(0, 34), sticky="w")
        bar = tk.Frame(self, bg=PAL["bg"])
        bar.pack(fill="x", pady=(0, 8))
        ttk.Button(bar, text="Retain selected", style="Accent.TButton", command=self.retain).pack(side="left")
        ttk.Button(bar, text="Undo retention", command=self.undo).pack(side="left", padx=8)
        ttk.Button(bar, text="Player card", command=self.details).pack(side="left")
        T(bar, "Select a player in the list below, then press Retain.", "small", PAL["muted"]).pack(side="right")
        self.table = Table(self, [("player", "Player", 250, "w"), ("tier", "Tier", 80, "w"), ("key", "Why this tier", 190, "w"),
                                  ("cost", "Retention cost", 116, "e"), ("status", "Status", 100, "w")], height=14, flex=True)
        self.table.pack(fill="both", expand=True)

    def sel(self):
        s = self.table.selected()
        return int(s) if s else None

    def refresh(self):
        tid = self.ui.acct["team_id"]
        t = E.team_summary(self.conn, tid)
        st = E.draft_state(self.conn)
        self.tiles["Phase"].set(st["status"].capitalize())
        self.tiles["Retained"].set(f"{t['retained_count']} / {E.rule(self.conn, 'max_retentions')}")
        self.tiles["Platinum in squad"].set(f"{t['platinum_count']} / {E.rule(self.conn, 'max_platinum')}")
        self.tiles["Budget left"].set(cr(t["budget_remaining_lakh"]))
        mine = {r["player_id"] for r in E.squad(self.conn, tid)}
        items = []
        for c in E.retention_candidates(self.conn, tid):
            status = "RETAINED" if c["player_id"] in mine else ("taken" if c["taken"] else "")
            items.append((c["player_id"], [c["display_name"], c["tier"], key_stat(c), cr(c["retention_price_lakh"]), status], c["tier"]))
        self.table.load(items)

    def retain(self):
        pid = self.sel()
        if pid:
            ok, p = self.ui.do(E.retain_player, self.ui.acct["team_id"], pid)
            if ok:
                self.ui.say(f"Retained {p['name']} for {cr(p['retention_price_lakh'])}")
            self.ui.refresh_all()

    def undo(self):
        pid = self.sel()
        if pid:
            ok, _ = self.ui.do(E.unretain_player, self.ui.acct["team_id"], pid)
            if ok:
                self.ui.say("Retention undone - purse refunded")
            self.ui.refresh_all()

    def details(self):
        pid = self.sel()
        if pid:
            show_player_dialog(self.ui, pid)


class NominateDialog(tk.Toplevel):
    def __init__(self, ui, on_done):
        super().__init__(ui)
        self.ui, self.on_done = ui, on_done
        self.title("Nominate a player")
        self.configure(bg=PAL["bg"], padx=16, pady=14)
        center_on(self, ui.winfo_toplevel(), scaled(1180), scaled(760))
        T(self, "Pick a player to put on the block", "h2").pack(anchor="w")
        T(self, "You open the bidding at his base price or higher. Other teams can then raise.", "body", PAL["muted"]).pack(anchor="w", pady=(0, 8))
        self.browser = PlayerBrowser(self, ui, available_only=True, show_base=True, height=13)
        self.browser.pack(fill="both", expand=True)
        row = tk.Frame(self, bg=PAL["bg"])
        row.pack(side="bottom", fill="x", pady=(12, 0), before=self.browser)   # buttons never get squeezed out
        T(row, "Opening price (crore)").pack(side="left")
        self.price = tk.StringVar()
        ttk.Entry(row, textvariable=self.price, width=8).pack(side="left", padx=8)
        self.hint = T(row, "select a player", "body", PAL["muted"])
        self.hint.pack(side="left", padx=6)
        ttk.Button(row, text="Cancel", command=self.destroy).pack(side="right")
        ttk.Button(row, text="Nominate", style="Accent.TButton", command=self.go).pack(side="right", padx=8)
        ttk.Button(row, text="Player card", command=self.browser.details).pack(side="right")
        self.browser.tree.bind("<<TreeviewSelect>>", lambda _e: self.picked())
        self.wait_visibility()
        self.grab_set()

    def picked(self):
        pid = self.browser.selected_id()
        if pid:
            p = E.get_player(self.ui.conn, pid)
            self.price.set(f"{p['base_price_lakh'] / 100:g}")
            self.hint.config(text=f"{p['tier']} base price {cr(p['base_price_lakh'])}")

    def go(self):
        pid = self.browser.selected_id()
        if not pid:
            messagebox.showinfo("Nominate", "Select a player first.", parent=self)
            return
        txt = self.price.get().strip()
        ok, _ = self.ui.do(lambda conn: E.nominate(conn, self.ui.acct["team_id"], pid, E.to_lakh(txt) if txt else None))
        if ok:
            self.ui.say(f"{E.get_player(self.ui.conn, pid)['name']} is on the block")
            self.destroy()
            self.on_done()


class AuctionTab(Tab):
    live = True

    def __init__(self, nb, ui):
        super().__init__(nb, ui)
        self.columnconfigure(0, weight=3, uniform="c")
        self.columnconfigure(1, weight=7, uniform="c")
        self.columnconfigure(2, weight=3, uniform="c")
        self.rowconfigure(1, weight=1)

        # ---- banner
        ban = tk.Frame(self, bg=PAL["bg"])
        ban.grid(row=0, column=0, columnspan=3, sticky="ew", pady=(0, 10))
        self.round_lbl = T(ban, "", "h1")
        self.round_lbl.pack(side="left")
        self.phase = tk.Label(ban, font=FONTS["small_b"], bg=PAL["accent_soft"], fg=PAL["accent_dark"], padx=10, pady=3)
        self.phase.pack(side="left", padx=12)
        ttk.Button(ban, text="Bot teams...", command=ui.choose_bots).pack(side="right")
        self.b_bots = ttk.Button(ban, text="Run bots", command=self.run_bots)
        self.b_bots.pack(side="right", padx=8)
        self.turn = T(ban, "", "bold", PAL["accent_dark"])
        self.turn.pack(side="right", padx=16)

        # ---- left: round progress
        left = Card(self, "This round")
        left.grid(row=1, column=0, sticky="nsew", padx=(0, 8))
        self.round_tbl = Table(left.body, [("team", "Team", 150, "w"), ("state", "Status", 100, "w")], height=9, flex=True)
        self.round_tbl.pack(fill="both", expand=True)

        # ---- centre: the lot
        mid = Card(self, pad=18)
        mid.grid(row=1, column=1, sticky="nsew", padx=8)
        self.lot = tk.Frame(mid.body, bg=PAL["card"])
        top = tk.Frame(self.lot, bg=PAL["card"])
        top.pack(fill="x")
        self.lot_name = T(top, "-", "huge", bg=PAL["card"])
        self.lot_name.pack(side="left")
        self.lot_badge = badge(top, "Gold")
        self.lot_badge.pack(side="left", padx=14)
        self.lot_sub = T(self.lot, "", "body", PAL["muted"], PAL["card"], anchor="w", justify="left")
        self.lot_sub.pack(fill="x", pady=(2, 10))
        stats = tk.Frame(self.lot, bg=PAL["card"])
        stats.pack(fill="x")
        self.st = {}
        for i, cap in enumerate(("Rating", "Runs", "Strike rate", "Best score", "Wickets", "Economy", "Best figures")):
            self.st[cap] = Tile(stats, cap, font="bold")
            self.st[cap].grid(row=0, column=i, padx=(0, 22), sticky="w")
        tk.Frame(self.lot, bg=PAL["line"], height=1).pack(fill="x", pady=14)
        T(self.lot, "CURRENT BID", "small_b", PAL["muted"], PAL["card"], anchor="w").pack(fill="x")
        self.lot_bid = T(self.lot, "", "huge", PAL["good"], PAL["card"], anchor="w")
        self.lot_bid.pack(fill="x")
        self.lot_by = T(self.lot, "", "body", PAL["ink"], PAL["card"], anchor="w", justify="left")
        self.lot_by.pack(fill="x")
        self.lot_hist = T(self.lot, "", "small", PAL["muted"], PAL["card"], anchor="w", justify="left")
        self.lot_hist.pack(fill="x", pady=(4, 4))
        self.lot_wait = T(self.lot, "", "bold", PAL["hammer_dark"], PAL["card"], anchor="w", justify="left")
        self.lot_wait.pack(fill="x", pady=(0, 10))
        ctl = tk.Frame(self.lot, bg=PAL["card"])
        ctl.pack(fill="x")
        self.bid = tk.StringVar()
        self.e_bid = ttk.Entry(ctl, textvariable=self.bid, width=8, font=FONTS["h2"])
        self.e_bid.pack(side="left")
        T(ctl, "Cr", "body", PAL["muted"], PAL["card"]).pack(side="left", padx=(4, 10))
        self.b_bid = ttk.Button(ctl, text="Place bid", style="Accent.TButton", command=self.place_bid)
        self.b_bid.pack(side="left")
        self.b_min = ttk.Button(ctl, text="Bid minimum", command=lambda: self.place_bid(minimum=True))
        self.b_min.pack(side="left", padx=8)
        self.b_pass = ttk.Button(ctl, text="Pass", command=self.pass_lot)
        self.b_pass.pack(side="left")
        self.b_close = ttk.Button(ctl, text="Close lot - SOLD", style="Hammer.TButton", command=self.close)
        self.b_close.pack(side="right")
        autowrap(self.lot, self.lot_sub, self.lot_by, self.lot_hist, self.lot_wait)

        self.idle = tk.Frame(mid.body, bg=PAL["card"])
        self.idle_msg = T(self.idle, "", "h2", PAL["ink"], PAL["card"], justify="left", anchor="w")
        self.idle_msg.pack(fill="x", pady=(20, 4))
        self.idle_sub = T(self.idle, "", "body", PAL["muted"], PAL["card"], justify="left", anchor="w")
        self.idle_sub.pack(fill="x")
        self.b_nom = ttk.Button(self.idle, text="Nominate a player...", style="Accent.TButton", command=self.nominate)
        self.b_nom.pack(anchor="w", pady=18)
        autowrap(self.idle, self.idle_msg, self.idle_sub)

        self.me = tk.Frame(mid.body, bg=PAL["card"])
        tk.Frame(self.me, bg=PAL["line"], height=1).pack(fill="x", pady=(0, 10))
        meb = tk.Frame(self.me, bg=PAL["card"])
        meb.pack(fill="x")
        self.me_t = {}
        for i, cap in enumerate(("Your budget", "You can bid up to", "Squad", "Platinum")):
            self.me_t[cap] = Tile(meb, cap, font="bold")
            self.me_t[cap].grid(row=0, column=i, padx=(0, 30), sticky="w")
        self.me.pack(side="bottom", fill="x")

        # ---- right: sales
        right = Card(self, "Recent sales")
        right.grid(row=1, column=2, sticky="nsew", padx=(8, 0))
        self.sales = Table(right.body, [("player", "Player", 130, "w"), ("team", "Sold to", 120, "w"), ("price", "Price", 72, "e")], height=9, flex=True)
        self.sales.pack(fill="both", expand=True)

        # ---- activity
        act = Card(self, "Activity", pad=10)
        act.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(10, 0))
        self.logbox = tk.Text(act.body, height=3, state="disabled", font=FONTS["small"], bg=PAL["field"], fg=PAL["ink"], relief="flat", wrap="word")
        self.logbox.pack(fill="x")
        self._last_bid = None

    def _above_me(self):
        """pack(before=...) only works while the 'your budget' strip is on screen (the commissioner has none)."""
        return {"before": self.me} if self.me.winfo_manager() else {}

    def log(self, text):
        self.logbox.config(state="normal")
        self.logbox.insert("end", text + "\n")
        self.logbox.see("end")
        self.logbox.config(state="disabled")

    def refresh(self):
        c = self.conn
        st = E.draft_state(c)
        lot = E.current_lot(c)
        nom = E.next_nominator(c) if st["status"] == "auction" else None
        me = self.ui.acct["team_id"]
        admin = self.ui.acct["role"] == "admin"
        names = {t["team_id"]: t["name"] for t in E.all_teams(c)}
        self.round_lbl.config(text=f"{st['season_label']}  -  Round {st['current_round']}" if st["status"] == "auction" else st["season_label"])
        self.phase.config(text=f" {st['status'].upper()} ")
        if st["status"] == "auction":
            if lot:
                self.turn.config(text=f"On the block: {lot['player']}")
            elif nom == me and not admin:
                self.turn.config(text="YOUR TURN to nominate")
            else:
                self.turn.config(text=f"Next to nominate: {names.get(nom, '-')}")
        else:
            self.turn.config(text="")
        icon = {"picked": "picked", "waiting": "waiting", "finished": "squad complete"}
        if st["status"] == "auction":
            rows = []
            for r in E.round_status(c):
                tag = "good" if r["state"] == "picked" else ("muted" if r["state"] == "finished" else None)
                txt = f"{icon[r['state']]}" + (f"  {cr(r['price_lakh'])}" if r["price_lakh"] else "")
                rows.append((r["team_id"], [r["name"] + ("  (you)" if r["team_id"] == me else ""), txt], tag))
            self.round_tbl.load(rows)
        else:
            self.round_tbl.load([])
        self.sales.load([(i, [s["player"], s["team"], cr(s["price_lakh"])], s["tier"]) for i, s in enumerate(E.lot_history(c, 30))])

        if lot:
            self.idle.pack_forget()
            self.lot.pack(fill="both", expand=True, **self._above_me())
            p = E.get_player(c, lot["player_id"])
            self.lot_name.config(text=p["name"])
            set_badge(self.lot_badge, p["tier"])
            self.lot_sub.config(text=f"{p['role'] or '-'}  |  last team {p['last_team'] or 'new entry'}  |  {p['matches']} matches  |  "
                                     f"tier earned by {p['tier_basis'].lower()}  |  nominated by {lot['nominator']}  |  base {cr(lot['base_price_lakh'])}")
            for cap, val in (("Rating", f"{p['rating']:g}"), ("Runs", p["runs"]), ("Strike rate", f"{p['strike_rate']:.1f}"),
                             ("Best score", p["best_bat"]), ("Wickets", p["wickets"]),
                             ("Economy", p["economy"] if p["economy"] is not None else "-"), ("Best figures", p["best_bowl"])):
                self.st[cap].set(str(val))
            self.lot_bid.config(text=cr(lot["current_bid_lakh"]))
            self.lot_by.config(text=f"held by {lot['bidder']}")
            self.lot_hist.config(text="Recent bids:  " + "   <   ".join(f"{b['team']} {cr(b['amount_lakh'])}" for b in E.bid_log(c, limit=4)))
            bots = set(Session.BOTS)
            bot_lot = lot["nominated_by"] in bots
            if bot_lot:
                waiting = E.humans_to_act(c, bots)
                if not admin and E.has_passed(c, me, lot):
                    msg = f"You passed at {cr(lot['current_bid_lakh'])}."
                elif not admin and me in waiting:
                    msg = "Your call: raise the bid or Pass."
                else:
                    msg = ""
                others = [names[t] for t in waiting if t != me]
                if others:
                    msg += ("  " if msg else "") + "Waiting for: " + ", ".join(others) + "."
                elif not waiting:
                    msg += ("  " if msg else "") + "Nobody else can bid - it will be sold."
                self.lot_wait.config(text="Bot lot.  " + msg)
            else:
                self.lot_wait.config(text=f"{lot['nominator']} nominated this player and closes the lot."
                                     if lot["nominated_by"] != me else "Your lot: close it when the bidding stops.")
            if self._last_bid != lot["current_bid_lakh"]:
                self.bid.set(f"{E.min_next_bid(c) / 100:g}")
                self._last_bid = lot["current_bid_lakh"]
        else:
            self._last_bid = None
            self.lot.pack_forget()
            self.idle.pack(fill="both", expand=True, **self._above_me())
            if st["status"] == "auction":
                self.idle_msg.config(text="YOUR TURN - pick a player to put on the block" if (nom == me and not admin)
                                     else f"Waiting for {names.get(nom, '-')} to nominate")
                self.idle_sub.config(text="Every team gets exactly one player per round." if not Session.BOTS
                                     else "Bot teams nominate automatically when it is their turn (press Run bots).")
            else:
                msg = {"setup": "The auction has not started yet.", "retention": "Retention window is open.",
                       "completed": "The draft is complete - see the Squads / Teams tabs."}[st["status"]]
                self.idle_msg.config(text=msg)
                self.idle_sub.config(text={"setup": "The commissioner opens retention, then starts the auction.",
                                           "retention": "The commissioner starts the auction when everybody is ready.",
                                           "completed": "All squads are full."}[st["status"]])
        if admin:
            self.me.pack_forget()
        else:
            t = E.team_summary(c, me)
            self.me.pack(side="bottom", fill="x")
            for cap, val in (("Your budget", cr(t["budget_remaining_lakh"])), ("You can bid up to", cr(t["spendable_lakh"])),
                             ("Squad", f"{t['squad_size']} / {E.rule(c, 'squad_max')}"),
                             ("Platinum", f"{t['platinum_count']} / {E.rule(c, 'max_platinum')}")):
                self.me_t[cap].set(val)
        auction = st["status"] == "auction"
        can_nom = (not admin) and auction and not lot and nom == me
        can_bid = (not admin) and bool(lot) and lot["current_bidder"] != me
        can_pass = can_bid and not E.has_passed(c, me, lot)
        can_close = E.can_close_lot(c, self.ui.acct, Session.BOTS)
        for w, ok in ((self.b_nom, can_nom), (self.b_bid, can_bid), (self.b_min, can_bid), (self.e_bid, can_bid),
                      (self.b_pass, can_pass), (self.b_close, can_close), (self.b_bots, auction)):
            w.config(state="normal" if ok else "disabled")
        if not can_nom:
            self.b_nom.pack_forget()
        else:
            self.b_nom.pack(anchor="w", pady=18)

    # -- actions
    def nominate(self):
        NominateDialog(self.ui, on_done=self.after_action)

    def place_bid(self, minimum=False):
        txt = self.bid.get().strip()
        ok, _ = self.ui.do(lambda conn: E.place_bid(conn, self.ui.acct["team_id"],
                                                    E.min_next_bid(conn) if minimum or not txt else E.to_lakh(txt)))
        if ok:
            self.ui.say(f"You lead with {cr(E.current_lot(self.conn)['current_bid_lakh'])}")
            self.after_action()

    def pass_lot(self):
        ok, lot = self.ui.do(E.pass_lot, self.ui.acct["team_id"])
        if ok:
            self.ui.say(f"You passed on {lot['player']} at {cr(lot['current_bid_lakh'])}")
            self.log(f"You passed on {lot['player']} at {cr(lot['current_bid_lakh'])}")
            self.after_action()

    def close(self):
        ok, res = self.ui.do(E.close_lot)
        if ok:
            self.log(f"SOLD: {res['player']} -> {res['team']} for {cr(res['price_lakh'])}")
            if res["new_round"]:
                self.log(f"--- Round {res['new_round']} begins ---")
            self.ui.say(f"Sold {res['player']} to {res['team']} for {cr(res['price_lakh'])}")
            if res["draft_completed"]:
                self.log("*** ALL SQUADS COMPLETE - the draft is finished ***")
                messagebox.showinfo("Draft complete", "All squads are complete. The draft is finished!", parent=self)
            self.after_action()

    def run_bots(self, quiet=False):
        if not Session.BOTS:
            if not quiet:
                self.ui.choose_bots()
            return
        self.ui.busy(True)
        try:
            events = E.autoplay(self.conn, set(Session.BOTS), pause_for_humans=Session.PAUSE)
        except RuleError as e:
            events = [f"bot error: {e}"]
        finally:
            self.ui.busy(False)
        for ev in events[-15:]:
            self.log("[bots] " + ev)
        self.ui.refresh_all()

    def after_action(self):
        self.run_bots(quiet=True)
        self.ui.refresh_all()


class RegisterTab(Tab):
    def __init__(self, nb, ui):
        super().__init__(nb, ui)
        card = Card(self, pad=22)
        card.pack(anchor="nw")
        b = card.body
        T(b, "Register a new player", "h1", bg=PAL["card"]).grid(row=0, column=0, columnspan=2, sticky="w")
        T(b, "He is stored in the database and enters the auction pool as EMERGING.", "body", PAL["muted"], PAL["card"]).grid(
            row=1, column=0, columnspan=2, sticky="w", pady=(0, 14))
        self.v = {k: tk.StringVar() for k in ("name", "role", "year", "bat", "bowl", "city")}
        self.v["role"].set("Batter")
        rows = [("Full name *", "name", None), ("Role *", "role", ["Batter", "Bowler", "All-rounder", "Wicketkeeper"]),
                ("Birth year *  (1975-2011)", "year", None), ("Batting style", "bat", ["", "Right-hand", "Left-hand"]),
                ("Bowling style  (e.g. Right-arm fast)", "bowl", None), ("City", "city", None)]
        for i, (lab, key, opts) in enumerate(rows, start=2):
            T(b, lab, "body", PAL["ink"], PAL["card"]).grid(row=i, column=0, sticky="w", pady=6, padx=(0, 20))
            w = (ttk.Combobox(b, textvariable=self.v[key], values=opts, state="readonly", width=26) if opts
                 else ttk.Entry(b, textvariable=self.v[key], width=29))
            w.grid(row=i, column=1, sticky="w")
        ttk.Button(b, text="Register player", style="Accent.TButton", command=self.register).grid(row=9, column=1, sticky="w", pady=(16, 0))
        self.left = T(self, "", "body", PAL["muted"])
        self.left.pack(anchor="w", pady=10)
        T(self, "Teams can register before the auction starts (limit per team is a rule); the commissioner at any time.",
          "small", PAL["muted"]).pack(anchor="w")

    def refresh(self):
        if self.ui.acct["role"] == "team":
            self.left.config(text=f"Entries left for your team: {E.new_entries_left(self.conn, self.ui.acct['team_id'])}")

    def register(self):
        v = {k: x.get().strip() for k, x in self.v.items()}
        if not v["name"] or not v["year"].isdigit():
            messagebox.showwarning("Missing details", "Name and a numeric birth year are required.", parent=self)
            return
        ok, pid = self.ui.do(E.register_new_player, self.ui.acct, v["name"], v["role"], int(v["year"]),
                             v["bat"] or None, v["bowl"] or None, v["city"] or None)
        if ok:
            p = E.get_player(self.conn, pid)
            messagebox.showinfo("Registered", f"{p['name']} (id {pid}) is saved in the database as {p['tier']}.\n"
                                              f"Base price {cr(p['base_price_lakh'])}.", parent=self)
            for k in ("name", "year", "bowl", "city"):
                self.v[k].set("")
            self.ui.refresh_all()


class AddPlayerTab(Tab):
    """Commissioner only: add a player (debutant or established) and type in a whole T20 career."""
    KINDS = [("Debutant - no stats, always Emerging", "debutant"),
             ("Established - add his T20 career below", "established")]

    def __init__(self, nb, ui):
        super().__init__(nb, ui)
        T(self, "Add player / T20 stats", "h1").pack(anchor="w")
        T(self, "Many proven players have little PSL data, so their PSL record alone leaves them in Emerging. Give them their "
                "whole T20 career (internationals + every league, e.g. the 'T20s' row on ESPNcricinfo) and they can reach "
                "Platinum, Gold or Silver on it. A player gets the better of the two routes.",
          "body", PAL["muted"], wraplength=scaled(1250), justify="left").pack(anchor="w", pady=(0, 10))
        cols = tk.Frame(self, bg=PAL["bg"])
        cols.pack(fill="both", expand=True)
        cols.columnconfigure(0, weight=2)
        cols.columnconfigure(1, weight=3)
        cols.rowconfigure(1, weight=1)

        # ---- 1. add a player
        add = Card(cols, "1.  Add a player who is not in the database", pad=14)
        add.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        b = add.body
        self.kind = tk.StringVar(value="established")
        for i, (text, val) in enumerate(self.KINDS):
            ttk.Radiobutton(b, text=text, value=val, variable=self.kind).grid(row=i, column=0, columnspan=2, sticky="w")
        self.v = {k: tk.StringVar() for k in ("name", "role", "year", "bat", "bowl", "city")}
        self.v["role"].set("Batter")
        fields = [("Full name *", "name", None), ("Role *", "role", ["Batter", "Bowler", "All-rounder", "Wicketkeeper"]),
                  ("Birth year", "year", None), ("Batting style", "bat", ["", "Right-hand", "Left-hand"]),
                  ("Bowling style", "bowl", None), ("City / country", "city", None)]
        for i, (lab, key, opts) in enumerate(fields, start=2):
            T(b, lab, "body", PAL["ink"], PAL["card"]).grid(row=i, column=0, sticky="w", pady=3, padx=(0, 12))
            w = (ttk.Combobox(b, textvariable=self.v[key], values=opts, state="readonly", width=18) if opts
                 else ttk.Entry(b, textvariable=self.v[key], width=20))
            w.grid(row=i, column=1, sticky="w")
        ttk.Button(b, text="Add player", style="Accent.TButton", command=self.add_player).grid(
            row=9, column=1, sticky="w", pady=(10, 0))
        T(b, "A debutant needs a birth year (1975-2011). An established player can only be added during setup.",
          "small", PAL["muted"], PAL["card"], wraplength=scaled(360), justify="left").grid(
            row=10, column=0, columnspan=2, sticky="w", pady=(8, 0))

        # ---- players with a T20 career on file
        onfile = Card(cols, "Players with a T20 career on file", pad=12)
        onfile.grid(row=1, column=0, sticky="nsew", padx=(0, 8), pady=(10, 0))
        self.onfile = Table(onfile.body, [("n", "Player", 170, "w"), ("t", "Tier", 72, "w"), ("psl", "PSL alone", 76, "w"),
                                          ("r", "T20 rtg", 60, "e"), ("src", "Source", 100, "w")], height=8, flex=True)
        self.onfile.pack(fill="both", expand=True)
        self.onfile.tree.bind("<<TreeviewSelect>>", lambda _e: self.pick(self.onfile.selected()))
        self.onfile_note = T(onfile.body, "", "small", PAL["muted"], PAL["card"])
        self.onfile_note.pack(anchor="w", pady=(6, 0))

        # ---- 2. T20 career editor
        ed = Card(cols, "2.  T20 career stats  (pick any player who is not a debutant)", pad=14)
        ed.grid(row=0, column=1, rowspan=2, sticky="nsew", padx=(8, 0))
        e = ed.body
        top = tk.Frame(e, bg=PAL["card"])
        top.pack(fill="x")
        T(top, "Find player", "body", PAL["muted"], PAL["card"]).pack(side="left")
        self.find = tk.StringVar()
        ent = ttk.Entry(top, textvariable=self.find, width=24)
        ent.pack(side="left", padx=8)
        ent.bind("<KeyRelease>", lambda _e: self.search())
        self.hits = Table(e, [("n", "Player", 200, "w"), ("role", "Role", 90, "w"), ("t", "Tier", 76, "w"),
                              ("m", "PSL M", 56, "e"), ("t20", "Intl T20 data", 100, "w")], height=5, flex=True)
        self.hits.pack(fill="both", expand=True, pady=(6, 8))
        self.hits.tree.bind("<<TreeviewSelect>>", lambda _e: self.pick(self.hits.selected()))
        self.who = T(e, "No player selected", "h2", bg=PAL["card"])
        self.who.pack(anchor="w")
        self.who_sub = T(e, "", "small", PAL["muted"], PAL["card"])
        self.who_sub.pack(anchor="w", pady=(0, 6))
        btns = tk.Frame(e, bg=PAL["card"])
        btns.pack(fill="x", pady=(0, 8))
        ttk.Button(btns, text="Save T20 stats", style="Accent.TButton", command=self.save).pack(side="left")
        ttk.Button(btns, text="Remove", command=self.remove).pack(side="left", padx=6)
        ttk.Button(btns, text="Clear", command=self.clear_form).pack(side="left")
        ttk.Button(btns, text="Details", command=lambda: self.pid and show_player_dialog(self.ui, self.pid)).pack(side="left", padx=6)

        grid = tk.Frame(e, bg=PAL["card"])
        grid.pack(fill="x")
        self.s = {k: tk.StringVar() for k, _, _ in E.T20_FIELDS if k != "high_score_not_out"}   # typed as 120*
        groups = [("Batting", ["matches", "innings", "not_outs", "runs", "balls_faced"]),
                  (" ", ["high_score", "fifties", "hundreds", "fours", "sixes"]),
                  ("Bowling", ["wickets", "balls_bowled", "runs_conceded", "best_bowl_wickets", "best_bowl_runs",
                               "four_wkt_hauls", "five_wkt_hauls"])]
        labels = {k: lab for k, lab, _ in E.T20_FIELDS}
        labels["matches"] = "Matches *"
        labels["high_score"] = "Highest score"
        labels["innings"] = "Innings"
        labels["best_bowl_wickets"] = "Best: wickets"
        labels["best_bowl_runs"] = "Best: runs"
        labels["four_wkt_hauls"] = "4-wkt hauls"
        labels["five_wkt_hauls"] = "5-wkt hauls"
        for gcol, (title, keys) in enumerate(groups):
            T(grid, title.upper(), "small_b", PAL["muted"], PAL["card"]).grid(row=0, column=gcol * 2, sticky="w",
                                                                              padx=(0 if gcol == 0 else 18, 0))
            for i, k in enumerate(keys, start=1):
                T(grid, labels[k], "body", PAL["ink"], PAL["card"]).grid(
                    row=i, column=gcol * 2, sticky="w", pady=2, padx=(0 if gcol == 0 else 18, 8))
                ttk.Entry(grid, textvariable=self.s[k], width=7).grid(row=i, column=gcol * 2 + 1, sticky="w")
        T(e, "Highest score: type 120* if he was not out.", "small", PAL["muted"], PAL["card"]).pack(anchor="w", pady=(6, 0))
        src = tk.Frame(e, bg=PAL["card"])
        src.pack(fill="x", pady=(8, 0))
        self.src, self.url, self.asof = tk.StringVar(value="Entered by admin"), tk.StringVar(), tk.StringVar()
        for i, (lab, var, w, r_, c_) in enumerate((("Source", self.src, 18, 0, 0), ("As of (date)", self.asof, 11, 0, 2),
                                                   ("Link", self.url, 38, 1, 0))):
            T(src, lab, "body", PAL["ink"], PAL["card"]).grid(row=r_, column=c_, sticky="w", padx=(0 if c_ == 0 else 14, 6), pady=2)
            ttk.Entry(src, textvariable=var, width=w).grid(row=r_, column=c_ + 1, columnspan=3 if r_ else 1, sticky="w", pady=2)
        self.result = T(e, "", "bold", PAL["accent_dark"], PAL["card"], wraplength=scaled(500), justify="left")
        self.result.pack(anchor="w", pady=(10, 0))
        T(e, "Blank bowling hauls / best figures are left out of his index (not counted as zero). Impossible numbers "
             "(more 50s than innings, best score above total runs ...) are refused by the form and by CHECK "
             "constraints in the database. Stats lock when retention opens.",
          "small", PAL["muted"], PAL["card"], wraplength=scaled(500), justify="left").pack(anchor="w", pady=(8, 0))
        self.pid = None

    # ---------------------------------------------------------------- data
    def refresh(self):
        on = E.t20_players(self.conn)
        self.onfile.load([(r["player_id"], [r["name"], r["tier"], r["psl_tier"], f"{r['t20_rating']:g}", r["t20_source"]],
                           r["tier"] if r["tier_source"] == "International T20" else None) for r in on])
        lifted = sum(r["tier_source"] == "International T20" for r in on)
        self.onfile_note.config(text=f"{len(on)} players on file  -  {lifted} classified on international T20 data (tinted)")
        self.search()
        if self.pid:
            self.show_result()

    def search(self):
        q = self.find.get().strip()
        res = E.search_players(self.conn, name=q, sort="name", limit=40) if q else []
        self.hits.load([(r["player_id"], [r["display_name"], r["role"] or "-", r["tier"], r["matches"],
                                          "on file" if r["has_t20"] else ("debutant" if r["is_new_entry"] else "-")],
                         "muted" if r["is_new_entry"] else None) for r in res])

    def pick(self, iid):
        if not iid:
            return
        self.pid = int(iid)
        t = E.get_t20_stats(self.conn, self.pid)
        for k, var in self.s.items():
            v = t.get(k) if t else None
            if k == "high_score" and t and t["high_score_not_out"]:
                v = f"{v}*"
            var.set("" if v is None or (not t) else str(v))
        self.src.set(t["source"] if t else "Entered by admin")
        self.url.set((t and t["source_url"]) or "")
        self.asof.set((t and t["as_of"]) or "")
        self.show_result()

    def show_result(self):
        p = E.get_player(self.conn, self.pid)
        self.who.config(text=p["display_name"])
        self.who_sub.config(text=f"{p['role'] or '-'}   |   {p['matches']} PSL matches   |   "
                                 + ("NEW ENTRY - debutants cannot have career stats" if p["is_new_entry"]
                                    else f"PSL record alone: {p['psl_tier']}"))
        if p["has_t20"]:
            self.result.config(text=f"T20 career rating {p['t20_rating']:g} (bat {p['t20_bat_index']:g}, bowl "
                                    f"{p['t20_bowl_index']:g})  ->  {p['t20_tier'] or 'no tier'}.   Tier now: {p['tier']} "
                                    f"({'based on international T20 data' if p['tier_source'] == 'International T20' else 'from his PSL record'}), "
                                    f"base price {cr(p['base_price_lakh'])}.")
        else:
            self.result.config(text=f"No T20 career on file.   Tier now: {p['tier']}.")

    # ---------------------------------------------------------------- actions
    def add_player(self):
        v = {k: x.get().strip() for k, x in self.v.items()}
        year = int(v["year"]) if v["year"].isdigit() else None
        if v["year"] and year is None:
            messagebox.showwarning("Birth year", "Birth year must be a number, e.g. 1994.", parent=self)
            return
        ok, pid = self.ui.do(E.add_player, self.ui.acct, v["name"], self.kind.get(), v["role"], year,
                             v["bat"] or None, v["bowl"] or None, v["city"] or None)
        if ok:
            for k in ("name", "year", "bowl", "city"):
                self.v[k].set("")
            self.ui.say(f"Added {E.get_player(self.conn, pid)['name']}")
            self.ui.refresh_all()
            self.find.set(E.get_player(self.conn, pid)["name"])
            self.search()
            self.pick(str(pid))

    def save(self):
        if not self.pid:
            messagebox.showinfo("T20 stats", "Find and select a player first.", parent=self)
            return
        raw = {k: var.get() for k, var in self.s.items()}
        ok, _ = self.ui.do(E.set_t20_stats, self.ui.acct, self.pid, raw, self.src.get().strip() or "Entered by admin",
                           self.url.get().strip() or None, self.asof.get().strip() or None)
        if ok:
            self.ui.refresh_all()
            self.ui.say(self.result.cget("text"))

    def remove(self):
        if not self.pid or not E.get_t20_stats(self.conn, self.pid):
            return
        if messagebox.askyesno("Remove T20 stats", "Remove this player's T20 career? He falls back to his PSL tier.", parent=self):
            if self.ui.do(E.delete_t20_stats, self.ui.acct, self.pid)[0]:
                self.clear_form(keep_player=True)
                self.ui.refresh_all()

    def clear_form(self, keep_player=False):
        for var in self.s.values():
            var.set("")
        self.src.set("Entered by admin"); self.url.set(""); self.asof.set("")
        if not keep_player:
            self.pid = None
            self.who.config(text="No player selected"); self.who_sub.config(text=""); self.result.config(text="")


# =====================================================================  the season (after the draft)
def draw_trophy(cv, cx, top, h, team=None, label="PSL 2027 CHAMPIONS"):
    """A small gold cup on a tk.Canvas, h pixels tall from `top`, centred on cx."""
    g, gd, gl = PAL["gold"], PAL["gold_dark"], PAL["gold_light"]
    u = h / 100.0
    # handles
    cv.create_oval(cx - 34 * u, top + 8 * u, cx - 10 * u, top + 38 * u, outline=gd, width=max(2, int(5 * u)))
    cv.create_oval(cx + 10 * u, top + 8 * u, cx + 34 * u, top + 38 * u, outline=gd, width=max(2, int(5 * u)))
    # cup
    cv.create_polygon(cx - 26 * u, top + 4 * u, cx + 26 * u, top + 4 * u, cx + 20 * u, top + 38 * u,
                      cx + 6 * u, top + 52 * u, cx - 6 * u, top + 52 * u, cx - 20 * u, top + 38 * u,
                      fill=g, outline=gd, width=2)
    cv.create_rectangle(cx - 26 * u, top + 2 * u, cx + 26 * u, top + 8 * u, fill=gl, outline=gd)
    cv.create_polygon(cx - 15 * u, top + 12 * u, cx - 9 * u, top + 12 * u, cx - 11 * u, top + 36 * u,
                      cx - 15 * u, top + 30 * u, fill=gl, outline="")          # shine
    # star
    pts = []
    for i in range(10):
        r = (9 if i % 2 == 0 else 4) * u
        a = math.pi / 2 + i * math.pi / 5
        pts += [cx + r * math.cos(a), top + 24 * u - r * math.sin(a)]
    cv.create_polygon(*pts, fill=gl, outline=gd)
    # stem and base
    cv.create_rectangle(cx - 4 * u, top + 52 * u, cx + 4 * u, top + 66 * u, fill=g, outline=gd)
    cv.create_rectangle(cx - 16 * u, top + 66 * u, cx + 16 * u, top + 74 * u, fill=g, outline=gd)
    cv.create_rectangle(cx - 24 * u, top + 74 * u, cx + 24 * u, top + 90 * u, fill=gd, outline=gd)
    cv.create_text(cx, top + 82 * u, text="PSL", fill=gl, font=FONTS["small_b"])
    if team:
        cv.create_text(cx, top + 100 * u, text=label, fill=PAL["muted"], font=FONTS["small_b"])
        cv.create_text(cx, top + 116 * u, text=team, fill=PAL["ink"], font=FONTS["h2"])


def show_trophy(ui, team):
    d = tk.Toplevel(ui)
    d.title("Champions!")
    d.configure(bg=PAL["bg"])
    center_on(d, ui.winfo_toplevel(), scaled(520), scaled(470))
    cv = tk.Canvas(d, bg=PAL["bg"], highlightthickness=0, width=scaled(500), height=scaled(380))
    cv.pack(fill="both", expand=True, pady=(10, 0))
    draw_trophy(cv, scaled(250), scaled(20), scaled(270), team)
    ttk.Button(d, text="Close", style="Accent.TButton", command=d.destroy).pack(pady=12)
    return d


def show_scorecard(ui, match_id):
    sc = S.scorecard(ui.conn, match_id)
    f = sc["fixture"]
    d = tk.Toplevel(ui)
    d.title(f"Match {f['match_no']} - {f['home']} v {f['away']}")
    d.configure(bg=PAL["bg"])
    center_on(d, ui.winfo_toplevel(), scaled(980), scaled(860))
    body = scroll_area(d)
    head = tk.Frame(body, bg=PAL["bg"], padx=16, pady=12)
    head.pack(fill="x")
    T(head, f"Match {f['match_no']}{'  -  FINAL' if f['stage'] == 'final' else ''}:  {f['home']} v {f['away']}", "h1").pack(anchor="w")
    T(head, f"{f['match_date']}, {S.SLOT_TIME[f['slot']]}   |   {f['venue']}", "body", PAL["muted"]).pack(anchor="w")
    if f["status"] != "played":
        T(head, "Not played yet.", "h2").pack(anchor="w", pady=10)
    else:
        toss = f["home"] if f["toss_winner_id"] == f["home_id"] else f["away"]
        chose = "bat" if f["bat_first_id"] == f["toss_winner_id"] else "bowl"
        T(head, f["result_text"], "h2", PAL["accent_dark"]).pack(anchor="w", pady=(8, 0))
        T(head, f"Toss: {toss}, chose to {chose}   |   Player of the match: {f['potm']}", "body", PAL["muted"]).pack(anchor="w")
        for inn in sc["innings"]:
            card = Card(body, f"{inn['team']}   {inn['score']}", pad=12)
            card.pack(fill="x", padx=16, pady=(8, 0))
            bt = Table(card.body, [("n", "Batter", 200, "w"), ("how", "", 260, "w"), ("r", "R", 50, "e"), ("b", "B", 50, "e"),
                                   ("4", "4s", 44, "e"), ("6", "6s", 44, "e"), ("sr", "SR", 64, "e")], height=11)
            bt.pack(fill="x")
            items, dnb = [], []
            for b in inn["batting"]:
                if not b["batted"]:
                    dnb.append(b["name"]); continue
                sr = f"{b['runs'] * 100 / b['balls']:.1f}" if b["balls"] else "-"
                items.append((b["player_id"], [b["name"], b["how_out"] or "not out", b["runs"], b["balls"], b["fours"],
                                               b["sixes"], sr], "good" if b["runs"] >= 50 else None))
            bt.load(items)
            if dnb:
                T(card.body, "Did not bat: " + ", ".join(dnb), "small", PAL["muted"], PAL["card"],
                  wraplength=scaled(880), justify="left").pack(anchor="w", pady=(4, 6))
            wt = Table(card.body, [("n", "Bowler", 200, "w"), ("o", "Overs", 64, "e"), ("r", "Runs", 60, "e"),
                                   ("w", "Wkts", 56, "e"), ("e", "Econ", 64, "e")], height=6)
            wt.pack(fill="x", pady=(6, 0))
            wt.load([(w["player_id"], [w["name"], f"{w['balls'] // 6}.{w['balls'] % 6}", w["runs"], w["wickets"],
                                       f"{w['economy']:.2f}"], "good" if w["wickets"] >= 3 else None)
                     for w in inn["bowling"]])
    ttk.Button(body, text="Close", command=d.destroy).pack(pady=14)
    return d


class XIDialog(tk.Toplevel):
    """Pick and order the playing XI of one team for one match."""

    def __init__(self, ui, match_id, team_id, on_done=None):
        super().__init__(ui)
        self.ui, self.conn, self.match_id, self.team_id, self.on_done = ui, ui.conn, match_id, team_id, on_done
        f = S.fixture(self.conn, match_id)
        team = f["home"] if team_id == f["home_id"] else f["away"]
        self.title(f"Playing XI - {team}")
        self.configure(bg=PAL["bg"])
        center_on(self, ui.winfo_toplevel(), scaled(1180), scaled(760))
        bottom = tk.Frame(self, bg=PAL["bg"], padx=16, pady=10)
        bottom.pack(side="bottom", fill="x")             # pinned: Confirm / Cancel are always on screen
        body = scroll_area(self)
        wrap = tk.Frame(body, bg=PAL["bg"], padx=16, pady=12)
        wrap.pack(fill="both", expand=True)
        T(wrap, f"{team}: playing XI for match {f['match_no']} v "
                f"{f['away'] if team_id == f['home_id'] else f['home']}", "h2").pack(anchor="w")
        T(wrap, "Pick exactly 11 fit players and put them in batting order. Injured players are not listed. "
                "Bat = batting skill, Bowl = bowling skill, Exp = T20 matches played (PSL + all T20 cricket).",
          "small", PAL["muted"], wraplength=scaled(1100), justify="left").pack(anchor="w", pady=(0, 8))
        cols = tk.Frame(wrap, bg=PAL["bg"])
        cols.pack(fill="both", expand=True)
        cols.columnconfigure(0, weight=3); cols.columnconfigure(2, weight=2)
        cols.rowconfigure(0, weight=1)                  # the two lists use all the height the window has
        self.squad = {p["player_id"]: p for p in S.fit_squad(self.conn, team_id)}
        self.left = Table(cols, [("n", "Squad", 200, "w"), ("role", "Role", 100, "w"), ("tier", "Tier", 76, "w"),
                                 ("r", "Rating", 60, "e"), ("bat", "Bat", 50, "e"), ("bowl", "Bowl", 50, "e"),
                                 ("x", "Exp", 50, "e")], height=16, flex=True)
        self.left.grid(row=0, column=0, sticky="nsew")
        mid = tk.Frame(cols, bg=PAL["bg"], padx=10)
        mid.grid(row=0, column=1, sticky="n", pady=40)
        for text, cmd in (("Add  >", self.add), ("<  Remove", self.remove), ("Move up", lambda: self.move(-1)),
                          ("Move down", lambda: self.move(1)), ("Auto-pick", self.auto)):
            ttk.Button(mid, text=text, command=cmd, width=11).pack(pady=3)
        self.right = Table(cols, [("o", "#", 34, "e"), ("n", "Playing XI (batting order)", 210, "w"),
                                  ("role", "Role", 100, "w")], height=16, flex=True)
        self.right.grid(row=0, column=2, sticky="nsew")
        self.left.tree.bind("<Double-1>", lambda _e: self.add())
        self.right.tree.bind("<Double-1>", lambda _e: self.remove())
        self.count = T(bottom, "", "bold")
        self.count.pack(side="left")
        ttk.Button(bottom, text="Cancel", command=self.destroy).pack(side="right")
        ttk.Button(bottom, text="Confirm XI", style="Accent.TButton", command=self.confirm).pack(side="right", padx=8)
        self.xi = [p["player_id"] for p in S.get_xi(self.conn, match_id, team_id)]
        self.redraw()

    def redraw(self):
        self.left.load([(pid, [p["name"], p["role"] or "-", p["tier"], f"{p['strength']:g}", f"{p['bat_skill']:g}",
                               f"{p['bowl_skill']:g}", p["experience"]], p["tier"] if p["tier"] != "Emerging" else None)
                        for pid, p in self.squad.items() if pid not in self.xi])
        self.right.load([(pid, [n, self.squad[pid]["name"], self.squad[pid]["role"] or "-"], None)
                         for n, pid in enumerate(self.xi, start=1)])
        n = len(self.xi)
        bowl = sum(1 for pid in self.xi if self.squad[pid]["bowl_skill"] >= 30)
        keep = any(self.squad[pid]["role"] == "Wicketkeeper" for pid in self.xi)
        self.count.config(text=f"{n} / 11 picked   |   {bowl} bowling options   |   "
                               f"{'wicketkeeper picked' if keep else 'no wicketkeeper yet'}",
                          fg=PAL["good"] if n == 11 else PAL["ink"])

    def add(self):
        sel = self.left.selected()
        if sel and len(self.xi) < 11:
            self.xi.append(int(sel)); self.redraw()

    def remove(self):
        sel = self.right.selected()
        if sel:
            self.xi.remove(int(sel)); self.redraw()

    def move(self, d):
        sel = self.right.selected()
        if not sel:
            return
        i = self.xi.index(int(sel))
        j = max(0, min(len(self.xi) - 1, i + d))
        self.xi[i], self.xi[j] = self.xi[j], self.xi[i]
        self.redraw()
        self.right.tree.selection_set(sel)

    def auto(self):
        ok, ids = self.ui.do(S.auto_xi, self.team_id)
        if ok:
            self.xi = ids; self.redraw()

    def confirm(self):
        ok, _ = self.ui.do(S.confirm_xi, self.ui.acct, self.match_id, self.team_id, self.xi)
        if ok:
            self.ui.say("Playing XI confirmed")
            if self.on_done:
                self.on_done()
            self.destroy()


class InjuryDialog(tk.Toplevel):
    """Report an injured player (he is out for the season)."""

    def __init__(self, ui, on_done=None):
        super().__init__(ui)
        self.ui, self.on_done = ui, on_done
        self.title("Report an injury")
        self.configure(bg=PAL["bg"])
        center_on(self, ui.winfo_toplevel(), scaled(620), scaled(380))
        b = tk.Frame(scroll_area(self), bg=PAL["bg"], padx=18, pady=14)
        b.pack(fill="both", expand=True)
        T(b, "Report an injury", "h2").grid(row=0, column=0, columnspan=2, sticky="w")
        T(b, "The player is out for the rest of the season. His team then signs a replacement from the same tier.",
          "small", PAL["muted"], wraplength=scaled(560), justify="left").grid(row=1, column=0, columnspan=2, sticky="w", pady=(0, 10))
        self.teams = {t["name"]: t["team_id"] for t in E.all_teams(ui.conn)
                      if ui.acct["role"] == "admin" or t["team_id"] == ui.acct["team_id"]}
        self.team, self.player, self.note = tk.StringVar(value=next(iter(self.teams))), tk.StringVar(), tk.StringVar()
        T(b, "Team").grid(row=2, column=0, sticky="w", pady=4)
        tc = ttk.Combobox(b, textvariable=self.team, values=list(self.teams), state="readonly", width=30)
        tc.grid(row=2, column=1, sticky="w")
        tc.bind("<<ComboboxSelected>>", lambda _e: self.load_players())
        T(b, "Player").grid(row=3, column=0, sticky="w", pady=4)
        self.pc = ttk.Combobox(b, textvariable=self.player, state="readonly", width=30)
        self.pc.grid(row=3, column=1, sticky="w")
        T(b, "Injury").grid(row=4, column=0, sticky="w", pady=4, padx=(0, 12))
        ttk.Entry(b, textvariable=self.note, width=32).grid(row=4, column=1, sticky="w")
        row = tk.Frame(b, bg=PAL["bg"])
        row.grid(row=5, column=1, sticky="w", pady=(14, 0))
        ttk.Button(row, text="Report injury", style="Hammer.TButton", command=self.save).pack(side="left")
        ttk.Button(row, text="Cancel", command=self.destroy).pack(side="left", padx=8)
        self.load_players()

    def load_players(self):
        sq = S.fit_squad(self.ui.conn, self.teams[self.team.get()])
        self.pmap = {f"{p['name']}  ({p['tier']})": p["player_id"] for p in sq}
        self.pc.configure(values=list(self.pmap))
        self.player.set(next(iter(self.pmap), ""))

    def save(self):
        if not self.player.get():
            return
        ok, _ = self.ui.do(S.report_injury, self.ui.acct, self.teams[self.team.get()], self.pmap[self.player.get()],
                           self.note.get().strip() or "injury")
        if ok:
            if self.on_done:
                self.on_done()
            self.destroy()


class ReplacementDialog(tk.Toplevel):
    """Sign a replacement for an injured player: only unsigned players of the SAME tier are offered."""

    def __init__(self, ui, injury, on_done=None):
        super().__init__(ui)
        self.ui, self.inj, self.on_done = ui, injury, on_done
        self.title(f"Replacement for {injury['name']}")
        self.configure(bg=PAL["bg"])
        center_on(self, ui.winfo_toplevel(), scaled(900), scaled(640))
        row = tk.Frame(self, bg=PAL["bg"], padx=16, pady=10)
        row.pack(side="bottom", fill="x")                # pinned: Sign / Cancel are always on screen
        b = tk.Frame(scroll_area(self), bg=PAL["bg"], padx=16, pady=12)
        b.pack(fill="both", expand=True)
        T(b, f"{injury['team']}: replacement for {injury['name']} ({injury['tier']})", "h2").pack(anchor="w")
        T(b, f"Injury: {injury['note']}.  Only {injury['tier']} players who are not in any squad can replace him "
             "(the database refuses anyone else). He joins for free: the injured player's contract covers him.",
          "small", PAL["muted"], wraplength=scaled(840), justify="left").pack(anchor="w", pady=(0, 8))
        self.table = Table(b, [("n", "Player", 230, "w"), ("role", "Role", 100, "w"), ("tier", "Tier", 80, "w"),
                               ("r", "Rating", 64, "e"), ("bat", "Bat", 56, "e"), ("bowl", "Bowl", 56, "e"),
                               ("x", "Exp", 56, "e")], height=14, flex=True)
        self.table.pack(fill="both", expand=True)
        opts = S.replacement_options(ui.conn, injury["injury_id"])
        self.table.load([(p["player_id"], [p["name"], p["role"] or "-", p["tier"], f"{p['strength']:g}",
                                           f"{p['bat_skill']:g}", f"{p['bowl_skill']:g}", p["experience"]], None) for p in opts])
        if not opts:
            T(b, f"No unsigned {injury['tier']} players are left.", "bold", PAL["bad"]).pack(anchor="w", pady=6)
        ttk.Button(row, text="Cancel", command=self.destroy).pack(side="right")
        ttk.Button(row, text="Sign replacement", style="Accent.TButton", command=self.sign).pack(side="right", padx=8)
        ttk.Button(row, text="Player card", command=lambda: self.table.selected() and
                   show_player_dialog(self.ui, int(self.table.selected()))).pack(side="left")

    def sign(self):
        sel = self.table.selected()
        if not sel:
            messagebox.showinfo("Replacement", "Select a player first.", parent=self)
            return
        ok, _ = self.ui.do(S.sign_replacement, self.ui.acct, self.inj["injury_id"], int(sel))
        if ok:
            self.ui.say(f"Signed replacement for {self.inj['name']}")
            if self.on_done:
                self.on_done()
            self.destroy()


class SeasonTab(Tab):
    """Team ratings, schedule, XIs, simulated matches, injuries, points table and the trophy."""
    live = True

    def __init__(self, nb, ui):
        super().__init__(nb, ui)
        self.admin = ui.acct["role"] == "admin"
        top = tk.Frame(self, bg=PAL["bg"])
        top.pack(fill="x")
        left = tk.Frame(top, bg=PAL["bg"])
        left.pack(side="left", fill="x", expand=True)
        T(left, "PSL 2027 season", "h1").pack(anchor="w")
        self.state_lbl = T(left, "", "body", PAL["muted"], wraplength=scaled(900), justify="left")
        self.state_lbl.pack(anchor="w")
        self.trophy = tk.Canvas(top, bg=PAL["bg"], highlightthickness=0, width=scaled(260), height=scaled(170))
        if self.admin:
            ctl = Card(self, pad=10)
            ctl.pack(fill="x", pady=(10, 0))
            r = tk.Frame(ctl.body, bg=PAL["card"])
            r.pack(fill="x")
            r2 = tk.Frame(ctl.body, bg=PAL["card"])
            r2.pack(fill="x", pady=(8, 0))
            self.start = tk.StringVar(value="2027-02-14")
            self.per_day = tk.StringVar(value="2")
            self.legs = tk.StringVar(value="1")
            T(r, "First match day", bg=PAL["card"]).pack(side="left")
            ttk.Entry(r, textvariable=self.start, width=12).pack(side="left", padx=(6, 16))
            T(r, "Matches per day (max 2)", bg=PAL["card"]).pack(side="left")
            ttk.Combobox(r, textvariable=self.per_day, values=["1", "2"], state="readonly", width=3).pack(side="left", padx=(6, 16))
            T(r, "Each pair meets", bg=PAL["card"]).pack(side="left")
            ttk.Combobox(r, textvariable=self.legs, values=["1", "2"], state="readonly", width=3).pack(side="left", padx=(6, 4))
            T(r, "time(s)", bg=PAL["card"]).pack(side="left", padx=(0, 16))
            self.b_make = ttk.Button(r2, text="Create schedule", style="Accent.TButton", command=self.make_schedule)
            self.b_make.pack(side="left")
            ttk.Button(r2, text="Reset season", command=self.reset).pack(side="left", padx=8)
        self.inner = ttk.Notebook(self)
        self.inner.pack(fill="both", expand=True, pady=(10, 0))

        # -- matches
        m = tk.Frame(self.inner, bg=PAL["bg"], padx=8, pady=8)
        self.inner.add(m, text="  Matches  ")
        act = Card(m, pad=10)
        act.pack(fill="x", pady=(0, 8))
        self.sel_lbl = T(act.body, "Select a match", "bold", bg=PAL["card"], wraplength=scaled(1200), justify="left")
        self.sel_lbl.pack(anchor="w")
        btns = tk.Frame(act.body, bg=PAL["card"])
        btns.pack(fill="x", pady=(8, 0))
        self.b_home = ttk.Button(btns, text="Home XI...", command=lambda: self.pick_xi("home"))
        self.b_home.pack(side="left")
        self.b_away = ttk.Button(btns, text="Away XI...", command=lambda: self.pick_xi("away"))
        self.b_away.pack(side="left", padx=6)
        self.b_card = ttk.Button(btns, text="Scorecard", command=self.scorecard)
        self.b_card.pack(side="left", padx=6)
        if self.admin:
            self.b_sim = ttk.Button(btns, text="Simulate match", style="Hammer.TButton", command=self.simulate)
            self.b_sim.pack(side="right")
            self.b_all = ttk.Button(btns, text="Play all remaining (bots)", command=self.play_all)
            self.b_all.pack(side="right", padx=8)
        self.b_stats = ttk.Button(btns, text="Save player stats...", command=self.save_stats)
        self.b_stats.pack(side="right", padx=8)
        T(m, "Both teams confirm their XI before a match; bot teams pick theirs and sign injury replacements automatically.",
          "small", PAL["muted"], wraplength=scaled(1200), justify="left").pack(side="bottom", anchor="w", pady=(6, 0))
        self.fx = Table(m, [("no", "#", 40, "e"), ("date", "Date", 100, "w"), ("time", "Time", 70, "w"),
                            ("match", "Match", 300, "w"), ("venue", "Venue", 230, "w"), ("xi", "XIs", 70, "w"),
                            ("res", "Result", 340, "w")], height=12, flex=True)
        self.fx.pack(fill="both", expand=True)
        self.fx.tree.bind("<<TreeviewSelect>>", lambda _e: self.show_selected())
        self.fx.tree.bind("<Double-1>", lambda _e: self.scorecard())

        # -- points table & leaders
        p = tk.Frame(self.inner, bg=PAL["bg"], padx=8, pady=8)
        self.inner.add(p, text="  Points table  ")
        self.pts = Table(p, [("pos", "Pos", 44, "e"), ("team", "Team", 260, "w"), ("p", "P", 44, "e"), ("w", "W", 44, "e"),
                             ("l", "L", 44, "e"), ("pts", "Pts", 54, "e"), ("nrr", "NRR", 80, "e")], height=8, flex=True)
        self.pts.pack(fill="both", expand=True)
        T(p, "Top two after the league stage play the final. 2 points a win; net run rate breaks ties.",
          "small", PAL["muted"]).pack(anchor="w", pady=(4, 10))
        lead = tk.Frame(p, bg=PAL["bg"])
        lead.pack(fill="both", expand=True)
        lead.columnconfigure((0, 1), weight=1, uniform="l")
        self.bat_lead = Table(lead, [("n", "Most runs", 190, "w"), ("t", "Team", 50, "w"), ("r", "Runs", 56, "e"),
                                     ("sr", "SR", 60, "e"), ("hs", "Best", 50, "e")], height=10, flex=True)
        self.bat_lead.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        self.bowl_lead = Table(lead, [("n", "Most wickets", 190, "w"), ("t", "Team", 50, "w"), ("w", "Wkts", 56, "e"),
                                      ("e", "Econ", 60, "e"), ("b", "Best", 56, "e")], height=10, flex=True)
        self.bowl_lead.grid(row=0, column=1, sticky="nsew", padx=(6, 0))

        # -- team ratings
        r = tk.Frame(self.inner, bg=PAL["bg"], padx=8, pady=8)
        self.inner.add(r, text="  Team ratings  ")
        self.rt = Table(r, [("pos", "#", 34, "e"), ("team", "Team", 240, "w"), ("avg", "Avg rating", 90, "e"),
                            ("xi", "Best XI", 80, "e"), ("bat", "Batting", 74, "e"), ("bowl", "Bowling", 74, "e"),
                            ("exp", "Avg exp", 74, "e"), ("sq", "Squad", 60, "e"), ("inj", "Injured", 66, "e")], height=9, flex=True)
        self.rt.pack(fill="both", expand=True)
        T(r, "Average over each squad's fit players. A player's rating is the better of his PSL rating and his international "
             "T20 rating. Best XI = average of the 11 highest rated. Exp = T20 matches played (PSL + all T20 cricket). "
             "The simulator uses batting and bowling skill plus experience, so these numbers decide who is favourite.",
          "small", PAL["muted"], wraplength=scaled(1100), justify="left").pack(anchor="w", pady=8)

        # -- injuries
        j = tk.Frame(self.inner, bg=PAL["bg"], padx=8, pady=8)
        self.inner.add(j, text="  Injuries  ")
        jb = tk.Frame(j, bg=PAL["bg"])
        jb.pack(fill="x", pady=(0, 8))
        ttk.Button(jb, text="Report injury...", command=lambda: InjuryDialog(self.ui, self.ui.refresh_all)).pack(side="left")
        ttk.Button(jb, text="Sign replacement...", style="Accent.TButton", command=self.replace).pack(side="left", padx=8)
        T(jb, "Select an injured player in the list, then sign his replacement.", "small", PAL["muted"]).pack(side="right")
        self.inj = Table(j, [("team", "Team", 200, "w"), ("n", "Injured player", 200, "w"), ("tier", "Tier", 80, "w"),
                             ("note", "Injury", 260, "w"), ("rep", "Replacement", 200, "w")], height=10, flex=True)
        self.inj.pack(fill="both", expand=True)
        T(j, "Injured players are out for the season. The replacement must be from the same tier (category) the injured "
             "player was in - a trigger in the database refuses anybody else.", "small", PAL["muted"],
          wraplength=scaled(1100), justify="left").pack(anchor="w", pady=8)
        self._shown_trophy = None

    # ---------------------------------------------------------------- data
    def refresh(self):
        st = S.state(self.conn)
        if not st["draft_done"]:
            msg = "The season starts once the draft is complete and the squads are final."
        elif st["status"] == "not_started":
            msg = "Squads are final. " + ("Create the schedule below." if self.admin else "Waiting for the commissioner to create the schedule.")
        elif st["status"] == "league":
            msg = f"League stage: {st['played']} of {st['fixtures']} matches played. Max {st['max_per_day']} matches a day."
        elif st["status"] == "final":
            msg = "League stage over - the FINAL is next."
        else:
            msg = f"Season over. {st['champion']} are the PSL 2027 champions!"
        self.state_lbl.config(text=msg)
        if self.admin:
            self.b_make.config(state="normal" if st["draft_done"] and st["status"] == "not_started" else "disabled")
        self.trophy.delete("all")
        if st["champion"]:
            self.trophy.pack(side="right")
            draw_trophy(self.trophy, scaled(130), scaled(4), scaled(115), st["champion"])
        else:
            self.trophy.pack_forget()
        mine = self.ui.acct.get("team_id")
        items = []
        for f in S.fixtures(self.conn):
            res = (f["result_text"] if f["status"] == "played" else "")
            if f["status"] == "played":
                hs = S.score_text(f["home_runs"], f["home_wkts"], f["home_balls"])
                as_ = S.score_text(f["away_runs"], f["away_wkts"], f["away_balls"])
                res = f"{res}   ({f['home_code']} {hs}, {f['away_code']} {as_})"
            xi = "played" if f["status"] == "played" else f"{'ok' if f['home_xi'] == 11 else '-'} / {'ok' if f['away_xi'] == 11 else '-'}"
            tag = "muted" if f["status"] == "played" else ("Gold" if f["stage"] == "final" else
                                                           ("Silver" if mine in (f["home_id"], f["away_id"]) else None))
            items.append((f["match_id"], [f["match_no"], f["match_date"], S.SLOT_TIME[f["slot"]],
                                          ("FINAL: " if f["stage"] == "final" else "") + f"{f['home']} v {f['away']}",
                                          f["venue"], xi, res], tag))
        self.fx.load(items)
        if not self.fx.selected():
            nm = S.next_match(self.conn)
            if nm and self.fx.tree.exists(str(nm["match_id"])):
                self.fx.tree.selection_set(str(nm["match_id"]))
                self.fx.tree.see(str(nm["match_id"]))
        self.show_selected()
        self.pts.load([(t["team_id"], [i, t["name"], t["played"], t["won"], t["lost"], t["points"], f"{t['nrr']:+.3f}"],
                        "good" if i <= 2 and t["played"] else None)
                       for i, t in enumerate(S.points_table(self.conn), start=1)])
        bat, bowl = S.leaders(self.conn)
        self.bat_lead.load([(b["player_id"], [b["name"], b["short_code"], b["runs"], na(b["strike_rate"]), b["best"]], None) for b in bat])
        self.bowl_lead.load([(w["player_id"], [w["name"], w["short_code"], w["wickets"], na(w["economy"]), w["best"]], None) for w in bowl])
        self.rt.load([(t["team_id"], [i, t["name"], na(t["avg_rating"]), na(t["best_xi_rating"]), na(t["avg_batting"]),
                                      na(t["avg_bowling"]), na(t["avg_experience"]), t["squad_size"], t["injured"] or 0],
                       "good" if t["team_id"] == mine else None)
                      for i, t in enumerate(S.team_ratings(self.conn), start=1)])
        self.inj.load([(i["injury_id"], [i["team"], i["name"], i["tier"], i["note"], i["replacement"] or "NEEDED"],
                        None if i["replacement"] else "Gold") for i in S.all_injuries(self.conn)])
        if st["champion"] and self._shown_trophy is None:
            self._shown_trophy = st["champion"]          # only pop up once per window

    def current(self):
        sel = self.fx.selected()
        return S.fixture(self.conn, int(sel)) if sel else None

    def show_selected(self):
        f = self.current()
        mine = self.ui.acct.get("team_id")
        if not f:
            self.sel_lbl.config(text="No match selected" if S.fixtures(self.conn) else "No schedule yet")
            for b in (self.b_home, self.b_away, self.b_card):
                b.config(state="disabled")
            if self.admin:
                self.b_sim.config(state="disabled"); self.b_all.config(state="disabled")
            return
        played = f["status"] == "played"
        if played:
            text = f"Match {f['match_no']}: {f['result_text']}  -  player of the match {f['potm']}"
        else:
            text = (f"Match {f['match_no']}{' (FINAL)' if f['stage'] == 'final' else ''}: {f['home']} v {f['away']}, "
                    f"{f['match_date']} {S.SLOT_TIME[f['slot']]} at {f['venue']}.   XI confirmed: "
                    f"{f['home_code']} {'yes' if f['home_xi'] == 11 else 'NO'}, {f['away_code']} {'yes' if f['away_xi'] == 11 else 'NO'}")
        self.sel_lbl.config(text=text)
        self.b_home.config(text=f"{f['home_code']} XI...")
        self.b_away.config(text=f"{f['away_code']} XI...")
        can = lambda tid: not played and (self.admin or mine == tid)
        self.b_home.config(state="normal" if can(f["home_id"]) else "disabled")
        self.b_away.config(state="normal" if can(f["away_id"]) else "disabled")
        self.b_card.config(state="normal" if played else "disabled")
        if self.admin:
            nm = S.next_match(self.conn)
            self.b_sim.config(state="normal" if nm and nm["match_id"] == f["match_id"] else "disabled")
            self.b_all.config(state="normal" if nm else "disabled")

    # ---------------------------------------------------------------- actions
    def make_schedule(self):
        ok, n = self.ui.do(S.create_schedule, self.ui.acct, self.start.get(), self.per_day.get(), self.legs.get())
        if ok:
            self.ui.say(f"Schedule created: {n} league matches, then the final")
            self.ui.refresh_all()

    def reset(self):
        if messagebox.askyesno("Reset season", "Delete the schedule, all results and injuries? Replacements leave their "
                                               "squads and injured players return.", parent=self):
            if self.ui.do(S.reset_season, self.ui.acct)[0]:
                self._shown_trophy = None
                self.ui.refresh_all()

    def pick_xi(self, side):
        f = self.current()
        if f:
            XIDialog(self.ui, f["match_id"], f[f"{side}_id"], on_done=self.ui.refresh_all)

    def scorecard(self):
        f = self.current()
        if f and f["status"] == "played":
            show_scorecard(self.ui, f["match_id"])

    def select_next(self):
        nm = S.next_match(self.conn)
        if nm and self.fx.tree.exists(str(nm["match_id"])):
            self.fx.tree.selection_set(str(nm["match_id"]))
            self.fx.tree.see(str(nm["match_id"]))
        self.show_selected()

    def _after(self, res_list):
        self.ui.refresh_all()
        self.select_next()
        injuries = [r["injury"] for r in res_list if r["injury"]]
        for inj in injuries:
            self.ui.say(f"Injury: {inj['player']} ({inj['team']}) - {inj['note']}. A same-tier replacement is needed.")
        st = S.state(self.conn)
        if st["champion"] and any(r["news"] == "champion" for r in res_list):
            show_trophy(self.ui, st["champion"])
        elif any(r["news"] == "final" for r in res_list):
            messagebox.showinfo("Final", "The league stage is over. The top two meet in the final.", parent=self)

    def simulate(self):
        f = self.current()
        if not f:
            return
        ok, res = self.ui.do(S.simulate_match, self.ui.acct, f["match_id"], None, set(Session.BOTS))
        if ok:
            self.ui.say(res["result"] + f"  -  player of the match {res['potm']}")
            self._after([res])
            if res["news"] != "champion":
                show_scorecard(self.ui, f["match_id"])
            if res["injury"]:
                messagebox.showwarning("Injury", f"{res['injury']['player']} ({res['injury']['team']}) is out for the season: "
                                                 f"{res['injury']['note']}.\n\nSign a replacement from the same tier "
                                                 "in the Injuries tab.", parent=self)

    def save_stats(self):
        """Store every player's season numbers (per team) in the database and write them to CSV + JSON files."""
        folder = filedialog.askdirectory(parent=self, title="Folder for the stats files",
                                         initialdir=os.path.join(E.APP_DIR, "exports") if os.path.isdir(os.path.join(E.APP_DIR, "exports")) else E.APP_DIR)
        if not folder:
            return
        ok, res = self.ui.do(S.export_season_stats, folder)
        if ok:
            if res["players"]:
                self.ui.say(f"Saved {res['players']} player rows to the database and to {res['csv']}")
            else:
                messagebox.showinfo("Player stats", "No matches have been played yet, so there is nothing to save.", parent=self)

    def play_all(self):
        missing = [t["name"] for t in E.all_teams(self.conn) if t["team_id"] not in Session.BOTS]
        if missing and not messagebox.askyesno(
                "Play all remaining",
                "These teams are not bots, so their XIs must already be confirmed for every match:\n"
                + ", ".join(missing) + "\n\nUse every team as a bot for this run instead?", parent=self):
            return
        ok, res = self.ui.do(S.play_all, self.ui.acct, None, None if missing else set(Session.BOTS))
        if ok:
            self.ui.say(f"{len(res)} matches played")
            self._after(res)

    def replace(self):
        sel = self.inj.selected()
        pend = {i["injury_id"]: i for i in S.pending_injuries(self.conn)}
        if not sel or int(sel) not in pend:
            messagebox.showinfo("Replacement", "Select an injury that still needs a replacement (marked NEEDED).", parent=self)
            return
        i = pend[int(sel)]
        if not (self.admin or self.ui.acct.get("team_id") == i["team_id"]):
            messagebox.showinfo("Replacement", "Only that team or the commissioner can sign his replacement.", parent=self)
            return
        ReplacementDialog(self.ui, i, on_done=self.ui.refresh_all)


class NamesTab(Tab):
    def __init__(self, nb, ui):
        super().__init__(nb, ui)
        admin = ui.acct["role"] == "admin"
        T(self, "Rename teams & players", "h1").pack(anchor="w")
        T(self, "Every change is kept - the old name stays visible as 'formerly ...', like X (formerly Twitter).",
          "body", PAL["muted"]).pack(anchor="w", pady=(0, 10))
        box = Card(self, "Team name", pad=12)
        box.pack(fill="x")
        row = tk.Frame(box.body, bg=PAL["card"])
        row.pack(fill="x")
        self.team, self.newteam, self._ids = tk.StringVar(), tk.StringVar(), {}
        if admin:
            self.combo = ttk.Combobox(row, textvariable=self.team, state="readonly", width=32)
            self.combo.pack(side="left")
        else:
            self.cur = T(row, "", "bold", bg=PAL["card"])
            self.cur.pack(side="left")
        T(row, "  new name:", "body", PAL["muted"], PAL["card"]).pack(side="left", padx=(14, 4))
        ttk.Entry(row, textvariable=self.newteam, width=26).pack(side="left")
        ttk.Button(row, text="Rename team", style="Accent.TButton", command=self.rename_team).pack(side="left", padx=10)
        if admin:
            pb = Card(self, "Player name  (select a player, then rename)", pad=12)
            pb.pack(fill="both", expand=True, pady=10)
            pb.body.configure(bg=PAL["card"])
            ttk.Button(pb.body, text="Rename selected player...", style="Accent.TButton", command=self.rename_player).pack(anchor="w", pady=(0, 8))
            self.browser = PlayerBrowser(pb.body, ui, height=6)
            self.browser.configure(bg=PAL["card"])
            self.browser.pack(fill="both", expand=True)
        T(self, "HISTORY", "small_b", PAL["muted"]).pack(anchor="w", pady=(10, 4))
        self.hist = Table(self, [("kind", "Type", 70, "w"), ("old", "Old name", 210, "w"), ("new", "New name", 210, "w"),
                                 ("by", "Changed by", 100, "w"), ("at", "When (UTC)", 150, "w")], height=5, flex=True)
        self.hist.pack(fill="both", expand=True)

    def refresh(self):
        teams = E.all_teams(self.conn)
        if self.ui.acct["role"] == "admin":
            sel = self._ids.get(self.team.get())
            self._ids = {f"{t['team_id']}  -  {t['name']}": t["team_id"] for t in teams}
            self.combo.config(values=list(self._ids))
            for k, v in self._ids.items():
                if v == sel:
                    self.team.set(k)
            if not self.team.get() and self._ids:
                self.team.set(next(iter(self._ids)))
        else:
            self.cur.config(text=E.team_summary(self.conn, self.ui.acct["team_id"])["display_name"])
        rows = [(f"t{r['history_id']}", ["team", r["old_name"], r["new_name"], r["changed_by"], r["changed_at"]], None)
                for r in self.conn.execute("SELECT * FROM team_name_history ORDER BY history_id")]
        rows += [(f"p{r['history_id']}", ["player", r["old_name"], r["new_name"], r["changed_by"], r["changed_at"]], None)
                 for r in self.conn.execute("SELECT * FROM player_name_history ORDER BY history_id")]
        self.hist.load(rows)

    def rename_team(self):
        new = self.newteam.get().strip()
        if not new:
            return
        tid = self.ui.acct["team_id"] if self.ui.acct["role"] == "team" else self._ids.get(self.team.get())
        ok, _ = self.ui.do(E.rename_team, self.ui.acct, tid, new)
        if ok:
            self.newteam.set("")
            self.ui.say(f"Team renamed - now {E.team_summary(self.conn, tid)['display_name']}")
            self.ui.refresh_all()

    def rename_player(self):
        pid = self.browser.selected_id()
        if not pid:
            messagebox.showinfo("Rename", "Select a player first.", parent=self)
            return
        p = E.get_player(self.conn, pid)
        new = simpledialog.askstring("Rename player", f"New name for {p['display_name']}:", parent=self)
        if new:
            ok, _ = self.ui.do(E.rename_player, self.ui.acct, pid, new)
            if ok:
                self.ui.say(f"Player renamed - now {E.get_player(self.conn, pid)['display_name']}")
                self.ui.refresh_all()


class AdminTab(Tab):
    live = True
    PHASES = ["setup", "retention", "auction", "completed"]

    def __init__(self, nb, ui):
        super().__init__(nb, ui)
        T(self, "Draft control", "h1").pack(anchor="w")
        T(self, "Move the draft through its phases, one step at a time.", "body", PAL["muted"]).pack(anchor="w", pady=(0, 10))
        stepper = Card(self, pad=16)
        stepper.pack(fill="x")
        self.pills = {}
        row = tk.Frame(stepper.body, bg=PAL["card"])
        row.pack(fill="x")
        for i, ph in enumerate(self.PHASES):
            lab = tk.Label(row, text=f"  {i + 1}.  {ph.capitalize()}  ", font=FONTS["bold"], padx=12, pady=8)
            lab.pack(side="left", padx=(0, 8))
            self.pills[ph] = lab
        self.round_lbl = T(row, "", "body", PAL["muted"], PAL["card"])
        self.round_lbl.pack(side="right")
        btns = tk.Frame(stepper.body, bg=PAL["card"])
        btns.pack(fill="x", pady=(14, 0))
        self.b = {}
        for key, text, cmd, sty in (("ret", "Open retention", self.open_ret, "Accent.TButton"), ("auc", "Start auction", self.start_auc, "Accent.TButton"),
                                    ("fin", "Finalize draft", self.finalize, "TButton"), ("rst", "Reset draft...", self.reset, "TButton")):
            self.b[key] = ttk.Button(btns, text=text, style=sty, command=cmd)
            self.b[key].pack(side="left", padx=(0, 10))
        T(stepper.body, "Reset wipes squads, retentions and bids and refunds every purse. Players, stats, new entries and name history are kept.",
          "small", PAL["muted"], PAL["card"]).pack(anchor="w", pady=(10, 0))

        bots = Card(self, "Bot teams", pad=12)
        bots.pack(fill="x", pady=10)
        r2 = tk.Frame(bots.body, bg=PAL["card"])
        r2.pack(fill="x")
        self.botlbl = T(r2, "", "body", bg=PAL["card"])
        self.botlbl.pack(side="left")
        ttk.Button(r2, text="Choose bot teams...", command=ui.choose_bots).pack(side="right")

        rules = Card(self, "Rules  (editable during setup)", pad=12)
        rules.pack(fill="both", expand=True)
        r3 = tk.Frame(rules.body, bg=PAL["card"])
        r3.pack(fill="x", pady=(0, 8))
        ttk.Button(r3, text="Edit selected rule...", command=self.edit_rule).pack(side="left")
        ttk.Button(r3, text="How tiers work", command=lambda: show_tier_rules(ui)).pack(side="left", padx=8)
        self.rules = Table(rules.body, [("key", "Rule", 220, "w"), ("val", "Value", 150, "e"), ("desc", "What it does", 480, "w")], height=6, flex=True)
        self.rules.pack(fill="both", expand=True)

    def refresh(self):
        st = E.draft_state(self.conn)
        s = st["status"]
        for ph, lab in self.pills.items():
            if ph == s:
                lab.config(bg=PAL["accent"], fg=PAL["on_accent"])
            elif self.PHASES.index(ph) < self.PHASES.index(s):
                lab.config(bg=PAL["accent_soft"], fg=PAL["accent_dark"])
            else:
                lab.config(bg=PAL["head"], fg=PAL["muted"])
        self.round_lbl.config(text=f"Round {st['current_round']}" if s == "auction" else "")
        self.b["ret"].config(state="normal" if s == "setup" else "disabled")
        self.b["auc"].config(state="normal" if s == "retention" else "disabled")
        self.b["fin"].config(state="normal" if s == "auction" else "disabled")
        self.botlbl.config(text="Bot teams: " + (", ".join(str(i) for i in sorted(Session.BOTS)) or "none - fully manual")
                           + ("   (auction pauses on bot lots so humans can bid)" if Session.BOTS and Session.PAUSE else ""))
        rows = []
        for r in self.conn.execute("SELECT * FROM rules"):
            v = f"{r['value']:,} lakh = {r['value'] / 100:g} Cr" if r["key"].endswith("_lakh") else str(r["value"])
            rows.append((r["key"], [r["key"], v, r["description"]], None))
        self.rules.load(rows)

    def open_ret(self):
        if self.ui.do(E.start_retention)[0]:
            self.ui.say("Retention window is open"); self.ui.refresh_all()

    def start_auc(self):
        if self.ui.do(E.start_auction)[0]:
            self.ui.say("Auction started - round 1"); self.ui.refresh_all()

    def finalize(self):
        if self.ui.do(E.finalize_draft)[0]:
            self.ui.say("Draft finalized"); self.ui.refresh_all()

    def reset(self):
        if simpledialog.askstring("Reset draft", "Type RESET to wipe all squads/retentions/lots and refund every purse:", parent=self) == "RESET":
            E.reset_draft(self.conn)
            self.ui.say("Draft reset")
            self.ui.refresh_all()

    def edit_rule(self):
        key = self.rules.selected()
        if not key:
            return
        if E.draft_state(self.conn)["status"] != "setup":
            messagebox.showwarning("Locked", "Rules can only be changed while the draft is in the setup phase.", parent=self)
            return
        cur = E.rule(self.conn, key)
        v = simpledialog.askinteger("Edit rule", f"{key}  (current {cur})\nNew value:", parent=self, initialvalue=cur)
        if v is not None:
            self.conn.execute("UPDATE rules SET value = ? WHERE key = ?", (v, key))
            if key == "budget_lakh":
                self.conn.execute("UPDATE teams SET budget_remaining_lakh = ?", (v,))
            self.ui.refresh_all()


class ExplainTab(Tab):
    """'How it works': plain-language explanation + SQL you can run against the live database."""
    PLAYGROUND = "11. SQL playground (read-only)"

    def __init__(self, nb, ui):
        super().__init__(nb, ui)
        self.columnconfigure(1, weight=1)
        self.rowconfigure(0, weight=1)
        # ---- left: topics
        left = Card(self, "Topics", pad=10)
        left.grid(row=0, column=0, sticky="ns", padx=(0, 10))
        self.topics = tk.Listbox(left.body, font=FONTS["body"], activestyle="none", exportselection=False, relief="flat",
                                 bg=PAL["card"], highlightthickness=0, selectbackground=PAL["accent"], selectforeground=PAL["on_accent"],
                                 width=28, height=6)
        for t in X.TOPICS:
            self.topics.insert("end", t["title"])
        self.topics.insert("end", self.PLAYGROUND)
        self.topics.pack(fill="both", expand=True)
        self.topics.bind("<<ListboxSelect>>", lambda _e: self.show_topic())
        self.counts = T(left.body, "", "small", PAL["muted"], PAL["card"], justify="left", anchor="w")
        self.counts.pack(fill="x", pady=(10, 0))

        # ---- right: explanation, buttons, SQL, result
        right = tk.Frame(self, bg=PAL["bg"])
        right.grid(row=0, column=1, sticky="nsew")
        right.columnconfigure(0, weight=1)
        right.rowconfigure(0, weight=3)
        right.rowconfigure(3, weight=2)
        right.rowconfigure(4, weight=3)
        self.text = tk.Text(right, wrap="word", font=FONTS["body"], bg=PAL["card"], fg=PAL["ink"], relief="flat",
                            padx=16, pady=12, height=5, width=30, highlightbackground=PAL["line"], highlightthickness=1)
        self.text.tag_configure("h", font=FONTS["h2"], foreground=PAL["accent_dark"], spacing3=8)
        self.text.tag_configure("p", spacing3=6)
        self.text.tag_configure("li", lmargin1=18, lmargin2=34, spacing3=2)
        self.text.tag_configure("formula", font="TkFixedFont", foreground=PAL["accent_dark"], spacing3=6)
        self.text.grid(row=0, column=0, sticky="nsew")
        self.buttons = tk.Frame(right, bg=PAL["bg"])
        self.buttons.grid(row=1, column=0, sticky="ew", pady=(8, 4))
        self.status = T(right, "", "bold", PAL["ink"], anchor="w", justify="left")
        self.status.grid(row=2, column=0, sticky="ew", pady=(2, 4))
        autowrap(right, self.status, margin=20)
        self.sql = tk.Text(right, wrap="word", font="TkFixedFont", bg=PAL["code_bg"], fg=PAL["code_fg"],
                           insertbackground=PAL["ink"], relief="flat", padx=12, pady=8,
                           height=4, width=30, highlightbackground=PAL["line"], highlightthickness=1)
        self.sql.grid(row=3, column=0, sticky="nsew")
        self.result_box = tk.Frame(right, bg=PAL["bg"])
        self.result_box.grid(row=4, column=0, sticky="nsew", pady=(8, 0))
        self.result = None
        self.topics.selection_set(0)
        self.show_topic()

    # -- helpers
    def refresh(self):
        c = self.conn
        n = {r["table"]: r["rows"] for r in E.table_counts(c)}
        kinds = {}
        for o in E.schema_objects(c):
            kinds[o["type"]] = kinds.get(o["type"], 0) + 1
        self.counts.config(text=f"This database right now:\n{kinds.get('table', 0)} tables, {kinds.get('view', 0)} views,\n"
                                f"{kinds.get('trigger', 0)} triggers, {kinds.get('index', 0)} indexes\n"
                                f"{n.get('players', 0)} players, {n.get('matches', 0)} matches,\n"
                                f"{n.get('bids', 0)} bids so far"
                                + ("" if E.has_match_data(c) else "\n\nMatch-by-match data not loaded:\nbest figures and hauls show n/a."))

    def _set_sql(self, text):
        self.sql.config(state="normal")
        self.sql.delete("1.0", "end")
        self.sql.insert("1.0", text)

    def _clear_result(self):
        if self.result is not None:
            self.result.destroy()
            self.result = None

    def _show_rows(self, cols, data, truncated=False):
        self._clear_result()
        widths = []
        for i, c in enumerate(cols):
            longest = max([len(str(c))] + [len(str(r[i])) for r in data[:60]])
            widths.append(max(60, min(320, longest * 8 + 16)))
        self.result = Table(self.result_box, [(f"c{i}", c, widths[i], "w") for i, c in enumerate(cols)], height=8, flex=True)
        self.result.pack(fill="both", expand=True)
        self.result.load([(i, ["NULL" if v is None else v for v in r], None) for i, r in enumerate(data)])
        return f"{len(data)} row{'s' if len(data) != 1 else ''}" + (" (first 500 shown)" if truncated else "")

    # -- topics
    def show_topic(self):
        sel = self.topics.curselection()
        if not sel:
            return
        idx = sel[0]
        self.text.config(state="normal")
        self.text.delete("1.0", "end")
        for w in self.buttons.winfo_children():
            w.destroy()
        self._clear_result()
        self.status.config(text="", fg=PAL["ink"])
        if idx >= len(X.TOPICS):
            self.show_playground()
            return
        topic = X.TOPICS[idx]
        self.text.insert("end", topic["title"] + "\n", "h")
        for line in topic["text"]:
            if line.startswith("- "):
                self.text.insert("end", "\u2022  " + line[2:] + "\n", "li")
            elif line.startswith("    "):
                self.text.insert("end", line.strip() + "\n", "formula")
            else:
                self.text.insert("end", line + "\n", "p")
        self.text.config(state="disabled")
        self._set_sql("Pick a button above: the SQL it runs appears here, the result below.")
        verbs = {"query": "Run", "break": "Try", "schema": "Show SQL", "code": "Show"}
        row = col = 0
        for item in topic["items"]:
            style = "Accent.TButton" if item[0] == "query" else ("Hammer.TButton" if item[0] == "break" else "TButton")
            b = ttk.Button(self.buttons, text=f"{verbs[item[0]]}: {item[1]}", style=style,
                           command=lambda it=item: self.run_item(it))
            b.grid(row=row, column=col, sticky="w", padx=(0, 6), pady=2)
            col += 1
            if col == 2:
                row, col = row + 1, 0

    def run_item(self, item):
        kind, caption = item[0], item[1]
        self._clear_result()
        if kind == "query":
            self._set_sql(item[2])
            try:
                cols, data, trunc = E.run_select(self.conn, item[2])
            except RuleError as e:
                self.status.config(text=str(e), fg=PAL["bad"])
                return
            msg = self._show_rows(cols, data, trunc)
            if not data and "innings" in item[2] and not E.has_match_data(self.conn):
                msg += "  -  empty because the match files have not been loaded (python load_data.py <folder>)"
            self.status.config(text=f"{caption}:  {msg}", fg=PAL["ink"])
        elif kind == "break":
            self._set_sql(item[2])
            blocked, msg = E.try_rule_break(self.conn, item[2])
            if blocked:
                self.status.config(text=f"REFUSED by the database:  {msg}", fg=PAL["hammer_dark"])
            else:
                self.status.config(text=msg, fg=PAL["good"])
        elif kind == "schema":
            objs = {o["name"]: o for o in E.schema_objects(self.conn)}
            self._set_sql("\n\n".join(objs[n]["sql"] + ";" for n in item[2] if n in objs))
            self.status.config(text=f"{caption}: the CREATE statements, read live from sqlite_master", fg=PAL["ink"])
        else:
            self._set_sql(item[2])
            self.status.config(text=caption, fg=PAL["ink"])

    # -- playground
    def show_playground(self):
        self.text.insert("end", "SQL playground\n", "h")
        self.text.insert("end", "Type any SELECT query in the box below and press Run. It runs on a READ-ONLY connection, "
                                "so nothing can be changed or deleted from here. Useful tables and views: v_player_card "
                                "(everything about a player), v_team_summary, v_squad_detail, v_rating_breakdown, "
                                "rating_criteria, tier_rules, lots, bids, matches, batting_innings, bowling_innings.\n", "p")
        self.text.config(state="disabled")
        self._set_sql(X.PLAYGROUND_EXAMPLES[0])
        ttk.Button(self.buttons, text="Run query", style="Accent.TButton", command=self.run_playground).pack(side="left")
        T(self.buttons, "  Examples:", "body", PAL["muted"]).pack(side="left", padx=(12, 4))
        self.example = tk.StringVar(value=X.PLAYGROUND_EXAMPLES[0])
        cb = ttk.Combobox(self.buttons, textvariable=self.example, values=X.PLAYGROUND_EXAMPLES, state="readonly", width=30)
        cb.pack(side="left", fill="x", expand=True)
        cb.bind("<<ComboboxSelected>>", lambda _e: self._set_sql(self.example.get()))
        self.sql.bind("<Control-Return>", lambda _e: (self.run_playground(), "break")[1])

    def run_playground(self):
        q = self.sql.get("1.0", "end").strip()
        self._clear_result()
        try:
            cols, data, trunc = E.run_select(self.conn, q)
        except RuleError as e:
            self.status.config(text=str(e), fg=PAL["bad"])
            return
        self.status.config(text=self._show_rows(cols, data, trunc) + "   (Ctrl+Enter runs the query)", fg=PAL["ink"])


class AccountTab(Tab):
    def __init__(self, nb, ui):
        super().__init__(nb, ui)
        card = Card(self, pad=22)
        card.pack(anchor="nw")
        b = card.body
        T(b, "Change password", "h1", bg=PAL["card"]).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 12))
        self.v = {k: tk.StringVar() for k in ("old", "new")}
        for i, (lab, k) in enumerate((("Current password", "old"), ("New password (min 6)", "new")), start=1):
            T(b, lab, "body", PAL["ink"], PAL["card"]).grid(row=i, column=0, sticky="w", pady=6, padx=(0, 18))
            ttk.Entry(b, textvariable=self.v[k], show="*", width=24).grid(row=i, column=1, sticky="w")
        ttk.Button(b, text="Change password", style="Accent.TButton", command=self.change).grid(row=3, column=1, sticky="w", pady=(14, 0))

    def change(self):
        ok, _ = self.ui.do(E.change_password, self.ui.acct, self.v["old"].get(), self.v["new"].get())
        if ok:
            self.v["old"].set(""); self.v["new"].set("")
            messagebox.showinfo("Password", "Password changed.", parent=self)


# =====================================================================  session window
class Session(tk.Frame):
    BOTS = set()          # shared by all windows
    PAUSE = True          # pause on bot-nominated lots so humans can bid
    instances = []

    def __init__(self, master, spawn):
        super().__init__(master, bg=PAL["bg"])
        Session.instances.append(self)
        self.pack(fill="both", expand=True)
        self.conn = E.connect()
        self.acct, self.spawn, self.nb, self.tabs = None, spawn, None, []
        self.status = tk.StringVar(value="")
        self._job, self._font_job = None, None
        self.show_login()
        self.winfo_toplevel().protocol("WM_DELETE_WINDOW", self.close_window)

    # -- helpers used by tabs
    def say(self, text):
        self.status.set(text)

    def busy(self, on):
        self.winfo_toplevel().config(cursor="watch" if on else "")
        self.update_idletasks()

    def do(self, fn, *a, **k):
        try:
            return True, fn(self.conn, *a, **k)
        except RuleError as e:
            messagebox.showwarning("Not allowed", str(e), parent=self)
            return False, None

    def refresh_all(self):
        for t in self.tabs:
            try:
                t.refresh()
            except tk.TclError:
                pass
        self.header_refresh()

    def choose_bots(self):
        d = tk.Toplevel(self)
        d.title("Bot teams")
        d.configure(bg=PAL["bg"], padx=20, pady=16)
        d.transient(self.winfo_toplevel())
        T(d, "Which teams should the computer play?", "h2").pack(anchor="w")
        T(d, "Bots nominate and bid with random valuations, but obey every rule.", "body", PAL["muted"]).pack(anchor="w", pady=(0, 10))
        vars_ = {}
        for t in E.all_teams(self.conn):
            vars_[t["team_id"]] = tk.BooleanVar(value=t["team_id"] in Session.BOTS)
            ttk.Checkbutton(d, text=t["name"], variable=vars_[t["team_id"]]).pack(anchor="w", pady=1)
        pause = tk.BooleanVar(value=Session.PAUSE)
        ttk.Checkbutton(d, text="Let me bid on lots the bots nominate (recommended)", variable=pause).pack(anchor="w", pady=(12, 0))

        def ok():
            Session.BOTS = {i for i, v in vars_.items() if v.get()}
            Session.PAUSE = pause.get()
            d.destroy()
            self.say(f"Bot teams: {sorted(Session.BOTS) or 'none'}")
            self.refresh_all()

        row = tk.Frame(d, bg=PAL["bg"])
        row.pack(fill="x", pady=(14, 0))
        ttk.Button(row, text="All", command=lambda: [v.set(True) for v in vars_.values()]).pack(side="left")
        ttk.Button(row, text="None", command=lambda: [v.set(False) for v in vars_.values()]).pack(side="left", padx=6)
        ttk.Button(row, text="OK", style="Accent.TButton", command=ok).pack(side="right")
        d.wait_visibility()
        d.grab_set()

    # -- screens
    def rethemed(self):
        """Rebuild this window in the new colours, on the same tab."""
        self.configure(bg=PAL["bg"])
        self.winfo_toplevel().configure(bg=PAL["bg"])
        if self.acct:
            idx = self.nb.index(self.nb.select()) if self.nb else 0
            self.show_main()
            try:
                self.nb.select(idx)
            except tk.TclError:
                pass
        else:
            self.show_login()

    def toggle_theme(self):
        Theme.set(not Theme.dark, self.winfo_toplevel())

    def clear(self):
        if self._job:
            self.after_cancel(self._job)
            self._job = None
        for w in self.winfo_children():
            w.destroy()
        self.nb, self.tabs = None, []

    def show_login(self):
        self.clear()
        self.acct = None
        self.winfo_toplevel().title("PSL 2027 - Draft & Auction")
        area = scroll_area(self)                         # still reachable with very large text
        wrap = tk.Frame(area, bg=PAL["bg"])
        wrap.pack(expand=True, pady=20)
        T(wrap, "PSL 2027", "huge", PAL["accent_dark"]).pack()
        T(wrap, "Draft & Auction", "h2", PAL["muted"]).pack(pady=(0, 4))
        counts = E.tier_counts(self.conn)
        row = tk.Frame(wrap, bg=PAL["bg"])
        row.pack(pady=(0, 16))
        for c in counts:
            bgc, fg = TIER_STYLE[c["tier"]]
            tk.Label(row, text=f" {c['tier']} {c['players']} ", bg=bgc, fg=fg, font=FONTS["small_b"], padx=6, pady=2).pack(side="left", padx=3)
        card = Card(wrap, pad=22)
        card.pack()
        b = card.body
        self.u, self.p = tk.StringVar(), tk.StringVar()
        T(b, "Username", "body", PAL["muted"], PAL["card"]).grid(row=0, column=0, sticky="w")
        eu = ttk.Entry(b, textvariable=self.u, width=30)
        eu.grid(row=1, column=0, sticky="ew", pady=(2, 10))
        T(b, "Password", "body", PAL["muted"], PAL["card"]).grid(row=2, column=0, sticky="w")
        ep = ttk.Entry(b, textvariable=self.p, show="*", width=30)
        ep.grid(row=3, column=0, sticky="ew", pady=(2, 14))
        ttk.Button(b, text="Log in", style="Accent.TButton", command=self.try_login).grid(row=4, column=0, sticky="ew")
        self.bad = T(b, "", "small", PAL["bad"], PAL["card"])
        self.bad.grid(row=5, column=0, sticky="w", pady=(6, 0))
        ep.bind("<Return>", lambda _e: self.try_login())
        eu.bind("<Return>", lambda _e: ep.focus())

        T(wrap, "or pick a team", "small", PAL["muted"]).pack(pady=(16, 6))
        grid = tk.Frame(wrap, bg=PAL["bg"])
        grid.pack()
        for i, t in enumerate(E.all_teams(self.conn)):
            ttk.Button(grid, text=t["name"], width=20,
                       command=lambda c=t["short_code"].lower(): (self.u.set(c), ep.focus())).grid(row=i // 4, column=i % 4, padx=3, pady=3)
        row2 = tk.Frame(wrap, bg=PAL["bg"])
        row2.pack(pady=(8, 0))
        ttk.Button(row2, text="Commissioner", command=lambda: (self.u.set("admin"), ep.focus())).pack(side="left", padx=4)
        ttk.Button(row2, text="Open another window", command=self.spawn).pack(side="left", padx=4)
        ttk.Button(row2, text="Light mode" if Theme.dark else "Dark mode", command=self.toggle_theme).pack(side="left", padx=4)
        self.add_font_slider(self, place=True)
        eu.focus()

    def add_font_slider(self, parent, place=False, dark=False):
        bg = PAL["hdr"] if dark else PAL["bg"]
        box = tk.Frame(parent, bg=bg)
        fg = "white" if dark else PAL["muted"]
        tk.Label(box, text="A", bg=bg, fg=fg, font=("TkDefaultFont", 9)).pack(side="left")
        self.size_var = tk.DoubleVar(value=Fonts.size)
        sc = ttk.Scale(box, from_=Fonts.MIN, to=Fonts.MAX, orient="horizontal", length=140, variable=self.size_var,
                       style="Header.Horizontal.TScale" if dark else "Horizontal.TScale", command=self._slide)
        sc.pack(side="left", padx=6)
        sc.bind("<ButtonRelease-1>", lambda _e: self._apply_font())
        tk.Label(box, text="A", bg=bg, fg=fg, font=("TkDefaultFont", 18, "bold")).pack(side="left")
        self.size_lbl = tk.Label(box, text=f"{Fonts.size} pt", bg=bg, fg=fg, width=6, font=("TkDefaultFont", 9))
        self.size_lbl.pack(side="left")
        self.scale = sc
        if place:
            box.place(relx=1.0, x=-16, y=12, anchor="ne")
        return box

    def _slide(self, v):
        self.size_lbl.config(text=f"{round(float(v))} pt")
        if self._font_job:
            self.after_cancel(self._font_job)
        self._font_job = self.after(250, self._apply_font)      # also applies while dragging, after a short pause

    def _apply_font(self):
        self._font_job = None
        Fonts.apply(round(self.size_var.get()))
        self.size_var.set(Fonts.size)
        self.size_lbl.config(text=f"{Fonts.size} pt")

    def try_login(self):
        a = E.authenticate(self.conn, self.u.get(), self.p.get())
        if not a:
            self.bad.config(text="Wrong username or password")
            self.p.set("")
            return
        self.acct = a
        self.show_main()

    def show_main(self):
        self.clear()
        a = self.acct
        head = tk.Frame(self, bg=PAL["hdr"])
        head.pack(fill="x")
        inner = tk.Frame(head, bg=PAL["hdr"], padx=18, pady=10)
        inner.pack(fill="x")
        left = tk.Frame(inner, bg=PAL["hdr"])
        left.pack(side="left")
        self.head_lbl = tk.Label(left, bg=PAL["hdr"], fg="white", font=FONTS["h2"], anchor="w")
        self.head_lbl.pack(anchor="w")
        self.head_sub = tk.Label(left, bg=PAL["hdr"], fg=PAL["hdr_sub"], font=FONTS["small"], anchor="w")
        self.head_sub.pack(anchor="w")
        ttk.Button(inner, text="Log out", style="Header.TButton", command=self.show_login).pack(side="right")
        ttk.Button(inner, text="New window", style="Header.TButton", command=self.spawn).pack(side="right", padx=8)
        ttk.Button(inner, text="Light mode" if Theme.dark else "Dark mode", style="Header.TButton",
                   command=self.toggle_theme).pack(side="right")
        self.add_font_slider(inner, dark=True).pack(side="right", padx=18)

        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True, padx=12, pady=(8, 0))
        if a["role"] == "admin":
            plan = [("Draft control", AdminTab), ("Auction room", AuctionTab), ("Squads", SquadTab), ("Season", SeasonTab),
                    ("Players", PlayersTab), ("Teams", TeamsTab), ("Add player / T20 stats", AddPlayerTab), ("Names", NamesTab),
                    ("How it works", ExplainTab), ("Account", AccountTab)]
        else:
            plan = [("Auction room", AuctionTab), ("My squad", SquadTab), ("Season", SeasonTab), ("Retention", RetentionTab),
                    ("Players", PlayersTab),
                    ("Teams", TeamsTab), ("Register player", RegisterTab), ("Names", NamesTab), ("How it works", ExplainTab),
                    ("Account", AccountTab)]
        for title, cls in plan:
            tab = cls(self.nb, self)
            self.nb.add(tab.outer, text=f"  {title}  ")
            self.tabs.append(tab)
        self.nb.bind("<<NotebookTabChanged>>", lambda _e: self.refresh_current())
        tk.Label(self, textvariable=self.status, bg=PAL["head"], fg=PAL["ink"], anchor="w", padx=14, pady=5,
                 font=FONTS["small"]).pack(fill="x", side="bottom")
        self.refresh_all()
        self._job = self.after(REFRESH_MS, self.tick)

    def header_refresh(self):
        if not self.acct:
            return
        st = E.draft_state(self.conn)
        if self.acct["role"] == "admin":
            self.head_lbl.config(text="Commissioner")
            self.winfo_toplevel().title("PSL 2027 - Commissioner")
        else:
            t = E.team_summary(self.conn, self.acct["team_id"])
            self.head_lbl.config(text=t["display_name"])
            self.winfo_toplevel().title(f"PSL 2027 - {t['name']}")
        extra = "" if self.acct["role"] == "admin" else f"   |   budget {cr(E.team_summary(self.conn, self.acct['team_id'])['budget_remaining_lakh'])}"
        self.head_sub.config(text=f"PSL 2027  -  draft phase: {st['status'].upper()}{extra}")

    def current_tab(self):
        w = self.nametowidget(self.nb.select())
        return getattr(w, "tab", w)

    def refresh_current(self):
        try:
            tab = self.current_tab()
            tab.refresh()
            tab.after(60, tab.scroller._fit)             # content changed size: keep the scroll bars honest
        except tk.TclError:
            pass

    def tick(self):
        try:
            if not self.acct:
                return
            tab = self.current_tab()
            if tab.live:
                tab.refresh()
            self.header_refresh()
            self._job = self.after(REFRESH_MS, self.tick)
        except tk.TclError:
            pass

    def close_window(self):
        if self in Session.instances:
            Session.instances.remove(self)
        top = self.winfo_toplevel()
        if self._job:
            try:
                self.after_cancel(self._job)
            except tk.TclError:
                pass
        top.destroy()


class PSLApp(tk.Tk):
    def __init__(self):
        super().__init__()
        Theme.set(load_settings().get("dark", False), save=False)
        self.configure(bg=PAL["bg"])
        make_style(self)
        install_wheel(self)
        Fonts.setup(self)
        self.title("PSL 2027 - Draft & Auction")
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"{min(1560, sw - 60)}x{min(940, sh - 90)}+30+20")
        self.minsize(1000, 640)
        for seq, d in (("<Control-plus>", 1), ("<Control-equal>", 1), ("<Control-KP_Add>", 1), ("<Control-minus>", -1),
                       ("<Control-KP_Subtract>", -1)):
            self.bind_all(seq, lambda _e, d=d: Fonts.apply(Fonts.size + d))
        self.bind_all("<Control-0>", lambda _e: Fonts.apply(13))
        Session(self, self.new_window)

    def new_window(self):
        w = tk.Toplevel(self)
        sw, sh = w.winfo_screenwidth(), w.winfo_screenheight()
        w.geometry(f"{min(1560, sw - 60)}x{min(940, sh - 90)}+60+40")
        Session(w, self.new_window)


def main():
    PSLApp().mainloop()


if __name__ == "__main__":
    main()
