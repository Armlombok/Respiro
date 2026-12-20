# Persiapan kalibrasi CO₂ dari dashboard

GUI Raspberry Pi dapat meminta kalibrasi lokal tanpa konfigurasi dashboard.
Untuk menggunakan dashboard, perubahan Apps Script di bawah juga diperlukan.
Jangan kirim PIN melalui chat atau menyimpannya di repositori.

1. Di proyek Apps Script yang sama dengan dashboard, tambahkan file skrip baru
   `Co2Calibration` dan salin isi `apps-script/Co2Calibration.gs` ke file itu.
   Jangan mengganti fungsi atau PIN yang sudah ada.
2. Di `Code.gs`, temukan `handleSessionCommand_`. Tepat setelah pemeriksaan PIN
   berhasil, **sebelum** `const lock = LockService.getScriptLock()`, tambahkan:

   ```javascript
   if (String(req.action || '').startsWith('co2Calibration')) {
     return handleCo2Calibration_(req);
   }
   ```

   Pemeriksaan PIN harus tetap berada sebelum baris tersebut. Jangan memanggil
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
  file disiapkan, Raspberry Pi memeriksa permintaan kira-kira setiap 15 detik.

Perintah `G` baru dikirim setelah operator mengonfirmasi kondisi udara segar.
Tombol meminta skala dan data CO₂ valid dan menolak ketika sesi diketahui aktif.
Balasan `G` menunjukkan sensor merespons perintah, bukan bukti akurasi atau
konsentrasi acuan. Balasan yang tidak diterima menghasilkan status tidak pasti;
jangan otomatis mengulangi perintah. Jika Raspberry Pi atau koneksi terputus,
permintaan yang tidak diselesaikan menjadi tidak pasti setelah dua menit dan
tidak dieksekusi ulang otomatis. Gunakan gas acuan untuk memverifikasi hasil.
