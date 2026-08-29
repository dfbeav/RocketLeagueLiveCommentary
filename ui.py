"""Tkinter control panel for Rocket League Live Commentary."""

import asyncio
import queue
import threading
import tkinter as tk
from tkinter import ttk

import config
import state


class CommentaryUI:
    """A small, thread-safe dashboard for the event listener."""

    BACKGROUND = "#000000"
    SURFACE = "#161616"
    TEXT = "#ffffff"
    MUTED_TEXT = "#b8b8b8"
    BLUE = "#1976d2"
    ORANGE = "#f57c00"

    def __init__(self, run_commentary):
        self.run_commentary = run_commentary
        self.loop: asyncio.AbstractEventLoop | None = None
        self.task = None
        self.status_updates: queue.SimpleQueue[str] = queue.SimpleQueue()

        self.root = tk.Tk()
        self.root.title("Rocket League Live Commentary")
        self.root.geometry("520x500")
        self.root.minsize(460, 460)
        self.root.configure(background=self.BACKGROUND)
        self.root.protocol("WM_DELETE_WINDOW", self.close)

        self.score_0 = tk.StringVar(value="0")
        self.score_1 = tk.StringVar(value="0")
        self.team_0 = tk.StringVar(value="BLUE")
        self.team_1 = tk.StringVar(value="ORANGE")
        self.clock_text = tk.StringVar(value="05:00")
        self.status_text = tk.StringVar(value="Starting event listener…")
        self.voice_1 = tk.StringVar(value=config.ELEVENLABS_VOICE_ID_1)
        self.voice_2 = tk.StringVar(value=config.ELEVENLABS_VOICE_ID_2)
        self.announcer_1 = tk.BooleanVar(value=config.ENABLE_ANNOUNCER_1)
        self.announcer_2 = tk.BooleanVar(value=config.ENABLE_ANNOUNCER_2)

        self._set_theme()
        self._build()
        self._start_listener()
        self.refresh()

    def _set_theme(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(".", background=self.BACKGROUND, foreground=self.TEXT, font=("Segoe UI", 10))
        style.configure("TFrame", background=self.BACKGROUND)
        style.configure("TLabel", background=self.BACKGROUND, foreground=self.TEXT)
        style.configure("TLabelFrame", background=self.BACKGROUND, foreground=self.TEXT, bordercolor="#505050")
        style.configure("TLabelFrame.Label", background=self.BACKGROUND, foreground=self.TEXT, font=("Segoe UI", 10, "bold"))
        style.configure("TCheckbutton", background=self.SURFACE, foreground=self.TEXT)
        style.map("TCheckbutton", background=[("active", self.SURFACE)], foreground=[("active", self.TEXT)])
        style.configure("TEntry", fieldbackground="#2a2a2a", foreground=self.TEXT, insertcolor=self.TEXT)
        style.configure("TButton", background=self.TEXT, foreground=self.BACKGROUND, padding=(12, 7), font=("Segoe UI", 10, "bold"))
        style.map("TButton", background=[("active", "#d8d8d8")], foreground=[("active", self.BACKGROUND)])

    def _score_card(self, parent, column, team, score, color):
        card = tk.Frame(parent, background=color, padx=22, pady=14)
        card.grid(row=0, column=column, sticky="nsew", padx=6)
        tk.Label(card, textvariable=team, background=color, foreground=self.TEXT,
                 font=("Segoe UI", 10, "bold"), wraplength=180).pack()
        tk.Label(card, textvariable=score, background=color, foreground=self.TEXT,
                 font=("Segoe UI", 44, "bold")).pack()

    def _build(self):
        frame = ttk.Frame(self.root, padding=24)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(0, weight=1)

        ttk.Label(frame, text="LIVE SCORE", font=("Segoe UI", 11, "bold")).grid(row=0, column=0, pady=(0, 10))
        scoreboard = tk.Frame(frame, background=self.BACKGROUND)
        scoreboard.grid(row=1, column=0, sticky="ew")
        scoreboard.columnconfigure(0, weight=1, uniform="score")
        scoreboard.columnconfigure(1, weight=1, uniform="score")
        self._score_card(scoreboard, 0, self.team_0, self.score_0, self.BLUE)
        self._score_card(scoreboard, 1, self.team_1, self.score_1, self.ORANGE)
        ttk.Label(frame, textvariable=self.clock_text, font=("Segoe UI", 16, "bold")).grid(row=2, column=0, pady=(10, 18))

        settings = ttk.LabelFrame(frame, text="Commentary settings", padding=14)
        settings.grid(row=3, column=0, sticky="ew")
        settings.columnconfigure(1, weight=1)

        ttk.Checkbutton(settings, text="Enable play-by-play announcer", variable=self.announcer_1,
                        command=self.apply_settings).grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(settings, text="Voice ID").grid(row=1, column=0, sticky="w", pady=(6, 0))
        ttk.Entry(settings, textvariable=self.voice_1).grid(row=1, column=1, sticky="ew", padx=(12, 0), pady=(6, 0))

        ttk.Checkbutton(settings, text="Enable color announcer", variable=self.announcer_2,
                        command=self.apply_settings).grid(row=2, column=0, columnspan=2, sticky="w", pady=(10, 0))
        ttk.Label(settings, text="Voice ID").grid(row=3, column=0, sticky="w", pady=(6, 0))
        ttk.Entry(settings, textvariable=self.voice_2).grid(row=3, column=1, sticky="ew", padx=(12, 0), pady=(6, 0))

        ttk.Button(frame, text="Apply voice settings", command=self.apply_settings).grid(row=4, column=0, pady=(14, 6))
        ttk.Label(frame, textvariable=self.status_text, foreground=self.MUTED_TEXT).grid(row=5, column=0)

    def _start_listener(self):
        def worker():
            self.loop = asyncio.new_event_loop()
            asyncio.set_event_loop(self.loop)
            self.task = self.loop.create_task(self.run_commentary(self.set_status))
            try:
                self.loop.run_until_complete(self.task)
            except asyncio.CancelledError:
                pass
            finally:
                self.loop.close()

        threading.Thread(target=worker, daemon=True, name="commentary-listener").start()

    def apply_settings(self):
        config.ENABLE_ANNOUNCER_1 = self.announcer_1.get()
        config.ENABLE_ANNOUNCER_2 = self.announcer_2.get()
        config.ELEVENLABS_VOICE_ID_1 = self.voice_1.get().strip()
        config.ELEVENLABS_VOICE_ID_2 = self.voice_2.get().strip()
        self.status_text.set("Settings applied")

    def set_status(self, status: str):
        """Receive listener status updates without touching Tk from its thread."""
        self.status_updates.put(status)

    def refresh(self):
        while not self.status_updates.empty():
            self.status_text.set(self.status_updates.get())
        self.score_0.set(str(state.SCORE_TEAM_0))
        self.score_1.set(str(state.SCORE_TEAM_1))
        self.team_0.set(state.TEAM_0 or "BLUE")
        self.team_1.set(state.TEAM_1 or "ORANGE")
        minutes, seconds = divmod(max(0, int(state.GAME_CLOCK)), 60)
        suffix = "  •  Overtime" if state.IS_OVERTIME else ""
        self.clock_text.set(f"{minutes}:{seconds:02d}{suffix}")
        self.root.after(250, self.refresh)

    def close(self):
        if self.loop and self.task:
            self.loop.call_soon_threadsafe(self.task.cancel)
        self.root.destroy()

    def run(self):
        self.root.mainloop()
