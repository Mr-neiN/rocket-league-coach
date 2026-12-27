"""Rocket League input coach. Double-click to run."""
import ctypes
import json
import os
import queue
import socket
import subprocess
import sys
import threading
import time
import tkinter as tk
import winsound
from pathlib import Path

import pads
import plan
import replay
import update
from engine import (DEFAULT_BINDINGS, FOLDERS, GREAT, INFO, MECHANICS, MISS, OK, ROLL_SIDES, TARGETS, Tracker, _roll_dir, grade,
                    advise_follow, grade_flipreset)

from flights import P, grade_flight, guide_message, list_message, requirements, ring_message
from watch import Watcher, grade_measured, summarise

HERE = Path(__file__).resolve().parent
SETTINGS = HERE / "settings.json"
HISTORY = HERE / "history.jsonl"  # one graded result per line
RAW = HERE / "raw.jsonl"          # what each result was graded from, so it can be regraded
# The plugin opens the coach at this path when the game starts (plugin/launch.h).
AUTO_OPEN = Path(os.environ.get("APPDATA", "")) / "bakkesmod" / "bakkesmod" / "data" / "flipcoach.txt"
TITLE = "Rocket League input coach"
PLUGIN_VERSION = 11     # must match HELLO in plugin/FlipCoach.cpp
PLUGIN_PORT = 49731  # must match COACH_PORT in plugin/FlipCoach.cpp

BG, PANEL, LINE = "#12161d", "#1b212b", "#2d3644"
TEXT, DIM, ACCENT = "#eef1f5", "#98a3b3", "#4d9bff"
COLOR = {GREAT: "#4fd18b", OK: "#f2b84b", MISS: "#f3726b", INFO: DIM}
WORD = {GREAT: "Good", OK: "Close", MISS: "Miss", INFO: ""}
ACTIONS = [("jump", "Jump"), ("boost", "Boost"), ("airroll", "Air roll"),
           ("airroll_left", "Air roll left"), ("airroll_right", "Air roll right")]
FONT = "Segoe UI"


def load_settings():
    s = {"bindings": dict(DEFAULT_BINDINGS), "mechanic": "speedflip", "sound": True,
         "voice": True, "on_top": True, "dodge_deadzone": 0.5, "roll_side": "left", "last_open": {}, "ring": True, "plan": None,
         "auto_open": True, "check_updates": True}
    try:
        saved = json.loads(SETTINGS.read_text("utf-8"))
        s["bindings"].update(saved.pop("bindings", {}))
        s.update(saved)
    except (OSError, ValueError):
        pass
    if s["mechanic"] not in MECHANICS:
        s["mechanic"] = "speedflip"
    if s["roll_side"] not in ROLL_SIDES:
        s["roll_side"] = "left"
    return s


def save_auto_open(on):
    """Tells the plugin where to find this coach, or that it shouldn't open it."""
    try:
        if on:
            AUTO_OPEN.write_text(str(HERE / "coach.pyw"), "utf-8")
        else:
            AUTO_OPEN.unlink(missing_ok=True)
    except OSError:
        pass  # BakkesMod isn't installed


def port_free():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            sock.bind(("127.0.0.1", PLUGIN_PORT))
            return True
        except OSError:
            return False


def already_open(wait=0):
    """True if another coach holds the plugin's port. Brings its window to the front.

    wait is how many seconds to give an old window that's closing to make room for this one."""
    until = time.monotonic() + wait
    while time.monotonic() < until and not port_free():
        time.sleep(0.1)
    if port_free():
        return False
    user32 = ctypes.windll.user32
    user32.FindWindowW.restype = ctypes.c_void_p
    window = user32.FindWindowW(None, TITLE)
    if not window:
        return False  # something else has the port; the controller mechanics still work
    window = ctypes.c_void_p(window)
    if user32.IsIconic(window):
        user32.ShowWindow(window, 9)  # restore
    user32.SetForegroundWindow(window)
    return True


def load_history():
    out = {m: [] for m in MECHANICS}
    try:
        for line in HISTORY.read_text("utf-8").splitlines():
            row = json.loads(line)
            out[row["mechanic"]].append(row)
    except (OSError, ValueError, KeyError):
        pass
    return out


def load_raw():
    try:
        return [json.loads(line) for line in RAW.read_text("utf-8").splitlines()]
    except (OSError, ValueError):
        return []


def append(path, row):
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def compact_inputs(attempt):
    """[ms since first jump, stick x, stick y, buttons], keeping only samples that changed."""
    out = []
    for s in attempt.samples:
        row = [round((s.t - attempt.jump_t) * 1000), round(s.x, 2), round(s.y, 2), " ".join(sorted(s.buttons))]
        if not out or row[1:] != out[-1][1:]:
            out.append(row)
    return out


class Voice:
    """Speaks through Windows' built-in English voice, if there is one."""

    SCRIPT = ("Add-Type -AssemblyName System.Speech;"
              "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
              "$v=$s.GetInstalledVoices()|?{$_.Enabled -and $_.VoiceInfo.Culture.Name -like 'en*'}"
              "|select -First 1;"
              "if(-not $v){'none';exit};$s.SelectVoice($v.VoiceInfo.Name);$s.Rate=2;'ready';"
              "while($null -ne ($l=[Console]::In.ReadLine())){$s.SpeakAsyncCancelAll();"
              "[void]$s.SpeakAsync($l)}")

    def __init__(self):
        self.state = "starting"
        self.proc = None
        threading.Thread(target=self._start, daemon=True).start()

    def _start(self):
        try:
            self.proc = subprocess.Popen(
                ["powershell", "-NoProfile", "-Command", self.SCRIPT], text=True,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW)
            self.state = self.proc.stdout.readline().strip() or "none"
        except OSError:
            self.state = "none"

    def say(self, text):
        if self.state == "ready":
            try:
                self.proc.stdin.write(text + "\n")
                self.proc.stdin.flush()
            except OSError:
                self.state = "none"

    def close(self):
        if self.proc:
            self.proc.kill()


