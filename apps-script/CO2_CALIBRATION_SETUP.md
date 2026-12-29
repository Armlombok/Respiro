# Persiapan kalibrasi CO₂ dan O₂ dari dashboard

GUI Raspberry Pi dapat meminta kalibrasi lokal tanpa konfigurasi dashboard.
Untuk menggunakan dashboard, perubahan Apps Script di bawah juga diperlukan.
Jangan kirim PIN melalui chat atau menyimpannya di repositori.

`Code.gs` sekarang adalah **program lengkap** yang sudah menyertakan handler
kalibrasi di dalamnya. Jika menggunakan file lengkap itu, jangan tambahkan
`Co2Calibration.gs` ke proyek Apps Script yang sama karena akan menduplikasi
konstanta dan fungsi. Setelah menyalin `Code.gs`, isi `ADMIN_PIN` secara
pribadi dengan PIN yang sama dengan konfigurasi Raspberry Pi dan dashboard.
`SPREADSHEET_ID` kosong untuk skrip yang terikat ke spreadsheet; untuk skrip
standalone, isi ID spreadsheet Raspberry Pi secara pribadi. Terbitkan versi
baru deployment yang sama dan uji penerimaan data dan sesi.

Instruksi berikut berlaku untuk alternatif **modular**, yaitu mempertahankan
kode utama yang sudah ada dan menambahkan `Co2Calibration.gs` secara terpisah;
jangan gunakan alternatif ini bersamaan dengan `Code.gs` lengkap di atas.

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
   tidak otomatis memperbarui Apps Script. Kalibrasi O₂ dua tahap memerlukan
   versi terbaru file ini; protokol V2 dipisahkan agar firmware lama tidak
   salah menganggap tahap O₂ murni sebagai kalibrasi udara segar.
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

Kalibrasi O₂ tahap pertama menghitung faktor dari pembacaan mentah di udara
segar 20,9%. Tahap kedua opsional memakai pembacaan mentah O₂ murni, dengan
asumsi konsentrasi acuan 100%, untuk menghitung koreksi linear dari dua titik.
Hasil disimpan di `~/.local/share/respiro/o2_calibration.json`, di luar repo.
Kalibrasi udara segar baru mengganti koreksi dua titik sebelumnya. Faktor
satu titik yang sudah disimpan sebelumnya tetap dapat dimuat dan digunakan.
Pembacaan mentah 100% mungkin jenuh; itu bukan bukti akurasi titik murni atau
nilai di antaranya. Verifikasi dengan gas acuan lain bila tersedia.
Perintah kalibrasi internal modul tidak dikirim. Sebelum kalibrasi pertama,
jika pernah memakai kalibrasi internal, matikan dan putuskan daya modul agar
kalibrasi lama tidak memengaruhi nilai yang dipakai; perilaku modul setelah
daya putus harus diverifikasi. Tempatkan probe di udara segar dan tunggu hingga
stabil. Verifikasi hasil dengan acuan dan setelah daya diputus; ulangi
kalibrasi bila modul diganti.
