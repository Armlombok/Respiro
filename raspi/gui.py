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

        self.qr_panel = None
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
        footer.pack(fill="x", padx=16, pady=(4, 10))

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