class App:
    def __init__(self, root, start_reader=True):
        self.root = root
        self.s = load_settings()
        self.history = load_history()
        self.raw = load_raw()
        for rows in self.history.values():  # the rules have changed, so score old tries by today's
            for row in rows:
                row["score"] = replay.rebuild(row, self.raw, self.s["dodge_deadzone"]).score
        self.view = None  # which past try is open; None means the latest
        self.events = queue.SimpleQueue()
        self.tracker = Tracker(self.s["bindings"])
        self.live = None
        self.prev_buttons = frozenset()
        self.pad_name = None
        self.plugin_seen = None  # when the plugin last said hello
        self.plugin_on = False
        self.plugin_sock = self.plugin_address = None
        self.plugin_old = False
        self.plugin_v = 0
        self.watcher = Watcher()
        self.release = None      # a newer version, if GitHub has one
        self.updating = False
        self.restart = None      # what the next window should open, if this one closes to restart
        self.checking = False
        self.changes = update.Changes(HERE)
        self.pressed_at = -99
        self.today = None        # "plan" or "progress" while the Today folder is open
        self.following = False   # working through the plan, moving on by itself
        self.moving_on = None
        self.last = None
        self.rebinding = None
        self.dialog = None
        self.voice = Voice()
        self.k = root.winfo_fpixels("1i") / 96
        self._build()
        self.show_mechanic(self.s["mechanic"])
        self.show_today("plan")
        threading.Thread(target=self.listen, daemon=True).start()
        if update.is_checkout(HERE):
            root.after(2000, self.look_for_changes)
        elif self.s["check_updates"]:
            self.look_for_update()
        if start_reader:
            pads.Reader(self.on_sample, lambda n: self.events.put(("pad", n))).start()
        self.tick()

    def px(self, n):
        return round(n * self.k)

    # --- controller thread ---------------------------------------------------
    def on_sample(self, s):
        self.live = s
        for name in s.buttons - self.prev_buttons:
            self.events.put(("press", name))
        self.prev_buttons = s.buttons
        attempt = self.tracker.feed(s)
        if attempt:
            self.events.put(("attempt", attempt))

    def listen(self):
        """Receives messages from the BakkesMod plugin on this PC."""
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.bind(("127.0.0.1", PLUGIN_PORT))
        except OSError:
            return  # another coach window has it
        self.plugin_sock = sock
        while True:
            try:
                data, self.plugin_address = sock.recvfrom(65535)
                self.events.put(("plugin", json.loads(data)))
            except (OSError, ValueError):
                pass

    # --- layout --------------------------------------------------------------
    def label(self, parent, text="", size=10, color=TEXT, bold=False, **kw):
        return tk.Label(parent, text=text, bg=parent["bg"], fg=color, anchor="w", justify="left",
                        font=(FONT, size, "bold" if bold else "normal"), **kw)

    def button(self, parent, text, command):
        b = tk.Button(parent, text=text, command=command, bg=PANEL, fg=TEXT, relief="flat", bd=0,
                      activebackground=LINE, activeforeground=TEXT, font=(FONT, 10),
                      padx=self.px(12), pady=self.px(6), cursor="hand2",
                      highlightthickness=self.px(1), highlightbackground=BG, highlightcolor=ACCENT)
        return b

    def _build(self):
        root, px = self.root, self.px
        root.title(TITLE)
        root.configure(bg=BG)
        root.geometry(f"{px(590)}x{px(735)}")
        root.minsize(px(580), px(700))
        root.attributes("-topmost", self.s["on_top"])
        root.protocol("WM_DELETE_WINDOW", self.close)
        main = tk.Frame(root, bg=BG, padx=px(18), pady=px(14))
        main.pack(fill="both", expand=True)

        top = tk.Frame(main, bg=BG)
        top.pack(fill="x")
        self.folders, self.tabs = {}, {}
        for name in ["Today"] + FOLDERS:
            b = self.button(top, name, lambda n=name: self.open_folder(n))
            b.config(padx=px(8))
            b.pack(side="left", padx=(0, px(5)))
            self.folders[name] = b
        shelf = tk.Frame(main, bg=BG)
        shelf.pack(fill="x", pady=(px(8), 0))
        for key, m in MECHANICS.items():
            b = self.button(shelf, m["name"], lambda k=key: self.show_mechanic(k))
            b.config(padx=px(8), pady=px(4))
            self.tabs[key] = b
        self.today_tabs = {}
        for key, name in (("plan", "Plan"), ("progress", "Progress")):
            b = self.button(shelf, name, lambda k=key: self.show_today(k))
            b.config(padx=px(8), pady=px(4))
            self.today_tabs[key] = b
        self.update_button = self.button(shelf, "", self.install_update)
        self.update_button.config(padx=px(8), pady=px(4), bg=COLOR[GREAT], fg="#0b1016")
        self.pad_label = self.label(top, "No controller", 9, DIM)
        self.pad_label.pack(side="right")

        foot = self.foot = tk.Frame(main, bg=BG)
        foot.pack(side="bottom", fill="x", pady=(px(10), 0))
        self.button(foot, "Buttons", self.open_bindings).pack(side="left")
        self.toggles = {}
        for key, name in (("sound", "Sound"), ("voice", "Voice"), ("on_top", "Stay on top"), ("ring", "Guides")):
            b = self.button(foot, name, lambda k=key: self.toggle(k))
            b.config(padx=px(8))
            b.pack(side="left", padx=(px(6), 0))
            self.toggles[key] = (b, name)
        self.paint_toggles()

        sides = self.sides = tk.Frame(main, bg=BG)
        sides.pack(side="bottom", fill="x", pady=(px(10), 0))
        self.label(sides, "Air roll", 10, DIM).pack(side="left", padx=(0, px(10)))
        self.side_buttons = {}
        for side in ROLL_SIDES:
            b = self.button(sides, side.capitalize(), lambda v=side: self.set_roll_side(v))
            b.pack(side="left", padx=(0, px(6)))
            self.side_buttons[side] = b
        self.paint_sides()

        trend = self.trend_box = tk.Frame(main, bg=BG)
        trend.pack(side="bottom", fill="x", pady=(px(12), 0))
        nav = tk.Frame(trend, bg=BG)
        nav.pack(fill="x")
        self.newer = self.button(nav, "Newer", lambda: self.step(1))
        self.older = self.button(nav, "Older", lambda: self.step(-1))
        for b in (self.newer, self.older):
            b.config(font=(FONT, 9), padx=px(8), pady=px(2), disabledforeground=LINE)
            b.pack(side="right", padx=(px(6), 0))
        self.trend_label = self.label(nav, "", 9, DIM)
        self.trend_label.pack(side="left", fill="x", expand=True)
        root.bind("<Left>", lambda e: self.step(-1))
        root.bind("<Right>", lambda e: self.step(1))
        self.trend = tk.Canvas(trend, bg=BG, height=px(44), highlightthickness=0)
        self.trend.pack(fill="x", pady=(px(4), 0))
        self.trend.config(cursor="hand2")
        self.trend.bind("<Button-1>", self.click_bar)

        head = tk.Frame(main, bg=BG)
        head.pack(fill="x", pady=(px(16), px(10)))
        self.score = self.label(head, "", 34, bold=True)
        self.headline = self.label(head, "", 13, wraplength=px(290))
        self.score.pack(side="left", padx=(0, px(14)))
        self.headline.pack(side="left", fill="x", expand=True)

        self.body = tk.Frame(main, bg=BG)
        self.body.pack(fill="both", expand=True)
        for c in (self.trend,):
            c.bind("<Configure>", lambda e: self.draw_trend())

    def paint_toggles(self):
        for key, (b, name) in self.toggles.items():
            on = self.s[key]
            b.config(text=f"{name} {'on' if on else 'off'}", fg=TEXT if on else DIM)

    def paint_sides(self):
        for side, b in self.side_buttons.items():
            on = side == self.s["roll_side"]
            b.config(bg=ACCENT if on else PANEL, fg="#0b1016" if on else TEXT)

    def set_roll_side(self, side):
        self.s["roll_side"] = side
        self.paint_sides()
        self.save()

    def toggle(self, key):
        self.s[key] = not self.s[key]
        if key == "on_top":
            self.root.attributes("-topmost", self.s[key])
        if key == "ring":
            self.send_guides()
        self.paint_toggles()
        self.save()

    def save(self):
        SETTINGS.write_text(json.dumps(self.s, indent=2), "utf-8")

    # --- content -------------------------------------------------------------
    def open_folder(self, name):
        if name == "Today":
            self.show_today("plan")
            return
        inside = [k for k, m in MECHANICS.items() if m["folder"] == name]
        last = self.s["last_open"].get(name)
        self.show_mechanic(last if last in inside else inside[0])  # mechanics can move between folders

    def paint_folders(self, folder):
        for name, b in self.folders.items():
            b.config(bg=TEXT if name == folder else PANEL, fg=BG if name == folder else TEXT)
        for b in (*self.tabs.values(), *self.today_tabs.values(), self.update_button):
            b.pack_forget()

    def show_mechanic(self, key):
        self.today = None
        self.following = False
        self.s["mechanic"] = key
        folder = MECHANICS[key]["folder"]
        self.s["last_open"][folder] = key
        self.paint_folders(folder)
        self.trend_box.pack(side="bottom", fill="x", pady=(self.px(12), 0), after=self.foot)
        for k, m in MECHANICS.items():
            if m["folder"] == folder:
                self.tabs[k].pack(side="left", padx=(0, self.px(6)))
        self.save()
        self.last = None
        self.view = None
        self.send_guides()
        for k, b in self.tabs.items():
            b.config(bg=ACCENT if k == key else PANEL, fg="#0b1016" if k == key else TEXT)
        self.score.pack_forget()
        self.show_prompt()
        if key not in ("speedflip", "halfflip"):  # no air roll to grade
            self.sides.pack_forget()
        else:
            self.sides.pack(side="bottom", fill="x", pady=(self.px(10), 0), before=self.trend_box)
        self.show_steps()
        self.show_summary()
        self.draw_trend()

    # --- today: the plan and progress ----------------------------------------
    def show_today(self, page):
        """Nothing is graded here except what's graded in the background."""
        self.today, self.following, self.last, self.view = page, False, None, None
        self.paint_folders("Today")
        for k, b in self.today_tabs.items():
            b.config(bg=ACCENT if k == page else PANEL, fg="#0b1016" if k == page else TEXT)
            b.pack(side="left", padx=(0, self.px(6)))
        self.show_update()
        self.score.pack_forget()
        self.sides.pack_forget()
        self.trend_box.pack_forget()
        self.send_guides()
        self.draw_plan() if page == "plan" else self.draw_progress()

    # --- updates and restarts ------------------------------------------------
    def look_for_update(self):
        threading.Thread(target=lambda: self.events.put(("release", update.newer())), daemon=True).start()

    def show_update(self):
        if self.release and self.today:
            text = "Updating" if self.updating else f"Update to {self.release['version']}"
            self.update_button.config(text=text, state="disabled" if self.updating else "normal")
            self.update_button.pack(side="right")

    def install_update(self):
        if self.updating:
            return
        self.updating = True
        self.show_update()

        def work():
            try:
                update.install(self.release, HERE)
                self.events.put(("updated", None))
            except update.UpdateError as e:
                self.events.put(("updated", str(e)))
        threading.Thread(target=work, daemon=True).start()

    def on_updated(self, problem):
        self.updating = False
        if not problem:
            self.start_again()
            return
        self.show_update()
        if self.today:
            self.headline.config(text=f"Couldn't update. {problem}", fg=TEXT)

    def look_for_changes(self):
        """In a git checkout: restarts with the new code, once it loads and the player takes a break."""
        if self.changes.settled() and not self.checking and self.resting():
            self.checking = True
            threading.Thread(target=lambda: self.events.put(("changed", update.works(HERE))), daemon=True).start()
        self.root.after(2000, self.look_for_changes)

    def resting(self):
        return not self.dialog and self.moving_on is None and time.monotonic() - self.pressed_at > 8

    def on_changed(self, loads):
        self.checking = False
        if not loads:
            self.changes.forget()  # wait for the next change
        elif self.resting():
            self.start_again()

    def start_again(self):
        self.save()
        self.restart = {"today": self.today, "following": self.following, "place": self.root.geometry()}
        self.close()

    def carry_on(self, state):
        """Opens what the window before the restart had open."""
        self.root.geometry(state["place"])
        if state["today"]:
            self.show_today(state["today"])
        elif state["following"]:
            self.start_item(self.s["mechanic"])
        else:
            self.show_mechanic(self.s["mechanic"])

    def todays_plan(self):
        if not plan.usable(self.s["plan"], time.time()):
            self.new_plan()
        return self.s["plan"]

    def new_plan(self, skip=()):
        self.s["plan"] = plan.make(self.history, time.time(), skip)
        for item in self.s["plan"]["items"]:
            rows = self.history[item["mechanic"]][-plan.RECENT:]
            item["fix"] = plan.fix_first([replay.rebuild(r, self.raw, self.s["dodge_deadzone"]) for r in rows])
        self.save()

    def another_plan(self):
        self.new_plan([i["mechanic"] for i in self.s["plan"]["items"]])
        self.show_today("plan")

    def start_item(self, mechanic):
        self.show_mechanic(mechanic)
        self.following = True
        self.draw_trend()

    def draw_plan(self):
        px, p = self.px, self.todays_plan()
        self.clear_body()
        self.body.columnconfigure(0, weight=1)
        self.body.columnconfigure(1, weight=0)
        following = plan.next_item(p, self.history)
        self.headline.config(fg=TEXT, text=f"{len(p['items'])} things to practise today, {plan.TRIES} tries each."
                             if following else "Done for today. Nice work.")
        for i, item in enumerate(p["items"]):
            m = item["mechanic"]
            tries, clean = plan.done(p, item, self.history)
            over = tries >= plan.TRIES
            box = tk.Frame(self.body, bg=PANEL, padx=px(12), pady=px(9))
            box.grid(row=i, column=0, columnspan=2, sticky="ew", pady=(0, px(8)))
            box.columnconfigure(0, weight=1)
            self.label(box, MECHANICS[m]["name"], 12, bold=True).grid(row=0, column=0, sticky="w")
            self.label(box, "Done" if over else f"{tries} of {plan.TRIES}", 10,
                       COLOR[GREAT] if over else DIM, True).grid(row=0, column=1, sticky="e")
            bar = tk.Frame(box, bg=LINE, height=px(4))
            bar.grid(row=1, column=0, columnspan=2, sticky="ew", pady=px(6))
            if tries:
                tk.Frame(bar, bg=COLOR[GREAT] if over else ACCENT).place(
                    relwidth=min(1, tries / plan.TRIES), relheight=1)
            goal = f" Go for {item['aim']} clean ones." if item["aim"] else ""
            text = f"{clean} clean" + (f", you went for {item['aim']}." if item["aim"] else ".") if over else item["why"] + goal
            self.label(box, text, 10, wraplength=px(440)).grid(row=2, column=0, sticky="w")
            if item.get("fix") and not over:
                name, often, tip = item["fix"]
                self.label(box, f"Fix first: {name.lower()} (good {often} times). {tip}", 9, DIM,
                           wraplength=px(440)).grid(row=3, column=0, sticky="w", pady=(px(3), 0))
            go = self.button(box, "Again" if over else "Start", lambda k=m: self.start_item(k))
            go.config(bg=ACCENT if item is following else LINE, fg="#0b1016" if item is following else TEXT)
            go.grid(row=2, column=1, rowspan=2, sticky="e", padx=(px(10), 0))
        end = tk.Frame(self.body, bg=BG)
        end.grid(row=len(p["items"]), column=0, columnspan=2, sticky="ew")
        self.button(end, "Another plan", self.another_plan).pack(side="left")
        self.label(end, "It moves to the next one by itself.\nClean means 80 points or more.", 9, DIM).pack(
            side="left", padx=px(12))

    def draw_progress(self):
        px = self.px
        self.clear_body()
        self.body.columnconfigure(0, weight=0)
        self.body.columnconfigure(1, weight=1)
        self.headline.config(fg=TEXT, text="Your average, from your first tries to now.")
        rows = [(m, self.history[m]) for m in MECHANICS if self.history[m]]
        for i, (m, tries) in enumerate(rows):
            start, now = plan.progress(tries)
            self.button(self.body, MECHANICS[m]["name"], lambda k=m: self.show_mechanic(k)).grid(
                row=i, column=0, sticky="ew", pady=px(1))
            self.body.grid_slaves(row=i, column=0)[0].config(anchor="w", pady=px(2), padx=px(8), font=(FONT, 9))
            c = tk.Canvas(self.body, bg=BG, height=px(24), width=px(180), highlightthickness=0)
            c.grid(row=i, column=1, sticky="ew", padx=px(10))
            c.bind("<Configure>", lambda e, c=c, t=tries: self.draw_curve(c, t))
            text = f"{now:.0f}" if start is None else f"{start:.0f} to {now:.0f}"
            self.label(self.body, text, 10, bold=True).grid(row=i, column=2, sticky="e")
            change = 0 if start is None else round(now) - round(start)
            word, color = ("Few tries", DIM) if start is None else (
                (f"Up {change}", COLOR[GREAT]) if change >= 5 else
                (f"Down {-change}", COLOR[MISS]) if change <= -5 else ("Steady", DIM))
            self.label(self.body, word, 9, color, width=9).grid(row=i, column=3, sticky="w", padx=(px(10), 0))
        text = "Dotted line: a new day." if rows else "Your progress shows here once you've played."
        self.label(self.body, text, 9, DIM).grid(row=len(rows), column=0, columnspan=4, sticky="w", pady=(px(8), 0))

    def draw_curve(self, c, tries):
        px, points = self.px, plan.curve(tries)
        c.delete("all")
        w, h = c.winfo_width(), c.winfo_height()
        X = lambda i: px(3) + i * (w - px(6)) / max(1, len(points) - 1)
        Y = lambda v: h - px(3) - v / 100 * (h - px(6))
        c.create_line(0, Y(plan.CLEAN), w, Y(plan.CLEAN), fill="#24473a")
        for i, (v, new_day) in enumerate(points):
            if new_day:
                c.create_line(X(i), 0, X(i), h, fill=DIM, dash=(2, 2))
        if len(points) > 1:
            c.create_line(*(n for i, (v, _) in enumerate(points) for n in (X(i), Y(v))), fill=ACCENT, width=px(2))
        x, y = X(len(points) - 1), Y(points[-1][0])
        c.create_oval(x - px(2), y - px(2), x + px(2), y + px(2), fill=ACCENT, outline="")

    def plan_item(self):
        """The plan's entry for the open mechanic, while working through the plan."""
        if self.following and self.s["plan"]:
            return next((i for i in self.s["plan"]["items"] if i["mechanic"] == self.s["mechanic"]), None)

    def after_try(self):
        """Moves on once there are enough tries, after a moment to read the last result."""
        item = self.plan_item()
        if item and self.moving_on is None and plan.done(self.s["plan"], item, self.history)[0] == plan.TRIES:
            self.moving_on = self.root.after(5000, self.move_on, item)

    def move_on(self, item):
        self.moving_on = None
        if self.plan_item() is not item:  # the player opened something else
            return
        if self.dialog:  # wait until the Buttons window is closed
            self.moving_on = self.root.after(1000, self.move_on, item)
            return
        _, clean = plan.done(self.s["plan"], item, self.history)
        after = plan.next_item(self.s["plan"], self.history)
        said = f"{clean} clean out of {plan.TRIES}. "
        if after:
            name = MECHANICS[after["mechanic"]]["name"]
            self.start_item(after["mechanic"])
            said += f"Next: {name}."
        else:
            self.show_today("plan")
            said += "That was the last one. Done for today."
        if self.s["voice"]:
            self.voice.say(said)

    def show_summary(self):
        """For things graded in the background: how the last 20 went, instead of just the latest."""
        rows = self.history[self.s["mechanic"]][-20:]
        if rows and MECHANICS[self.s["mechanic"]].get("passive"):
            self.show_score(summarise(self.s["mechanic"], [replay.rebuild(row, self.raw) for row in rows]))

    def show_prompt(self):
        text = "Try one in free play."
        if MECHANICS[self.s["mechanic"]]["source"] != "controller":
            text = ("Plugin connected. Try one in free play." if self.plugin_on
                    else "Waiting for the BakkesMod plugin.")
            if self.plugin_on and MECHANICS[self.s["mechanic"]].get("passive"):
                text = "Just play in free play. This is graded in the background."
            if self.plugin_on and self.plugin_old:
                text = "The game is running an old plugin. Restart Rocket League to update it."
        self.headline.config(text=text, fg=TEXT)

    def clear_body(self):
        for child in self.body.winfo_children():
            child.destroy()

    def show_steps(self):
        self.clear_body()
        self.body.columnconfigure(0, weight=0)
        self.body.columnconfigure(1, weight=1)
        m = MECHANICS[self.s["mechanic"]]
        for i, step in enumerate(m["steps"]):
            self.label(self.body, str(i + 1), 11, ACCENT, True).grid(
                row=i, column=0, sticky="nw", padx=(0, self.px(12)), pady=self.px(6))
            self.label(self.body, self.with_buttons(step), 11, wraplength=self.px(500)).grid(
                row=i, column=1, sticky="w", pady=self.px(6))
        needs = requirements(self.s["mechanic"])
        rows = [(str(i), self.with_buttons(step)) for i, step in enumerate(m.get("practise", []), 1)]
        for title, lines in (("What you need", needs), ("Practise in this order", rows)):
            if lines:
                self.show_box(title, lines)

    def with_buttons(self, text):
        """Fills in the player's own buttons, such as L1 for {left}."""
        b = self.s["bindings"]
        return text.format(jump=self.button_name(b["jump"]),
                           left=self.button_name(b["airroll_left"]) if b["airroll_left"] else "air roll left",
                           right=self.button_name(b["airroll_right"]) if b["airroll_right"] else "air roll right")

    def show_box(self, title, lines):
        box = tk.Frame(self.body, bg=PANEL, padx=self.px(12), pady=self.px(8))
        box.grid(row=self.body.grid_size()[1], column=0, columnspan=2, sticky="ew",
                 pady=(self.px(10), 0))
        self.label(box, title, 10, COLOR[GREAT], True).grid(row=0, column=0, columnspan=2, sticky="w")
        for i, (what, need) in enumerate(lines, 1):
            self.label(box, what, 9, DIM).grid(row=i, column=0, sticky="nw", padx=(0, self.px(14)))
            self.label(box, need, 9, wraplength=self.px(360 if len(what) > 1 else 480)).grid(row=i, column=1, sticky="w")

    def show_result(self, r):
        px = self.px
        self.clear_body()
        self.body.columnconfigure(0, weight=1)
        self.body.columnconfigure(1, weight=0)
        size, gap = (9, 1) if len(r.checks) > 10 else (11, px(3))  # flip resets can have a long list
        for i, c in enumerate(r.checks):
            self.label(self.body, c.name, size).grid(row=i, column=0, sticky="w", pady=gap)
            cell = tk.Frame(self.body, bg=BG)
            cell.grid(row=i, column=1, sticky="e")
            self.label(cell, c.value, size, bold=True).pack(side="left")
            self.label(cell, WORD[c.grade], min(size, 10), COLOR[c.grade], True, width=6).pack(
                side="left", padx=(px(10), 0))
            self.label(self.body, c.target, 9, DIM).grid(row=i, column=2, sticky="w", padx=(px(4), 0))
        if r.attempt is None:
            return
        self.timeline = tk.Canvas(self.body, bg=PANEL, height=px(150), highlightthickness=0)
        self.timeline.grid(row=len(r.checks), column=0, columnspan=3, sticky="ew", pady=(px(12), 0))
        self.timeline.bind("<Configure>", lambda e: self.draw_timeline(r))

    def draw_timeline(self, r):
        c, a, px, b = self.timeline, r.attempt, self.px, self.s["bindings"]
        c.delete("all")
        width, left, right = c.winfo_width(), px(70), px(12)
        t0, t1 = a.jump_t - 0.03, a.samples[-1].t
        X = lambda t: left + (t - t0) / (t1 - t0) * (width - left - right)
        top, bottom = px(26), px(86)
        Y = lambda v: (top + bottom) / 2 - v * (bottom - top) / 2
        small = (FONT, 8)

        aerial, targets = r.mechanic == "fastaerial", TARGETS[r.mechanic]
        if aerial:
            z0, z1 = (a.jump_t + targets[k][0] / 1000 for k in ("hold", "gap"))
        else:
            z0, z1 = (a.dodge_t + ms / 1000 for ms in targets["cancel"])
        c.create_rectangle(X(z0), top, X(z1), bottom, fill="#24473a", outline="")
        c.create_text(X(z0), px(13), text="Jump again in here" if aerial else "Cancel in here", fill=COLOR[GREAT], font=small, anchor="w")
        c.create_line(left, Y(0), width - right, Y(0), fill=LINE)
        for text, v in (("forward", 0.85), ("Stick", 0), ("back", -0.85)):
            c.create_text(px(10), Y(v), text=text, fill=TEXT if v == 0 else DIM, font=small, anchor="w")
        points = [p for s in a.samples for p in (X(s.t), Y(max(-1, min(1, s.y))))]
        c.create_line(*points, fill=ACCENT, width=px(2))

        rows = (("Jump", lambda s: b["jump"] in s.buttons, TEXT),
                ("Boost", lambda s: b["boost"] in s.buttons, COLOR[OK]) if aerial else
                ("Air roll", lambda s: _roll_dir(s, b) != 0, "#c08bff"))
        for i, (name, test, color) in enumerate(rows):
            y = px(108 + i * 22)
            c.create_text(px(10), y, text=name, fill=TEXT, font=small, anchor="w")
            c.create_line(left, y, width - right, y, fill=LINE)
            start = None
            for s in a.samples + [None]:
                on = s is not None and test(s)
                if on and start is None:
                    start = s.t
                elif not on and start is not None:
                    end = s.t if s else t1
                    c.create_rectangle(X(start), y - px(5), X(end), y + px(5), fill=color, outline="")
                    start = None

    # --- past tries ----------------------------------------------------------
    def page(self):
        """The index of the first bar shown: the 20 that include the open try."""
        n = len(self.history[self.s["mechanic"]])
        newest = max(0, n - 20)
        return newest if self.view is None or self.view >= newest else self.view // 20 * 20

    def step(self, by):
        if self.today:
            return
        n = len(self.history[self.s["mechanic"]])
        if self.view is not None:
            self.open_try(self.view + by)
        elif by < 0:
            self.open_try(n - 2 if self.last else n - 1)

    def click_bar(self, event):
        self.open_try(self.page() + int(event.x // (self.trend.winfo_width() / 20)))

    def open_try(self, i):
        rows = self.history[self.s["mechanic"]]
        if not 0 <= i < len(rows):
            return
        self.view = i
        self.show_score(replay.rebuild(rows[i], self.raw, self.s["dodge_deadzone"]))
        self.draw_trend()

    def draw_trend(self):
        c, px = self.trend, self.px
        c.delete("all")
        every, first = self.history[self.s["mechanic"]], self.page()
        rows = every[first:first + 20]
        at = self.view if self.view is not None else len(every) - bool(self.last)
        self.older.config(state="normal" if at > 0 else "disabled")
        self.newer.config(state="normal" if self.view is not None and at < len(every) - 1 else "disabled")
        if not rows:
            self.trend_label.config(text="Your last 20 attempts will show here.")
            return
        ten = every[-10:]
        clean = sum(row["score"] >= 80 for row in ten)
        text = f"Clean (80+): {clean} of last {len(ten)}"
        cancels = sorted(row["cancel_ms"] for row in ten if row["cancel_ms"] is not None)
        if cancels:
            text += f"     Typical cancel: {cancels[len(cancels) // 2]} ms"
        if self.s["mechanic"] == "flipreset":
            got = sum(row["checks"]["Flip reset"][1] == GREAT for row in ten)
            text = f"Resets: {got} of last {len(ten)} touches"
        item = self.plan_item()
        if item:
            tries, good = plan.done(self.s["plan"], item, self.history)
            text = f"Today's plan: {tries} of {plan.TRIES}, {good} clean" + (f" (go for {item['aim']})" if item["aim"] else "")
        if self.view is not None:
            when = time.strftime("%d.%m. %H:%M", time.localtime(every[self.view]["time"]))
            text = f"Try {self.view + 1} of {len(every)}, {when}"
        self.trend_label.config(text=text)
        h, step = px(44), c.winfo_width() / 20
        for i, row in enumerate(rows):
            v = row["score"]
            color = COLOR[GREAT if v >= 80 else OK if v >= 50 else MISS]
            c.create_rectangle(i * step, h - max(px(3), h * v / 100), (i + 1) * step - px(4), h,
                               fill=color, outline="")
            if first + i == self.view:
                c.create_rectangle(i * step + 1, 1, (i + 1) * step - px(4), h - 1, outline=TEXT, width=px(2))

    # --- events --------------------------------------------------------------
    def tick(self):
        while not self.events.empty():
            kind, value = self.events.get()
            if kind == "press":
                self.pressed_at = time.monotonic()
            if kind == "pad":
                self.pad_name = value
                self.pad_label.config(text=value if value else "No controller",
                                      fg=DIM if value else COLOR[MISS])
            elif kind == "press" and self.rebinding:
                self.finish_rebind(value)
            elif kind == "attempt" and not self.dialog:
                self.on_attempt(value)
            elif kind == "plugin":
                self.on_plugin(value)
            elif kind == "release":
                self.release = value
                self.show_update()
            elif kind in ("updated", "changed"):
                (self.on_updated if kind == "updated" else self.on_changed)(value)
                if self.restart:
                    return  # the window is gone
        if self.plugin_on and time.monotonic() - self.plugin_seen > 5:
            self.set_plugin(False)
        self.root.after(15, self.tick)

    def on_attempt(self, attempt):
        mechanic = self.s["mechanic"]
        if self.today or MECHANICS[mechanic]["source"] != "controller":
            return
        r = grade(mechanic, attempt, self.s["bindings"], self.s["dodge_deadzone"],
                  self.s["roll_side"])
        if not r.counted:
            # Leave the last graded attempt on screen; just say why this one was skipped.
            if self.last is None and self.view is None:
                self.headline.config(text=r.headline, fg=DIM)
            return
        self.record(r)

    def send_guides(self):
        """Tells the plugin what to draw in the game for the open mechanic."""
        if self.plugin_address:
            on, mechanic = self.s["ring"] and not self.today, self.s["mechanic"]
            # Plugins before 10 take any message they don't know as "hide the ring".
            texts = [ring_message(mechanic) if on else "ring off"]
            if self.plugin_v >= 9:
                texts.append("list " if self.today else list_message(mechanic))
            if self.plugin_v >= 10:
                texts.append(guide_message(mechanic) if on else "guide off")
            try:
                for text in texts:
                    self.plugin_sock.sendto(text.encode(), self.plugin_address)
            except OSError:
                pass

    def set_plugin(self, on):
        self.plugin_on = on
        if self.today:
            return
        m = MECHANICS[self.s["mechanic"]]
        if m["source"] != "controller" and self.last is None and self.view is None:
            if not (m.get("passive") and self.history[self.s["mechanic"]]):  # leave the summary up
                self.show_prompt()

    def on_plugin(self, e):
        self.plugin_seen = time.monotonic()
        if e["type"] == "hello":
            self.plugin_v = e.get("v", 0)
            old = self.plugin_v < PLUGIN_VERSION
            if old != self.plugin_old or not self.plugin_on:
                self.plugin_old = old
                self.set_plugin(True)
            self.send_guides()
        if e["type"] == "frame":
            self.on_frame(P(*e["point"]))
            return
        if e["type"] not in ("hello", "flight"):
            self.raw.append({"time": round(time.time()), "source": "plugin", "event": e})
            append(RAW, self.raw[-1])
        mechanic = self.s["mechanic"]
        if self.today:
            return
        if e["type"] == "flight" and MECHANICS[mechanic]["source"] == "flight" and not self.dialog:
            r = grade_flight(mechanic, e["points"])
            if r.counted:
                self.record(r)
                self.raw.append({"time": self.history[mechanic][-1]["time"], "source": "plugin", "event": e})
                append(RAW, self.raw[-1])
            elif self.last is None and self.view is None:
                self.headline.config(text=r.headline, fg=DIM)
            return
        if mechanic != "flipreset" or self.dialog:
            return
        if e["type"] == "touch":
            self.record(grade_flipreset(e))
        elif self.last is not None and self.view is None and e["type"] == "used":
            self.headline.config(text=f"{self.last.headline}\nFlipped {e['seconds']:.1f} s after the reset.")
        elif self.last is not None and e["type"] == "follow":
            tip, checks = advise_follow(e)
            self.last = self.last._replace(headline=tip, checks=self.last.checks + checks)
            if self.view is None:  # don't replace a past try the player has opened
                self.show_score(self.last)
            if self.s["voice"]:
                self.voice.say(tip)

    def on_frame(self, point):
        """One moment of play. Background mechanics count on every tab, the rest only on their own."""
        for mechanic, measured in self.watcher.feed(point):
            is_open = mechanic == self.s["mechanic"] and not self.today
            if MECHANICS[mechanic].get("passive"):
                self.save_result(grade_measured(mechanic, measured), measured)
                if is_open and self.view is None:
                    self.show_summary()
                    self.draw_trend()
                if is_open:
                    self.after_try()
            elif is_open and not self.dialog:
                self.record(grade_measured(mechanic, measured), measured)

    def save_result(self, r, measured=None):
        row = {"time": round(time.time()), "mechanic": r.mechanic, "score": r.score,
               "cancel_ms": r.cancel_ms, "checks": {c.name: [c.value, c.grade] for c in r.checks}}
        if measured:
            row["measured"] = measured
        self.history[r.mechanic].append(row)
        append(HISTORY, row)
        return row

    def record(self, r, measured=None):
        mechanic = r.mechanic
        self.last = r
        row = self.save_result(r, measured)
        if r.attempt is not None:
            self.raw.append({"time": row["time"], "source": "controller", "mechanic": mechanic,
                             "bindings": dict(self.s["bindings"]), "roll_side": self.s["roll_side"],
                             "inputs": compact_inputs(r.attempt)})
            append(RAW, self.raw[-1])
        self.view = None
        level = self.show_score(r)
        self.draw_trend()
        self.after_try()
        if self.s["sound"]:
            tone = {GREAT: 1040, OK: 660, MISS: 330}[level]
            threading.Thread(target=winsound.Beep, args=(tone, 110), daemon=True).start()
        if self.s["voice"]:
            self.voice.say(r.headline.replace(" ms", " milliseconds"))

    def show_score(self, r):
        level = GREAT if r.score >= 80 else OK if r.score >= 50 else MISS
        self.score.config(text=str(r.score), fg=COLOR[level])
        self.score.pack(side="left", padx=(0, self.px(14)), before=self.headline)
        self.headline.config(text=r.headline, fg=TEXT)
        self.show_result(r)
        return level

    # --- button settings -----------------------------------------------------
    def button_name(self, key):
        names = pads.XBOX_NAMES if (self.pad_name or "").startswith("Xbox") else pads.PS_NAMES
        return names.get(key, "Not set")

    def open_bindings(self):
        if self.dialog:
            self.dialog.lift()
            return
        px = self.px
        d = self.dialog = tk.Toplevel(self.root, bg=BG, padx=px(18), pady=px(16))
        d.title("Buttons")
        d.transient(self.root)
        d.attributes("-topmost", self.s["on_top"])
        d.geometry(f"+{self.root.winfo_x() + px(30)}+{self.root.winfo_y() + px(90)}")
        d.protocol("WM_DELETE_WINDOW", self.close_bindings)
        self.label(d, "Match these to your Rocket League controls.\nClick one, then press the button "
                      "on your controller.", 10, DIM).grid(row=0, column=0, columnspan=3, sticky="w",
                                                          pady=(0, px(10)))
        self.bind_buttons = {}
        for i, (key, name) in enumerate(ACTIONS, 1):
            self.label(d, name, 11).grid(row=i, column=0, sticky="w", pady=px(4))
            b = self.button(d, "", lambda k=key: self.start_rebind(k))
            b.config(width=16)
            b.grid(row=i, column=1, padx=px(10))
            self.bind_buttons[key] = b
            if key.startswith("airroll"):
                self.button(d, "Clear", lambda k=key: self.set_binding(k, None)).grid(row=i, column=2)
        self.label(d, "Open with the game", 11).grid(row=8, column=0, sticky="w", pady=(px(12), 0))
        self.auto_button = self.button(d, "", self.toggle_auto_open)
        self.auto_button.config(width=16)
        self.auto_button.grid(row=8, column=1, padx=px(10), pady=(px(12), 0))
        self.update_toggle = self.button(d, "", self.toggle_check_updates)
        self.update_toggle.config(width=16)
        if not update.is_checkout(HERE):
            self.label(d, "Check for updates", 11).grid(row=9, column=0, sticky="w", pady=px(4))
            self.update_toggle.grid(row=9, column=1, padx=px(10), pady=px(4))
        self.button(d, "Done", self.close_bindings).grid(row=10, column=0, sticky="w", pady=(px(12), 0))
        self.paint_bindings()

    def toggle_auto_open(self):
        self.s["auto_open"] = not self.s["auto_open"]
        save_auto_open(self.s["auto_open"])
        self.paint_bindings()
        self.save()

    def toggle_check_updates(self):
        self.s["check_updates"] = not self.s["check_updates"]
        if self.s["check_updates"]:
            self.look_for_update()
        self.paint_bindings()
        self.save()

    def paint_bindings(self):
        self.update_toggle.config(text="On" if self.s["check_updates"] else "Off")
        self.auto_button.config(text="On" if self.s["auto_open"] else "Off")
        for key, b in self.bind_buttons.items():
            waiting = key == self.rebinding
            b.config(text="Press a button" if waiting else self.button_name(self.s["bindings"][key]),
                     fg=ACCENT if waiting else TEXT)

    def start_rebind(self, key):
        self.rebinding = key
        self.paint_bindings()

    def finish_rebind(self, name):
        self.set_binding(self.rebinding, name)

    def set_binding(self, key, name):
        self.s["bindings"][key] = name
        self.rebinding = None
        self.paint_bindings()
        self.save()

    def close_bindings(self):
        self.rebinding = None
        self.dialog.destroy()
        self.dialog = None

    def close(self):
        self.voice.close()
        self.root.destroy()


def main():
    if "--check" in sys.argv:  # update.works() asks whether this version loads
        return
    before = json.loads(sys.argv[2]) if sys.argv[1:2] == ["--restarted"] else None
    if already_open(wait=10 if before else 0):
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except OSError:
        pass
    root = tk.Tk()
    app = App(root)
    save_auto_open(app.s["auto_open"])
    if before:
        app.carry_on(before)
    root.mainloop()
    if app.restart:
        subprocess.Popen([sys.executable, str(HERE / "coach.pyw"), "--restarted", json.dumps(app.restart)], cwd=HERE)


if __name__ == "__main__":
    main()
