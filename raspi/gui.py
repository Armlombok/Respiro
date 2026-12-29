#!/usr/bin/env python3
"""
GUI Respirometer untuk Layar 5 Inch (800x480) - Raspberry Pi
Membaca data real-time dari /tmp/respiro_latest.json
"""

import json
import math
import os
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox
from datetime import datetime
import requests
from co2_calibration import queue_local_request
from o2_calibration import queue_oxygen_request

DATA_FILE = "/tmp/respiro_latest.json"
REFRESH_MS = 1000  # Update tampilan setiap 1 detik
UPDATE_CHECK_MS = 5000
DASHBOARD_URL = "https://armlombok.github.io/Respiro/"

# QR Code statis untuk URL di atas (ECC M).
# Sudah dienkode saat pembuatan file; tidak perlu library QR/Pillow di Raspberry Pi.
# Jika URL berubah, matriks ini juga harus dibuat ulang.
DASHBOARD_QR = (
    '11111110000001101001001111111',
    '10000010110000111111001000001',
    '10111010010111110000101011101',
    '10111010010111100010001011101',
    '10111010101110111011001011101',
    '10000010011111011001001000001',
    '11111110101010101010101111111',
    '00000000011011101101100000000',
    '10101010001100111110000010010',
    '11100101001110101000111001001',
    '01111111110011001100010010111',
    '01000101010000000101001010010',
    '11001011010010000101111001011',
    '01100100100111001000111001001',
    '10110110011010100010010111011',
    '01001000000001110110100011010',
    '01100010110010111100111001011',
    '00100001111000101000111001101',
    '10110110101101001100101000011',
    '01000000001110010110111101010',
    '10111110111110000111111110000',
    '00000000111111001001100010111',
    '11111110000010100101101011011',
    '10000010000101100111100011010',
    '10111010111100100000111110011',
    '10111010001101101110100010111',
    '10111010111000000110000111001',
    '10000010000011111101101000010',
    '11111110111001101101110010011',
)

# Palet warna (Dark Theme agar nyaman di layar 5 inch)
BG_MAIN = "#071E26"
BG_CARD = "#153A43"
TEXT_WHITE = "#F8FAFC"
TEXT_MUTED = "#B2CFD0"
ACCENT_CO2 = "#5DDDF3"
ACCENT_O2 = "#91E6B0"
ACCENT_TEMP = "#FFC278"
ACCENT_RH = "#9EC8FF"
ACCENT_PRESS = "#D8B5FF"
COLOR_WARN = "#F87171"
COLOR_OK = "#22C55E"
GRAPH_API_URL = (
    "https://script.google.com/macros/s/"
    "AKfycbw0u35KRPQnHB_0lHdtc3vq8uPpSgy71lrqzczQ03BhpQIjFsNYWg6ycuq0DxXsjUv8eQ/exec"
)
GRAPH_REFRESH_SECONDS = 10
GRAPH_GAP_SECONDS = 90
SENSORS = {
    "CO₂": (1, "ppm", ACCENT_CO2),
    "O₂": (2, "% vol", ACCENT_O2),
    "Suhu": (3, "°C", ACCENT_TEMP),
    "RH": (4, "% RH", ACCENT_RH),
    "Tekanan": (5, "kPa", ACCENT_PRESS),
}


