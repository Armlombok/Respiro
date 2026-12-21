# Persiapan kalibrasi CO₂ dan O₂ dari dashboard

GUI Raspberry Pi dapat meminta kalibrasi lokal tanpa konfigurasi dashboard.
Untuk menggunakan dashboard, perubahan Apps Script di bawah juga diperlukan.
Jangan kirim PIN melalui chat atau menyimpannya di repositori.

1. Di proyek Apps Script yang sama dengan dashboard, tambahkan file skrip baru
   `Co2Calibration` dan salin isi `apps-script/Co2Calibration.gs` ke file itu.
   Jika file tersebut sudah dipasang untuk CO₂, perbarui isinya dengan versi
   terbaru; jangan membuat dua salinan. Jangan mengganti fungsi atau PIN lain.
2. Di `Code.gs`, temukan `handleSessionCommand_`. Tepat setelah pemeriksaan PIN
   berhasil, **sebelum** `const lock = LockService.getScriptLock()`, tambahkan:

   ```javascript
   if (/^(co2|o2)Calibration/.test(String(req.action || ''))) {
     return handleCo2Calibration_(req);
   }
   ```

   Jika sebelumnya sudah menambahkan pemeriksaan yang hanya mencakup
   `co2Calibration`, ganti pemeriksaan itu dengan versi di atas agar O₂ juga
   dikenali. Pemeriksaan PIN harus tetap berada sebelum baris tersebut. Jangan memanggil
   `handleCo2Calibration_` dari `doGet` atau rute lain yang tidak memeriksa PIN.
3. Simpan lalu gunakan Deploy → Manage deployments → Edit → New version →
   Deploy untuk memperbarui deployment yang sama. Memperbarui file di GitHub
   tidak otomatis memperbarui Apps Script.
4. Di Raspberry Pi sebagai pengguna yang menjalankan `respirometer.service`,
   simpan PIN administrator dashboard yang sama dalam file privat. Perintah
   ini meminta PIN secara tersembunyi dan tidak menimpa file yang sudah ada:

   ```bash
   python3 - <<'PY'
   import getpass
   import os
   from pathlib import Path

   folder = Path.home() / '.config' / 'respiro'
   folder.mkdir(mode=0o700, parents=True, exist_ok=True)
   path = folder / 'calibration-pin'
   pin = getpass.getpass('PIN administrator dashboard: ').strip()
   if not pin:
       raise SystemExit('PIN kosong; tidak ada file yang dibuat.')
   fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
   with os.fdopen(fd, 'w', encoding='utf-8') as output:
       output.write(pin)
   print('PIN disimpan dalam file privat; jangan bagikan file ini.')
   PY
   ```

   File ini berisi PIN dalam bentuk teks dan dapat dibaca oleh pemilik akun
   Raspberry Pi serta administrator sistem. Jika PIN diganti, perbarui file
   tersebut secara aman. Tanpa file ini, permintaan dari dashboard tidak akan
   diambil oleh Raspberry Pi; kalibrasi lokal GUI tetap dapat digunakan. Setelah
   file disiapkan, Raspberry Pi memeriksa permintaan tiap jenis sensor secara
   bergantian, kira-kira setiap 30 detik untuk masing-masing sensor.

Perintah `G` baru dikirim setelah operator mengonfirmasi kondisi udara segar.
Tombol meminta skala dan data CO₂ valid dan menolak ketika sesi diketahui aktif.
Balasan `G` menunjukkan sensor merespons perintah, bukan bukti akurasi atau
konsentrasi acuan. Balasan yang tidak diterima menghasilkan status tidak pasti;
jangan otomatis mengulangi perintah. Jika Raspberry Pi atau koneksi terputus,
permintaan yang tidak diselesaikan menjadi tidak pasti setelah dua menit dan
tidak dieksekusi ulang otomatis. Gunakan gas acuan untuk memverifikasi hasil.

Kalibrasi O₂ memakai perintah udara segar 20,9% pada modul DFRobot
EOxygenSensor. Sebelum meminta kalibrasi, tempatkan probe di udara segar dan
biarkan pembacaan stabil. Tidak ada perintah untuk menghapus kalibrasi lama.
Seperti pustaka DFRobot, program mengirim perintah lalu memeriksa flag status
setelah dua detik, tanpa mengulang perintah. Flag yang aktif mungkin berasal
dari kalibrasi sebelumnya dan tidak membuktikan kalibrasi baru berhasil atau
tersimpan setelah reboot. Jika flag tidak aktif atau tidak dapat dibaca, hasil
ditandai "tidak pasti"; periksa sebelum mengulangi.
Offset perangkat lunak O₂ lama dinonaktifkan, sehingga nilai baru akan
berbeda bahkan sebelum kalibrasi dilakukan. Verifikasi dengan acuan tepercaya.
