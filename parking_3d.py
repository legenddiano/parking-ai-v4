# -*- coding: utf-8 -*-
"""Lightweight SolidWorks assembly viewer for the AI Parking Tkinter UI."""
from __future__ import annotations

import math
import struct
from pathlib import Path
import tkinter as tk

try:
    from PIL import Image, ImageDraw, ImageTk
except Exception:
    Image = ImageDraw = ImageTk = None


class Parking3DView(tk.Frame):
    """Rotatable painter's-projection viewer with live, non-spatial sensor cards."""

    MATERIALS = (
        ("shet metal tabageh1", "#3e5275"),
        ("shet metal tabageh", "#4c5e7c"),
        ("ramp shet", "#e8a04b"),
        ("ramp 1", "#e69b48"),
        ("dorr", "#70819a"),
        ("pati", "#4682c3"),
        ("soton", "#4baf93"),
        ("ston", "#6f9db7"),
        ("tabage", "#506e91"),
    )

    def __init__(self, parent, mesh_dir, colors):
        super().__init__(parent, bg=colors["panel"])
        self.colors = colors
        self.mesh_dir = Path(mesh_dir)
        self.yaw = math.radians(45)
        self.pitch = math.radians(34)
        self.zoom = 1.0
        self._drag = None
        self._photo = None
        self._image_item = None
        self._redraw_job = None
        self._sensor_values = None
        self._live_sensor_values = None
        self._demo_active = False
        self._demo_job = None
        self._demo_frame = 0
        self._demo_scene_index = -1
        self._triangles = []
        self._center = (0.0, 0.0, 0.0)
        self._load_meshes()

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        top = tk.Frame(self, bg=colors["panel"])
        top.grid(row=0, column=0, columnspan=2, sticky="ew", padx=16, pady=(13, 7))
        tk.Label(top, text="مدل واقعی اسمبلی Assem2", bg=colors["panel"], fg=colors["text"],
                 font=("Segoe UI", 14, "bold")).pack(side="left")
        tk.Label(top, text="SolidWorks • drag برای چرخش • چرخ ماوس برای بزرگ‌نمایی",
                 bg=colors["panel"], fg=colors["muted"], font=("Segoe UI", 9)).pack(side="left", padx=18)
        self.demo_badge = tk.Label(top, text="", bg=colors["panel"], fg=colors["yellow"],
                                   font=("Segoe UI", 9, "bold"))
        self.demo_badge.pack(side="left", padx=8)
        self.demo_btn = tk.Button(top, text="▶ حالت ارائه", command=self.toggle_demo, bg=colors["blue"],
                                  fg="#ffffff", activebackground=colors["border"],
                                  activeforeground=colors["text"], relief="flat", bd=0,
                                  cursor="hand2", font=("Segoe UI", 9, "bold"), padx=12, pady=6)
        self.demo_btn.pack(side="right", padx=(6, 0))
        tk.Button(top, text="نمای ایزومتریک", command=self.reset_view, bg=colors["card"],
                  fg=colors["text"], activebackground=colors["border"], activeforeground=colors["text"],
                  relief="flat", bd=0, cursor="hand2", font=("Segoe UI", 9, "bold"),
                  padx=12, pady=6).pack(side="right")

        self.canvas = tk.Canvas(self, bg=colors["bg"], highlightthickness=0)
        self.canvas.grid(row=1, column=0, sticky="nsew", padx=(14, 6), pady=(0, 12))
        self.canvas.bind("<Configure>", self._queue_redraw)
        self.canvas.bind("<ButtonPress-1>", self._start_drag)
        self.canvas.bind("<B1-Motion>", self._drag_view)
        self.canvas.bind("<MouseWheel>", self._wheel)
        self.canvas.bind("<Button-4>", lambda _e: self._set_zoom(self.zoom * 1.1))
        self.canvas.bind("<Button-5>", lambda _e: self._set_zoom(self.zoom / 1.1))
        self.canvas.bind("<KeyPress-r>", lambda _e: self.reset_view())
        self.canvas.bind("<Enter>", lambda _e: self.canvas.focus_set())

        self._build_sensor_panel(colors)
        self.set_sensors(None)
        self._draw_mesh()

    def _load_meshes(self):
        if not self.mesh_dir.exists():
            return
        all_vertices = []
        for path in sorted(self.mesh_dir.glob("*.stl")):
            try:
                data = path.read_bytes()
                if len(data) < 84:
                    continue
                count = struct.unpack_from("<I", data, 80)[0]
                if count > (len(data) - 84) // 50 or count == 0:
                    continue
                low_name = path.stem.lower()
                color = next((value for key, value in self.MATERIALS if low_name.startswith(key)), "#788ba7")
                offset = 84
                for _ in range(count):
                    raw = struct.unpack_from("<12fH", data, offset)
                    normal = raw[:3]
                    points = (raw[3:6], raw[6:9], raw[9:12])
                    self._triangles.append((points, self._shade(color, normal)))
                    all_vertices.extend(points)
                    offset += 50
            except (OSError, struct.error, ValueError):
                continue
        if all_vertices:
            self._center = tuple(
                (min(point[i] for point in all_vertices) + max(point[i] for point in all_vertices)) / 2
                for i in range(3)
            )
            self._triangles = [
                (tuple(tuple(point[i] - self._center[i] for i in range(3)) for point in points), color)
                for points, color in self._triangles
            ]

    def _build_sensor_panel(self, colors):
        panel = tk.Frame(self, bg=colors["panel"], width=220)
        panel.grid(row=1, column=1, sticky="ns", padx=(6, 14), pady=(0, 12))
        panel.grid_propagate(False)
        tk.Label(panel, text="وضعیت سنسورها", bg=colors["panel"], fg=colors["text"],
                 font=("Segoe UI", 11, "bold")).pack(anchor="w", padx=12, pady=(12, 2))
        self.sensor_source_label = tk.Label(panel, text="مستقیم از دادهٔ Arduino", bg=colors["panel"],
                                            fg=colors["muted"], font=("Segoe UI", 8))
        self.sensor_source_label.pack(anchor="w", padx=12, pady=(0, 8))
        self._sensor_rows = []
        for index in range(6):
            row = tk.Frame(panel, bg=colors["card"], highlightthickness=1,
                           highlightbackground=colors["border"])
            row.pack(fill="x", padx=8, pady=4)
            light = tk.Canvas(row, width=18, height=18, bg=colors["card"], highlightthickness=0)
            light.pack(side="left", padx=(9, 5), pady=8)
            light_id = light.create_oval(3, 3, 15, 15, fill=colors["muted"], outline="")
            tk.Label(row, text=f"P{index + 1}", bg=colors["card"], fg=colors["text"],
                     font=("Segoe UI", 10, "bold")).pack(side="left", padx=5)
            state = tk.Label(row, text="نامشخص", bg=colors["card"], fg=colors["muted"],
                             font=("Segoe UI", 9))
            state.pack(side="right", padx=9)
            self._sensor_rows.append((light, light_id, state))
        tk.Label(panel, text="سبز: خالی     قرمز: پر\nخاکستری: داده نداریم",
                 bg=colors["panel"], fg=colors["muted"], justify="left",
                 font=("Segoe UI", 8)).pack(anchor="w", padx=12, pady=(8, 4))
        tk.Label(panel, text="جای فیزیکی هر سنسور در اسمبلی هنوز نام‌گذاری نشده؛ این فهرست وضعیت واقعی را نشان می‌دهد.",
                 bg=colors["panel"], fg=colors["muted"], justify="left", wraplength=190,
                 font=("Segoe UI", 8)).pack(anchor="w", padx=12, pady=(4, 12))

    def set_sensors(self, sensors):
        values = tuple(sensors) if sensors else None
        self._live_sensor_values = values
        if not self._demo_active:
            self._show_sensor_values(values)

    def _show_sensor_values(self, values):
        if values == self._sensor_values:
            return
        self._sensor_values = values
        for index, (light, light_id, state) in enumerate(self._sensor_rows):
            value = values[index] if values is not None and index < len(values) else None
            if value == 1:
                color, label = self.colors["green"], "خالی"
            elif value == 0:
                color, label = self.colors["red"], "پر"
            else:
                color, label = self.colors["muted"], "نامشخص"
            light.itemconfigure(light_id, fill=color)
            state.configure(text=label, fg=color)

    def toggle_demo(self):
        self._demo_active = not self._demo_active
        if self._demo_active:
            self.demo_btn.configure(text="⏹ پایان ارائه", bg=self.colors["red"])
            self.demo_badge.configure(text="● حالت ارائه: شبیه‌سازی")
            self.sensor_source_label.configure(text="دادهٔ نمونه؛ فقط برای ارائه")
            self._demo_frame = 0
            self._demo_scene_index = -1
            self._demo_step()
            return
        if self._demo_job is not None:
            try:
                self.after_cancel(self._demo_job)
            except tk.TclError:
                pass
            self._demo_job = None
        self.demo_btn.configure(text="▶ حالت ارائه", bg=self.colors["blue"])
        self.demo_badge.configure(text="")
        self.sensor_source_label.configure(text="مستقیم از دادهٔ Arduino")
        self.yaw = math.radians(45)
        self.pitch = math.radians(34)
        self.zoom = 1.0
        self._show_sensor_values(self._live_sensor_values)
        self._queue_redraw()

    def _demo_step(self):
        if not self._demo_active:
            return
        scenarios = (
            (1, 1, 1, 1, 1, 1),
            (1, 0, 1, 1, 0, 1),
            (0, 0, 1, 0, 1, 1),
            (0, 0, 0, 0, 0, 0),
        )
        if self._demo_frame % 18 == 0:
            self._demo_scene_index = (self._demo_scene_index + 1) % len(scenarios)
            self._show_sensor_values(scenarios[self._demo_scene_index])
        self._demo_frame += 1
        self.yaw += 0.012
        self._queue_redraw()
        self._demo_job = self.after(140, self._demo_step)
    def _start_drag(self, event):
        self._drag = (event.x, event.y, self.yaw, self.pitch)

    def _drag_view(self, event):
        if self._drag is None:
            return
        x, y, yaw, pitch = self._drag
        self.yaw = yaw + (event.x - x) * 0.009
        self.pitch = max(math.radians(8), min(math.radians(78), pitch + (event.y - y) * 0.008))
        self._queue_redraw()

    def _wheel(self, event):
        self._set_zoom(self.zoom * (1.12 if event.delta > 0 else 1 / 1.12))

    def _set_zoom(self, value):
        self.zoom = max(0.45, min(3.0, value))
        self._queue_redraw()

    def reset_view(self):
        self.yaw = math.radians(45)
        self.pitch = math.radians(34)
        self.zoom = 1.0
        self._queue_redraw()

    def _queue_redraw(self, _event=None):
        if self._redraw_job is not None:
            try:
                self.after_cancel(self._redraw_job)
            except tk.TclError:
                pass
        self._redraw_job = self.after(70, self._draw_mesh)

    def _project(self, point):
        x, y, z = point
        cy, sy = math.cos(self.yaw), math.sin(self.yaw)
        cp, sp = math.cos(self.pitch), math.sin(self.pitch)
        xr = x * cy - z * sy
        zr = x * sy + z * cy
        vertical = y * cp - zr * sp
        depth = y * sp + zr * cp
        return xr, -vertical, depth

    @staticmethod
    def _shade(color, normal):
        try:
            red, green, blue = (int(color[i:i + 2], 16) for i in (1, 3, 5))
            nx, ny, nz = normal
            magnitude = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
            light = 0.42 + 0.58 * min(1.0, abs(ny) / magnitude)
            return f"#{int(red * light):02x}{int(green * light):02x}{int(blue * light):02x}"
        except (TypeError, ValueError):
            return color

    def _draw_mesh(self):
        self._redraw_job = None
        width, height = self.canvas.winfo_width(), self.canvas.winfo_height()
        if width < 80 or height < 80:
            return
        if not self._triangles:
            self.canvas.delete("all")
            self._image_item = None
            self._photo = None
            self.canvas.create_text(width / 2, height / 2, text="مدل اسمبلی یا فایل‌های STL پیدا نشد.",
                                   fill=self.colors["muted"], font=("Segoe UI", 12))
            return

        # Cache each unique vertex projection and trigonometric terms per frame.
        cy, sy = math.cos(self.yaw), math.sin(self.yaw)
        cp, sp = math.cos(self.pitch), math.sin(self.pitch)
        project_cache = {}
        projected = []
        for points, _color in self._triangles:
            tri = []
            for point in points:
                projected_point = project_cache.get(point)
                if projected_point is None:
                    x, y, z = point
                    xr = x * cy - z * sy
                    zr = x * sy + z * cy
                    projected_point = (xr, -(y * cp - zr * sp), y * sp + zr * cp)
                    project_cache[point] = projected_point
                tri.append(projected_point)
            projected.append(tuple(tri))
        xs = [point[0] for tri in projected for point in tri]
        ys = [point[1] for tri in projected for point in tri]
        span_x = max(xs) - min(xs) or 1.0
        span_y = max(ys) - min(ys) or 1.0
        scale = min((width - 50) / span_x, (height - 55) / span_y) * self.zoom
        origin_x = width / 2 - (min(xs) + max(xs)) * scale / 2
        origin_y = height / 2 - (min(ys) + max(ys)) * scale / 2
        draw_order = []
        for index, (_points, color) in enumerate(self._triangles):
            tri = projected[index]
            depth = sum(point[2] for point in tri) / 3
            coords = tuple(value for x, y, _depth in tri
                           for value in (round(origin_x + x * scale), round(origin_y + y * scale)))
            draw_order.append((depth, coords, color))
        draw_order.sort(key=lambda item: item[0])

        # Rasterize the mesh into one image instead of thousands of Tk canvas objects.
        if Image is not None and ImageDraw is not None and ImageTk is not None:
            frame = Image.new("RGB", (width, height), self.colors["bg"])
            painter = ImageDraw.Draw(frame)
            for _depth, coords, color in draw_order:
                painter.polygon(coords, fill=color)
            self._photo = ImageTk.PhotoImage(frame, master=self.canvas)
            if self._image_item is None:
                self.canvas.delete("all")
                self._image_item = self.canvas.create_image(0, 0, anchor="nw", image=self._photo)
            else:
                self.canvas.itemconfigure(self._image_item, image=self._photo)
            return

        # Fallback for installations without Pillow.
        self.canvas.delete("all")
        self._image_item = None
        self._photo = None
        for _depth, coords, color in draw_order:
            self.canvas.create_polygon(*coords, fill=color, outline="")
    def destroy(self):
        if self._demo_job is not None:
            try:
                self.after_cancel(self._demo_job)
            except tk.TclError:
                pass
        if self._redraw_job is not None:
            try:
                self.after_cancel(self._redraw_job)
            except tk.TclError:
                pass
        super().destroy()
