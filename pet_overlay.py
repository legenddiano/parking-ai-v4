# -*- coding: utf-8 -*-
"""Small always-on-top Parking AI companion with a local voice-command button."""

import tkinter as tk


class ParkingPetOverlay:
    WIDTH = 158
    HEIGHT = 182

    def __init__(self, master, on_voice):
        self.master = master
        self.on_voice = on_voice
        self.window = tk.Toplevel(master)
        self.window.title("Parking AI Pet")
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        try:
            self.window.attributes("-alpha", 0.97)
        except tk.TclError:
            pass
        self.window.configure(bg="#0c131d")
        self.canvas = tk.Canvas(self.window, width=self.WIDTH, height=self.HEIGHT,
                                bg="#0c131d", highlightthickness=1,
                                highlightbackground="#203848")
        self.canvas.pack(fill="both", expand=True)
        self._draw_pet()
        self.status_id = self.canvas.create_text(
            self.WIDTH // 2, 135, text="آماده", fill="#8fa5b8",
            font=("Segoe UI", 8), anchor="center")
        self.voice_button = tk.Button(
            self.window, text="🎙 فرمان صوتی", command=self.on_voice,
            font=("Segoe UI", 8, "bold"), bg="#27d8f2", fg="#061117",
            activebackground="#61eaff", activeforeground="#061117",
            relief="flat", bd=0, padx=5, pady=2, takefocus=0)
        self.canvas.create_window(self.WIDTH // 2, 158, window=self.voice_button,
                                  width=126, height=27)
        sw, sh = self.window.winfo_screenwidth(), self.window.winfo_screenheight()
        self.window.geometry(f"{self.WIDTH}x{self.HEIGHT}+{max(8, sw-self.WIDTH-24)}+{max(8, sh-self.HEIGHT-72)}")
        self._drag_offset = None
        self.canvas.bind("<ButtonPress-1>", self._drag_start)
        self.canvas.bind("<B1-Motion>", self._drag_move)
        self._eyes = []
        self._schedule_blink(4500)
        self.set_status("آماده", ready=True)

    def _draw_pet(self):
        c = self.canvas
        center = self.WIDTH // 2
        c.create_oval(24, 25, 134, 132, outline="#173447", width=2)
        c.create_oval(43, 111, 115, 126, fill="#080d18", outline="")
        c.create_line(center, 35, center, 25, fill="#27d8f2", width=3)
        c.create_oval(center - 5, 18, center + 5, 28, fill="#48e3c4", outline="#a3fff0")
        c.create_oval(42, 82, 116, 122, fill="#146b85", outline="#27d8f2", width=2)
        c.create_oval(36, 57, 48, 74, fill="#10516a", outline="#27d8f2", width=1)
        c.create_oval(110, 57, 122, 74, fill="#10516a", outline="#27d8f2", width=1)
        c.create_oval(41, 34, 117, 101, fill="#146b85", outline="#27d8f2", width=2)
        c.create_oval(57, 56, 71, 72, fill="#48e3c4", outline="")
        c.create_oval(87, 56, 101, 72, fill="#48e3c4", outline="")
        self._eyes = [c.create_oval(62, 61, 67, 67, fill="#13213c", outline=""),
                      c.create_oval(92, 61, 97, 67, fill="#13213c", outline="")]
        c.create_arc(68, 67, 90, 86, start=205, extent=130, style="arc",
                     outline="#e0fff9", width=2)
        c.create_polygon(63, 91, 95, 91, 101, 97, 101, 106, 95, 112, 63, 112,
                         57, 106, 57, 97, smooth=True, fill="#0d4057",
                         outline="#4de5f5", width=1)
        c.create_oval(73, 95, 85, 107, fill="#48e3c4", outline="")
        c.create_oval(39, 111, 63, 127, fill="#146b85", outline="#27d8f2", width=1)
        c.create_oval(95, 111, 119, 127, fill="#146b85", outline="#27d8f2", width=1)
        c.create_text(center, 12, text="PARKI", fill="#eaf7ff",
                      font=("Segoe UI", 8, "bold"))

    def _schedule_blink(self, delay):
        try:
            self.window.after(delay, self._blink)
        except tk.TclError:
            pass

    def _blink(self):
        try:
            for eye in self._eyes:
                self.canvas.itemconfigure(eye, state="hidden")
            self.window.after(120, self._open_eyes)
        except tk.TclError:
            pass

    def _open_eyes(self):
        try:
            for eye in self._eyes:
                self.canvas.itemconfigure(eye, state="normal")
            self._schedule_blink(4500)
        except tk.TclError:
            pass
    def _drag_start(self, event):
        self._drag_offset = (event.x_root - self.window.winfo_x(),
                             event.y_root - self.window.winfo_y())

    def _drag_move(self, event):
        if not self._drag_offset:
            return
        x = event.x_root - self._drag_offset[0]
        y = event.y_root - self._drag_offset[1]
        sw, sh = self.window.winfo_screenwidth(), self.window.winfo_screenheight()
        x = min(max(0, x), max(0, sw - self.WIDTH))
        y = min(max(0, y), max(0, sh - self.HEIGHT))
        self.window.geometry(f"+{x}+{y}")

    def set_status(self, text, ready=False):
        try:
            self.canvas.itemconfigure(self.status_id, text=str(text)[:24])
            self.voice_button.configure(state="normal" if ready else "disabled")
        except tk.TclError:
            pass

    def set_topmost(self, enabled):
        try:
            self.window.attributes("-topmost", bool(enabled))
        except tk.TclError:
            pass

    def destroy(self):
        try:
            self.window.destroy()
        except tk.TclError:
            pass