class RespiroGUI:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Respirometer Monitor")
        self.root.configure(bg=BG_MAIN)
        self.root.geometry("800x480")
        self.root.attributes("-fullscreen", True)
        self.minimized = False
        # During desktop autostart, the compositor may not yet honor fullscreen.
        self.startup_fullscreen_pending = True
        for delay in (300, 1500, 4000):
            self.root.after(delay, lambda final=delay == 4000: self.ensure_startup_fullscreen(final))
        self.root.bind("<Map>", self.restore_fullscreen)

        # Tekan ESC untuk keluar dari mode fullscreen
        self.root.bind("<Escape>", self.exit_fullscreen)
        # Tekan Q untuk menutup aplikasi
        self.root.bind("q", lambda e: self.root.destroy())

        self.qr_panel = None
        self.local_calibration_id = None
        self.local_calibration_deadline = 0
        self.calibration_state = "idle"
        self.local_o2_calibration_id = None
        self.local_o2_calibration_deadline = 0
        self.o2_calibration_state = "idle"
        self.service_instance = None
        self.graph_panel = None
        self.history = []
        self.graph_results = queue.Queue()
        self.graph_generation = 0
        self.graph_fetching = False
        self.graph_next_fetch = 0
        self.graph_status_text = "Menunggu data Google Sheets…"
        self.graph_truncated = False
        self.gui_path = os.path.abspath(__file__)
        with open(self.gui_path, "rb") as source:
            self.running_source = source.read()
        self.last_update_error = None
        self.graph_sensor = tk.StringVar(value="CO₂")
        self.graph_hours = tk.IntVar(value=24)
        self.build_ui()
        self.update_data()
        self.root.after(UPDATE_CHECK_MS, self.check_gui_update)
        self.root.after(1000, self.poll_graph)

    def check_gui_update(self):
        try:
            with open(self.gui_path, "rb") as source:
                new_source = source.read()
            if new_source != self.running_source:
                compile(new_source, self.gui_path, "exec")
                print("[GUI] Pembaruan ditemukan; memulai ulang GUI.", flush=True)
                os.execv(sys.executable, [sys.executable, self.gui_path, *sys.argv[1:]])
            self.last_update_error = None
        except (OSError, SyntaxError, ValueError) as error:
            message = str(error)
            if message != self.last_update_error:
                print(f"[GUI] Pembaruan belum dapat dimuat: {message}", flush=True)
                self.last_update_error = message
        self.root.after(UPDATE_CHECK_MS, self.check_gui_update)

    def build_ui(self):
        # ---- HEADER ----
        header = tk.Frame(self.root, bg=BG_MAIN, height=56)
        header.pack(fill="x", padx=16, pady=(12, 6))

        tk.Label(
            header,
            text="RESPIROMETER MONITOR",
            font=("DejaVu Sans", 14, "bold"),
            fg=TEXT_WHITE,
            bg=BG_MAIN,
        ).pack(side="left")

        self.lbl_clock = tk.Label(
            header,
            text="--:--:--",
            font=("DejaVu Sans", 13),
            fg=TEXT_MUTED,
            bg=BG_MAIN,
        )
        self.lbl_clock.pack(side="right", padx=(12, 0))

        self.lbl_session = tk.Label(
            header,
            text="MODE: NORMAL",
            font=("DejaVu Sans", 11, "bold"),
            fg=TEXT_WHITE,
            bg="#334155",
            padx=10,
            pady=4,
        )
        self.lbl_session.pack(side="right")

        tk.Button(
            header, text="MIN", command=self.minimize,
            font=("DejaVu Sans", 10, "bold"), fg=TEXT_WHITE,
            bg="#334155", relief="flat", padx=6,
        ).pack(side="right", padx=(0, 8))

        tk.Button(
            header, text="KAL CO2", command=self.request_co2_calibration,
            font=("DejaVu Sans", 10, "bold"), fg=BG_MAIN,
            bg=ACCENT_CO2, relief="flat", padx=8, pady=4,
        ).pack(side="right", padx=(0, 8))

        tk.Button(
            header, text="KAL O2", command=self.request_o2_calibration,
            font=("DejaVu Sans", 10, "bold"), fg=BG_MAIN,
            bg=ACCENT_O2, relief="flat", padx=6, pady=4,
        ).pack(side="right", padx=(0, 4))

        # ---- LABEL SESI ----
        session_bar = tk.Frame(self.root, bg=BG_CARD)
        session_bar.pack(fill="x", padx=22, pady=(2, 2))
        self.lbl_session_name = tk.Label(
            session_bar,
            text="Menunggu status sesi...",
            font=("DejaVu Sans", 11, "bold"),
            fg=TEXT_MUTED,
            bg=BG_CARD,
            anchor="w",
            justify="left",
            wraplength=720,
            padx=12,
            pady=5,
        )
        self.lbl_session_name.pack(side="left", fill="x", expand=True)

        # ---- GRID KARTU SENSOR (3 kolom atas, 2 kolom bawah) ----
        grid = tk.Frame(self.root, bg=BG_MAIN)
        grid.pack(fill="both", expand=True, padx=16, pady=6)

        for col in range(6):
            grid.columnconfigure(col, weight=1)
        grid.rowconfigure(0, weight=1)
        grid.rowconfigure(1, weight=1)

        # Baris 1: CO2 (2 col), O2 (2 col), Pressure (2 col)
        self.val_co2, self.sub_co2 = self.create_card(
            grid, "CO₂", "ppm", ACCENT_CO2, row=0, col=0, colspan=2
        )
        self.val_o2, self.sub_o2 = self.create_card(
            grid, "O₂", "% vol", ACCENT_O2, row=0, col=2, colspan=2
        )
        self.val_press, self.sub_press = self.create_card(
            grid, "TEKANAN", "kPa", ACCENT_PRESS, row=0, col=4, colspan=2
        )

        # Baris 2: Suhu (3 col), Kelembapan (3 col)
        self.val_temp, self.sub_temp = self.create_card(
            grid, "SUHU", "°C", ACCENT_TEMP, row=1, col=0, colspan=3
        )
        self.val_rh, self.sub_rh = self.create_card(
            grid, "KELEMBAPAN", "% RH", ACCENT_RH, row=1, col=3, colspan=3
        )

        # ---- FOOTER ----
        footer = tk.Frame(self.root, bg=BG_MAIN, height=34)
        footer.pack(side="bottom", fill="x", padx=16, pady=(4, 8), before=grid)

        self.lbl_status = tk.Label(
            footer,
            text="Menunggu data dari main.py...",
            font=("DejaVu Sans", 10),
            fg=TEXT_MUTED,
            bg=BG_MAIN,
        )
        self.lbl_status.pack(side="left")

        tk.Button(
            footer,
            text="QR DASHBOARD",
            command=self.show_dashboard_qr,
            font=("DejaVu Sans", 11, "bold"),
            fg=BG_MAIN,
            bg=ACCENT_CO2,
            activebackground="#7DD3FC",
            relief="flat",
            padx=14,
            pady=5,
        ).pack(side="right")

        tk.Button(
            footer, text="GRAFIK", command=self.show_graph,
            font=("DejaVu Sans", 11, "bold"), fg=BG_MAIN,
            bg=ACCENT_O2, relief="flat", padx=14, pady=5,
        ).pack(side="right", padx=6)

    def minimize(self):
        self.startup_fullscreen_pending = False
        self.minimized = True
        self.root.attributes("-fullscreen", False)
        self.root.after(100, self.root.iconify)

    def exit_fullscreen(self, event=None):
        self.startup_fullscreen_pending = False
        self.root.attributes("-fullscreen", False)

    def ensure_startup_fullscreen(self, final=False):
        if self.startup_fullscreen_pending and not self.minimized:
            self.root.attributes("-fullscreen", True)
        if final:
            self.startup_fullscreen_pending = False

    def request_co2_calibration(self):
        if not self.service_instance:
            messagebox.showwarning("Kalibrasi CO₂", "Service sensor belum siap.", parent=self.root)
            return
        if self.calibration_state == "pending" or self.o2_calibration_state == "pending":
            messagebox.showwarning("Kalibrasi CO₂", "Kalibrasi sebelumnya masih menunggu respons.", parent=self.root)
            return
        confirmed = messagebox.askyesno(
            "Kalibrasi CO₂ udara segar",
            "Pastikan sensor berada di udara luar segar yang stabil dan suhu sensor sudah stabil.\n\n"
            "Perintah G mengubah baseline sensor. Acuan bawaan sekitar 400 ppm, "
            "tetapi pengaturan sensor dapat berbeda. Akhiri sesi pengujian terlebih dahulu.\n\n"
            "Lanjutkan?", parent=self.root)
        if not confirmed:
            return
        try:
            self.local_calibration_id = queue_local_request(self.service_instance)
            self.local_calibration_deadline = time.monotonic() + 45
            self.lbl_status.config(text="Permintaan dikirim; menunggu service sensor…", fg=TEXT_MUTED)
        except OSError as error:
            messagebox.showerror("Kalibrasi CO₂", f"Tidak dapat mengirim permintaan: {error}", parent=self.root)

    def request_o2_calibration(self):
        if not self.service_instance:
            messagebox.showwarning("Kalibrasi O₂", "Service sensor belum siap.", parent=self.root)
            return
        if self.o2_calibration_state == "pending" or self.calibration_state == "pending":
            messagebox.showwarning("Kalibrasi O₂", "Kalibrasi lain masih berlangsung.", parent=self.root)
            return
        choice = messagebox.askyesnocancel(
            "Tahap kalibrasi O₂",
            "Ya: tahap 1, udara segar (20,9%).\n"
            "Tidak: tahap 2, O₂ murni (opsional; setelah tahap 1).\n"
            "Batal: keluar tanpa kalibrasi.", parent=self.root)
        if choice is None:
            return
        stage = "air" if choice else "pure"
        prompt = ("Tempatkan probe di udara segar (20,9%) hingga stabil. "
                  "Jika pernah memakai kalibrasi internal modul, matikan dan cabut daya modul terlebih dahulu. "
                  "Tahap ini mengganti kalibrasi O₂ sebelumnya." if stage == "air" else
                  "Tempatkan probe pada O₂ murni (diasumsikan 100%) hingga stabil. "
                  "Pastikan tahap udara segar telah selesai. Pembacaan 100% dapat mencapai batas sensor; "
                  "akurasi titik ini dan di antaranya belum terverifikasi.")
        confirmed = messagebox.askyesno("Konfirmasi kalibrasi O₂", prompt +
                                         "\n\nAkhiri sesi pengujian sebelum melanjutkan. Lanjutkan?", parent=self.root)
        if not confirmed:
            return
        try:
            self.local_o2_calibration_id = queue_oxygen_request(self.service_instance, stage)
            self.local_o2_calibration_deadline = time.monotonic() + 45
            self.lbl_status.config(text="Permintaan O₂ dikirim; menunggu service sensor…", fg=TEXT_MUTED)
        except (OSError, ValueError) as error:
            messagebox.showerror("Kalibrasi O₂", f"Tidak dapat mengirim permintaan: {error}", parent=self.root)

    def restore_fullscreen(self, event):
        if event.widget is self.root and self.minimized:
            self.minimized = False
            self.root.after_idle(lambda: self.root.attributes("-fullscreen", True))

    def show_graph(self):
        if self.graph_panel is not None:
            return
        panel = tk.Frame(self.root, bg=BG_MAIN)
        self.graph_panel = panel
        panel.place(x=0, y=0, relwidth=1, relheight=1)
        tk.Label(panel, text="GRAFIK GOOGLE SHEETS", font=("DejaVu Sans", 16, "bold"),
                 fg=TEXT_WHITE, bg=BG_MAIN).pack(pady=(8, 2))
        choices = tk.Frame(panel, bg=BG_MAIN)
        choices.pack(fill="x", padx=8)
        for name in SENSORS:
            tk.Radiobutton(choices, text=name, variable=self.graph_sensor, value=name,
                           command=self.draw_graph, indicatoron=False,
                           bg=BG_CARD, fg=TEXT_WHITE, selectcolor="#475569",
                           activebackground="#475569", activeforeground=TEXT_WHITE,
                           font=("DejaVu Sans", 10, "bold"), padx=8, pady=5).pack(side="left", expand=True, fill="x", padx=2)
        ranges = tk.Frame(panel, bg=BG_MAIN)
        ranges.pack(fill="x", padx=8, pady=(3, 0))
        for hours, label in ((1, "1 jam"), (6, "6 jam"), (24, "24 jam"), (72, "3 hari"), (168, "7 hari")):
            tk.Radiobutton(ranges, text=label, variable=self.graph_hours, value=hours,
                           command=self.change_graph_range, indicatoron=False,
                           bg=BG_CARD, fg=TEXT_WHITE, selectcolor="#475569",
                           activebackground="#475569", activeforeground=TEXT_WHITE,
                           font=("DejaVu Sans", 9), pady=3).pack(side="left", expand=True, fill="x", padx=2)
        self.graph_canvas = tk.Canvas(panel, bg=BG_CARD, highlightthickness=0)
        self.graph_canvas.pack(fill="both", expand=True, padx=14, pady=6)
        self.graph_canvas.bind("<Configure>", lambda event: self.draw_graph())
        self.graph_status = tk.Label(panel, text=self.graph_status_text,
                                     fg=TEXT_MUTED, bg=BG_MAIN, font=("DejaVu Sans", 9))
        self.graph_status.pack()
        tk.Button(panel, text="KEMBALI KE MONITOR", command=self.close_graph,
                  bg=ACCENT_O2, fg=BG_MAIN, relief="flat", padx=16, pady=5,
                  font=("DejaVu Sans", 11, "bold")).pack(pady=(4, 8))
        self.draw_graph()
        self.graph_next_fetch = 0

    def close_graph(self):
        if self.graph_panel is not None:
            self.graph_panel.destroy()
            self.graph_panel = None

    def change_graph_range(self):
        self.graph_generation += 1
        self.history = []
        self.graph_truncated = False
        self.graph_status_text = "Memuat data Google Sheets…"
        self.graph_status.config(text=self.graph_status_text)
        self.graph_next_fetch = 0
        self.draw_graph()

    def fetch_graph(self, generation, start_ms, since_ms):
        try:
            params = {"since": since_ms} if since_ms is not None else {"start": start_ms}
            response = requests.get(GRAPH_API_URL, params=params, timeout=15)
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict) or not data.get("ok") or not isinstance(data.get("rows"), list):
                raise ValueError("Respons Google Sheets tidak valid")
            rows = []
            for row in data["rows"]:
                if not isinstance(row, list) or not row or isinstance(row[0], bool):
                    continue
                try:
                    timestamp = float(row[0]) / 1000
                except (TypeError, ValueError, OverflowError):
                    continue
                if not math.isfinite(timestamp) or timestamp <= 0:
                    continue
                values = {}
                for name, (index, _, _) in SENSORS.items():
                    try:
                        cell = row[index] if index < len(row) else None
                        value = float(cell) if cell is not None and cell != "" and not isinstance(cell, bool) else None
                        values[name] = value if value is not None and math.isfinite(value) else None
                    except (TypeError, ValueError, OverflowError):
                        values[name] = None
                rows.append((timestamp, values))
            rows.sort(key=lambda row: row[0])
            self.graph_results.put((generation, rows, bool(data.get("truncated")), None))
        except (requests.RequestException, ValueError, TypeError, OverflowError) as error:
            self.graph_results.put((generation, None, False, str(error)))

    def poll_graph(self):
        try:
            while True:
                generation, rows, truncated, error = self.graph_results.get_nowait()
                self.graph_fetching = False
                if generation != self.graph_generation:
                    continue
                if error:
                    self.graph_status_text = "Gagal memperbarui Google Sheets; data terakhir ditampilkan."
                else:
                    self.graph_truncated = self.graph_truncated or truncated
                    self.history.extend(rows)
                    cutoff = time.time() - self.graph_hours.get() * 3600
                    self.history = [row for row in self.history if row[0] >= cutoff]
                    self.graph_status_text = ("Data terpotong oleh server • " if self.graph_truncated else "Google Sheets • ") + datetime.now().strftime("diperbarui %H:%M:%S")
                if self.graph_panel is not None:
                    self.graph_status.config(text=self.graph_status_text, fg=COLOR_WARN if error or self.graph_truncated else TEXT_MUTED)
                    self.draw_graph()
        except queue.Empty:
            pass
        if self.graph_panel is not None and not self.graph_fetching and time.monotonic() >= self.graph_next_fetch:
            self.graph_fetching = True
            self.graph_next_fetch = time.monotonic() + GRAPH_REFRESH_SECONDS
            cutoff = int((time.time() - self.graph_hours.get() * 3600) * 1000)
            since = int(self.history[-1][0] * 1000) if self.history else None
            threading.Thread(target=self.fetch_graph, args=(self.graph_generation, cutoff, since), daemon=True).start()
        self.root.after(1000, self.poll_graph)

    def draw_graph(self):
        if self.graph_panel is None:
            return
        canvas = self.graph_canvas
        canvas.delete("all")
        width, height = canvas.winfo_width(), canvas.winfo_height()
        if width < 100 or height < 100:
            return
        sensor = self.graph_sensor.get()
        _, unit, color = SENSORS[sensor]
        now = time.time()
        start = now - self.graph_hours.get() * 3600
        points = [(t, vals[sensor]) for t, vals in self.history if start <= t <= now]
        valid = [v for _, v in points if v is not None]
        if not valid:
            canvas.create_text(width / 2, height / 2, text="Tidak ada data sensor yang valid pada rentang ini", fill=TEXT_MUTED)
            return
        left, right, top, bottom = 70, width - 16, 22, height - 35
        low, high = min(valid), max(valid)
        padding = (high - low) * 0.1 if high != low else max(abs(high) * 0.05, 1)
        low -= padding
        high += padding
        span = self.graph_hours.get() * 3600
        for i in range(3):
            y = top + (bottom - top) * i / 2
            value = high - (high - low) * i / 2
            canvas.create_line(left, y, right, y, fill="#475569")
            canvas.create_text(left - 6, y, text=f"{value:.2f}", anchor="e", fill=TEXT_MUTED)
        canvas.create_text(left, 7, text=f"{sensor} ({unit})", anchor="nw", fill=color)
        canvas.create_text(left, height - 8, text=datetime.fromtimestamp(start).strftime("%d/%m %H:%M"), anchor="sw", fill=TEXT_MUTED)
        canvas.create_text(right, height - 8, text="sekarang", anchor="se", fill=TEXT_MUTED)
        previous = None
        for t, value in points:
            if value is None:
                previous = None
                continue
            x = left + (t - start) / span * (right - left)
            y = bottom - (value - low) / (high - low) * (bottom - top)
            if previous and t - previous[2] <= GRAPH_GAP_SECONDS:
                canvas.create_line(previous[0], previous[1], x, y, fill=color, width=2)
            else:
                canvas.create_oval(x-4, y-4, x+4, y+4, fill=color, outline=color)
            previous = (x, y, t)

    def show_dashboard_qr(self):
        if self.qr_panel is not None:
            return

        # Overlay pada layar yang sama; monitor tetap diperbarui di belakangnya.
        panel = tk.Frame(self.root, bg=BG_MAIN)
        self.qr_panel = panel
        panel.place(x=0, y=0, relwidth=1, relheight=1)
        panel.lift()

        tk.Label(
            panel, text="AKSES DASHBOARD RESPIROMETER",
            font=("DejaVu Sans", 18, "bold"),
            fg=TEXT_WHITE, bg=BG_MAIN,
        ).pack(pady=(16, 5))

        # Quiet zone 4 modul dan ukuran modul bulat agar mudah dipindai.
        module_size = 7
        border = 4
        size = (len(DASHBOARD_QR) + 2 * border) * module_size
        canvas = tk.Canvas(panel, width=size, height=size,
                           bg="white", highlightthickness=0, bd=0)
        canvas.pack(pady=6)
        for y, row in enumerate(DASHBOARD_QR):
            for x, dark in enumerate(row):
                if dark == "1":
                    left = (x + border) * module_size
                    top = (y + border) * module_size
                    canvas.create_rectangle(
                        left, top, left + module_size, top + module_size,
                        fill="black", outline="",
                    )

        tk.Label(
            panel, text="Pindai dengan kamera ponsel",
            font=("DejaVu Sans", 11), fg=TEXT_MUTED, bg=BG_MAIN,
        ).pack(pady=(2, 0))
        tk.Label(
            panel, text=DASHBOARD_URL, font=("DejaVu Sans", 10),
            fg=ACCENT_CO2, bg=BG_MAIN,
        ).pack(pady=(0, 6))

        tk.Button(
            panel, text="KEMBALI KE MONITOR", command=self.close_dashboard_qr,
            font=("DejaVu Sans", 12, "bold"), bg=ACCENT_CO2,
            fg=BG_MAIN, relief="flat", padx=22, pady=7,
        ).pack(pady=(3, 6))

    def close_dashboard_qr(self):
        if self.qr_panel is not None:
            self.qr_panel.destroy()
            self.qr_panel = None

    def create_card(self, parent, title, unit, accent, row, col, colspan=1):
        card = tk.Frame(parent, bg=BG_CARD, highlightbackground=accent, highlightthickness=1)
        card.grid(row=row, column=col, columnspan=colspan, sticky="nsew", padx=6, pady=6)

        # Garis aksen di atas kartu
        tk.Frame(card, bg=accent, height=4).pack(fill="x")

        tk.Label(
            card,
            text=title,
            font=("DejaVu Sans", 13, "bold"),
            fg=TEXT_MUTED,
            bg=BG_CARD,
        ).pack(pady=(14, 0))

        lbl_val = tk.Label(
            card,
            text="--",
            font=("DejaVu Sans", 34, "bold"),
            fg=TEXT_WHITE,
            bg=BG_CARD,
        )
        lbl_val.pack(expand=True)

        lbl_sub = tk.Label(
            card,
            text=unit,
            font=("DejaVu Sans", 12),
            fg=accent,
            bg=BG_CARD,
        )
        lbl_sub.pack(pady=(0, 12))

        return lbl_val, lbl_sub

    def update_data(self):
        self.lbl_clock.config(text=datetime.now().strftime("%H:%M:%S"))

        try:
            with open(DATA_FILE, "r") as f:
                data = json.load(f)

            co2 = data.get("co2_ppm") or "--"
            co2_fresh = data.get("co2_fresh", False)
            o2 = data.get("o2_pct") or "--"
            temp = data.get("temp_c") or "--"
            rh = data.get("rh_pct") or "--"
            press = data.get("pressure_kpa") or "--"
            sample = data.get("sample", 0)
            updated_at = data.get("updated_at", "--:--:--")
            session_active = data.get("session_active", False)
            session_label = str(data.get("session_label") or "Sesi tanpa nama")
            session_known = data.get("session_known", True)
            session_sync_ok = data.get("session_sync_ok", True)

            self.val_co2.config(text=co2, fg=TEXT_WHITE if co2_fresh else COLOR_WARN)
            self.sub_co2.config(
                text="ppm (FRESH)" if co2_fresh else "ppm (STALE)",
                fg=ACCENT_CO2 if co2_fresh else COLOR_WARN,
            )
            self.val_o2.config(text=o2)
            self.val_temp.config(text=temp)
            self.val_rh.config(text=rh)
            self.val_press.config(text=press)

            if not session_known:
                self.lbl_session.config(text="CEK SESI", bg="#334155", fg=TEXT_WHITE)
                self.lbl_session_name.config(text="Menunggu status sesi dari server", fg=TEXT_MUTED)
            elif not session_sync_ok:
                self.lbl_session.config(text="SESI: OFFLINE", bg=COLOR_WARN, fg=BG_MAIN)
                last_label = session_label if session_active else "Tidak ada sesi aktif"
                self.lbl_session_name.config(text=f"Status terakhir: {last_label}", fg=COLOR_WARN)
            elif session_active:
                self.lbl_session.config(text="SESI: AKTIF", bg=COLOR_OK, fg="#052E16")
                self.lbl_session_name.config(text=f"Label sesi: {session_label}", fg=TEXT_WHITE)
            else:
                self.lbl_session.config(text="MODE: NORMAL", bg="#334155", fg=TEXT_WHITE)
                self.lbl_session_name.config(text="Tidak ada sesi aktif", fg=TEXT_MUTED)

            calibration = data.get("co2_calibration") or {}
            o2_calibration = data.get("o2_calibration") or {}
            self.service_instance = data.get("service_instance")
            self.calibration_state = calibration.get("state", "idle")
            self.o2_calibration_state = o2_calibration.get("state", "idle")
            if self.local_calibration_id and calibration.get("id") == self.local_calibration_id:
                text = calibration.get("message", "Menunggu respons sensor…")
                color = COLOR_WARN if calibration.get("state") in ("uncertain", "idle", "rejected") else TEXT_MUTED
            elif self.local_calibration_id:
                text, color = "Menunggu service sensor…", TEXT_MUTED
            elif self.local_o2_calibration_id:
                if o2_calibration.get("id") == self.local_o2_calibration_id:
                    text = o2_calibration.get("message", "Menunggu status modul O₂…")
                    color = COLOR_WARN if o2_calibration.get("state") in ("uncertain", "rejected") else TEXT_MUTED
                else:
                    text, color = "Menunggu service sensor untuk O₂…", TEXT_MUTED
            else:
                text, color = f"Sample #{sample} | Update terakhir: {updated_at}", TEXT_MUTED
            self.lbl_status.config(text=text, fg=color)
            if self.local_calibration_id:
                terminal = calibration.get("id") == self.local_calibration_id and calibration.get("state") in ("acknowledged", "uncertain", "rejected")
                expired = time.monotonic() >= self.local_calibration_deadline
                if terminal or expired:
                    if not terminal:
                        text = "Hasil tidak pasti. Periksa sensor sebelum mengulangi."
                    state = calibration.get("state") if terminal else "uncertain"
                    self.local_calibration_id = None
                    if state == "acknowledged":
                        messagebox.showinfo("Kalibrasi CO₂", text, parent=self.root)
                    else:
                        messagebox.showwarning("Kalibrasi CO₂", text, parent=self.root)
            if self.local_o2_calibration_id:
                o2_terminal = (o2_calibration.get("id") == self.local_o2_calibration_id and
                               o2_calibration.get("state") in ("acknowledged", "uncertain", "rejected"))
                o2_expired = time.monotonic() >= self.local_o2_calibration_deadline
                if o2_terminal or o2_expired:
                    message = (o2_calibration.get("message", "Periksa modul dan acuan") if o2_terminal else
                               "Hasil tidak pasti. Periksa sensor sebelum mengulangi.")
                    state = o2_calibration.get("state") if o2_terminal else "uncertain"
                    self.local_o2_calibration_id = None
                    if state == "acknowledged":
                        messagebox.showinfo("Kalibrasi O₂", message, parent=self.root)
                    else:
                        messagebox.showwarning("Kalibrasi O₂", message, parent=self.root)

        except FileNotFoundError:
            self.lbl_status.config(
                text="File /tmp/respiro_latest.json belum tersedia (menunggu main.py)",
                fg=COLOR_WARN,
            )
        except Exception as e:
            self.lbl_status.config(text=f"Error baca data: {e}", fg=COLOR_WARN)

        if self.local_calibration_id and time.monotonic() >= self.local_calibration_deadline:
            self.local_calibration_id = None
            messagebox.showwarning("Kalibrasi CO₂", "Hasil tidak pasti. Periksa sensor sebelum mengulangi.", parent=self.root)
        if self.local_o2_calibration_id and time.monotonic() >= self.local_o2_calibration_deadline:
            self.local_o2_calibration_id = None
            messagebox.showwarning("Kalibrasi O₂", "Hasil tidak pasti. Periksa sensor sebelum mengulangi.", parent=self.root)
        self.root.after(REFRESH_MS, self.update_data)


if __name__ == "__main__":
    root = tk.Tk()
    app = RespiroGUI(root)
    root.mainloop()
