# -*- coding: utf-8 -*-
"""Small always-on-top Parking AI companion with a local voice-command button."""

import tkinter as tk


class ParkingPetOverlay:
    WIDTH = 150
    HEIGHT = 174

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
        self.window.configure(bg="#0b1424")
        self.canvas = tk.Canvas(self.window, width=self.WIDTH, height=self.HEIGHT,
                                bg="#0b1424", highlightthickness=1,
                                highlightbackground="#263b5d")
        self.canvas.pack(fill="both", expand=True)
        self._draw_pet()
        self.status_id = self.canvas.create_text(
            self.WIDTH // 2, 130, text="آماده", fill="#b8c8e2",
            font=("Segoe UI", 8), anchor="center")
        self.voice_button = tk.Button(
            self.window, text="🎙 فرمان صوتی", command=self.on_voice,
            font=("Segoe UI", 8, "bold"), bg="#256fc0", fg="white",
            activebackground="#3488e6", activeforeground="white",
            relief="flat", bd=0, padx=5, pady=2, takefocus=0)
        self.canvas.create_window(self.WIDTH // 2, 151, window=self.voice_button,
                                  width=118, height=25)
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
        c.create_oval(39, 105, 111, 119, fill="#080d18", outline="")
        c.create_oval(46, 83, 104, 119, fill="#397be7", outline="#79a9ff", width=2)
        c.create_oval(39, 38, 111, 99, fill="#397be7", outline="#79a9ff", width=2)
        c.create_polygon(48, 48, 44, 25, 63, 38, fill="#397be7", outline="#79a9ff", width=2)
        c.create_polygon(87, 38, 106, 25, 102, 49, fill="#397be7", outline="#79a9ff", width=2)
        c.create_oval(54, 60, 67, 74, fill="#9ef8ff", outline="")
        c.create_oval(83, 60, 96, 74, fill="#9ef8ff", outline="")
        self._eyes = [c.create_oval(58, 64, 63, 70, fill="#13213c", outline=""),
                      c.create_oval(87, 64, 92, 70, fill="#13213c", outline="")]
        c.create_arc(65, 70, 85, 87, start=205, extent=130, style="arc",
                     outline="#d7faff", width=2)
        c.create_rectangle(57, 91, 93, 108, fill="#2059a8", outline="#91b8ff", width=1)
        c.create_oval(69, 95, 81, 107, fill="#8ff4ff", outline="")
        c.create_oval(44, 112, 65, 125, fill="#397be7", outline="#79a9ff", width=1)
        c.create_oval(85, 112, 106, 125, fill="#397be7", outline="#79a9ff", width=1)
        c.create_text(self.WIDTH // 2, 14, text="PARKI", fill="#dceaff",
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