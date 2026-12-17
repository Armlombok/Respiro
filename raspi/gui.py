#!/usr/bin/env python3
"""
GUI Respirometer untuk Layar 5 Inch (800x480) - Raspberry Pi
Membaca data real-time dari /tmp/respiro_latest.json
"""

import json
import tkinter as tk
from datetime import datetime

DATA_FILE = "/tmp/respiro_latest.json"
REFRESH_MS = 1000  # Update tampilan setiap 1 detik

# Palet warna (Dark Theme agar nyaman di layar 5 inch)
BG_MAIN = "#0F172A"
BG_CARD = "#1E293B"
TEXT_WHITE = "#F8FAFC"
TEXT_MUTED = "#94A3B8"
ACCENT_CO2 = "#38BDF8"
ACCENT_O2 = "#4ADE80"
ACCENT_TEMP = "#FB923C"
ACCENT_RH = "#60A5FA"
ACCENT_PRESS = "#C084FC"
COLOR_WARN = "#F87171"
COLOR_OK = "#22C55E"


class RespiroGUI:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Respirometer Monitor")
        self.root.configure(bg=BG_MAIN)
        self.root.geometry("800x480")
        self.root.attributes("-fullscreen", True)

        # Tekan ESC untuk keluar dari mode fullscreen
        self.root.bind("<Escape>", lambda e: self.root.attributes("-fullscreen", False))
        # Tekan Q untuk menutup aplikasi
        self.root.bind("q", lambda e: self.root.destroy())

        self.build_ui()
        self.update_data()

    def build_ui(self):
        # ---- HEADER ----
        header = tk.Frame(self.root, bg=BG_MAIN, height=56)
        header.pack(fill="x", padx=16, pady=(12, 6))

        tk.Label(
            header,
            text="RESPIROMETER MONITOR",
            font=("DejaVu Sans", 16, "bold"),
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
        footer.pack(fill="x", padx=16, pady=(4, 10))

        self.lbl_status = tk.Label(
            footer,
            text="Menunggu data dari main.py...",
            font=("DejaVu Sans", 10),
            fg=TEXT_MUTED,
            bg=BG_MAIN,
        )
        self.lbl_status.pack(side="left")

        tk.Label(
            footer,
            text="[ESC: Window | Q: Keluar]",
            font=("DejaVu Sans", 9),
            fg="#64748B",
            bg=BG_MAIN,
        ).pack(side="right")

    def create_card(self, parent, title, unit, accent, row, col, colspan=1):
        card = tk.Frame(parent, bg=BG_CARD, highlightbackground="#334155", highlightthickness=1)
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

            self.val_co2.config(text=co2, fg=TEXT_WHITE if co2_fresh else COLOR_WARN)
            self.sub_co2.config(
                text="ppm (FRESH)" if co2_fresh else "ppm (STALE)",
                fg=ACCENT_CO2 if co2_fresh else COLOR_WARN,
            )
            self.val_o2.config(text=o2)
            self.val_temp.config(text=temp)
            self.val_rh.config(text=rh)
            self.val_press.config(text=press)

            if session_active:
                self.lbl_session.config(text="SESI: AKTIF", bg=COLOR_OK, fg="#052E16")
            else:
                self.lbl_session.config(text="MODE: NORMAL", bg="#334155", fg=TEXT_WHITE)

            self.lbl_status.config(
                text=f"Sample #{sample} | Update terakhir: {updated_at}",
                fg=TEXT_MUTED,
            )

        except FileNotFoundError:
            self.lbl_status.config(
                text="File /tmp/respiro_latest.json belum tersedia (menunggu main.py)",
                fg=COLOR_WARN,
            )
        except Exception as e:
            self.lbl_status.config(text=f"Error baca data: {e}", fg=COLOR_WARN)

        self.root.after(REFRESH_MS, self.update_data)


if __name__ == "__main__":
    root = tk.Tk()
    app = RespiroGUI(root)
    root.mainloop()
