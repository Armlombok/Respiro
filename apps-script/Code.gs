/**
 * Google Apps Script untuk Respirometer ESP32
 *
 * doPost : menerima data ESP32. Kolom A-G berisi data utama
 *              (Timestamp | CO2 | O2 | RH | Suhu | Tekanan (kPa) | Label),
 *              sedangkan kolom H-AF menyimpan diagnostik CAS Research V1.2 + DP-102A.
 *              Label mengikuti sesi pengujian yang sedang aktif.
 *          (2) menerima perintah sesi dari dashboard (mulai / selesai / hapus sesi), dilindungi PIN.
 * doGet  : mengirim data dan daftar sesi ke dashboard GitHub Pages dalam format JSON.
 *
 * Parameter doGet (semua opsional, waktu dalam milidetik epoch):
 *   start  = ambil data dengan waktu >= start
 *   end    = ambil data dengan waktu <= end
 *   since  = ambil data dengan waktu > since (dipakai untuk auto-refresh)
 *   latest = 1 untuk mengambil baris terakhir saja
 *   limit  = ambil paling banyak sekian baris mulai dari start (untuk unduhan bertahap).
 *            Respons berisi hasMore dan nextStart untuk mengambil halaman berikutnya.
 *   action = sessions untuk mengambil daftar sesi pengujian dan sesi yang aktif
 *   offset = posisi baris (dari nextOffset respons sebelumnya) untuk halaman berikutnya
 *   full   = 1 (bersama limit) untuk mengirim SEMUA kolom sheet (A-AF dan seterusnya)
 *            beserta judul kolomnya. Dipakai fitur unduh CSV di dashboard.
 *
 * Setelah mengganti kode ini: Deploy > Manage deployments > (ikon pensil) >
 * Version: New version > Deploy. Dengan cara ini URL /exec tidak berubah.
 * Pastikan "Execute as: Me" dan "Who has access: Anyone".
 */

// ===== Konfigurasi =====
// GANTI PIN INI sebelum deploy. Gunakan minimal 6 digit agar sulit ditebak.
const ADMIN_PIN = ''; // Isi PIN yang sama pada Apps Script sebelum deploy.

// Kosongkan jika script ini dibuat dari menu Extensions > Apps Script di Sheet-nya (bound script).
// Isi dengan ID spreadsheet jika script berdiri sendiri (standalone).
const SPREADSHEET_ID = '';
// Kosong = sheet pertama (sama seperti getActiveSheet() pada skrip lama). Isi nama tab jika ingin tab tertentu.
const SHEET_NAME = '';
const SESSION_SHEET_NAME = 'Sesi';

// Data utama disusun berurutan: Timestamp, CO2, O2, RH, Suhu, Tekanan akhir (kPa), Label.
// Kolom H-AF menyimpan diagnostik CAS Research V1.2 + Panasonic DP-102A.
// Nilai tekanan utama menggunakan pressure_kpa (tekanan terkoreksi dari firmware).
const HEADERS = [
  'Timestamp', 'CO2', 'O2', 'Humidity (%RH)', 'Temperature', 'Pressure (kPa)', 'Label',
  'Sample ID', 'Uptime ms', 'Device UTC', 'Firmware', 'CO2 Sensor',
  'CO2 Raw UART', 'CO2 Scale', 'CO2 Scale Valid',
  'CO2 Raw ppm', 'CO2 Corrected ppm', 'CO2 %vol', 'CO2 Valid',
  'CO2 Filter', 'CO2 Pressure Comp',
  'O2 Raw', 'O2 Valid', 'Temperature Raw', 'Humidity Raw', 'SHT Valid',
  'Pressure Sensor', 'Pressure Corrected kPa', 'Pressure Corrected MPa',
  'Pressure Sensor Voltage', 'Pressure ADC Voltage', 'Pressure Valid'
];
const COL = {
  t: 0, co2: 1, o2: 2, rh: 3, temp: 4, pressureValue: 5, label: 6,
  sampleId: 7, uptime: 8, deviceUtc: 9, firmware: 10, co2Sensor: 11,
  co2RawUart: 12, co2Scale: 13, co2ScaleValid: 14,
  co2RawPpm: 15, co2CorrectedPpm: 16, co2PercentVolume: 17, co2Valid: 18,
  co2Filter: 19, co2PressureComp: 20,
  o2Raw: 21, o2Valid: 22, temperatureRaw: 23, humidityRaw: 24, shtValid: 25,
  pressureSensor: 26, pressureKpa: 27, pressureMpa: 28,
  pressureSensorVoltage: 29, pressureAdcVoltage: 30, pressureValid: 31
};
const SESSION_HEADERS = ['ID', 'Label', 'Mulai', 'Selesai'];

// Accept the existing Indonesian headings as well as the English headings.
// Column positions and recorded measurements stay unchanged.
const LEGACY_MEASUREMENT_HEADERS = {3: 'RH', 4: 'Suhu', 5: 'Tekanan (kPa)'};

const MAX_ROWS_PER_REQUEST = 50000; // batas aman ukuran respons (±7 hari pada interval 15 detik)
const TAIL_ROWS = 500;              // baris terakhir yang diperiksa untuk permintaan "since"
const MAX_LABEL_LENGTH = 60;
const ACTIVE_KEY = 'ACTIVE_SESSION';

// ===== Penerima data =====
function doPost(e) {
  // Perintah dari dashboard dikirim sebagai JSON (text/plain);
  // data ESP32 dikirim sebagai application/x-www-form-urlencoded.
  if (e && e.postData && String(e.postData.type || '').indexOf('text/plain') === 0) {
    return handleSessionCommand_(e.postData.contents);
  }

  const p = (e && e.parameter) || {};
  if (p.co2 === undefined) {
    return ContentService.createTextOutput("Parameter 'co2' tidak ditemukan");
  }

  const lock = LockService.getScriptLock();
  lock.waitLock(10000);
  try {
    // Baca label sesi di dalam lock agar label dan waktu append lebih konsisten
    // ketika dashboard sedang memulai/mengakhiri sesi.
    const active = getActive_();

    // Kolom A-G berisi data utama; kolom H-AF menyimpan diagnostik firmware V1.2 + DP-102A.
    const row = [
      new Date(),                         // A: Timestamp penerimaan oleh Google
      toNumber_(p.co2),                   // B: CO2 (ppm terkoreksi dari firmware)
      toNumber_(p.o2),                    // C: O2 (%vol)
      toNumber_(p.humidity),              // D: RH (%)
      toNumber_(p.temperature),           // E: Suhu (°C)
      toNumber_(p.pressure_kpa),          // F: Tekanan akhir terkoreksi (kPa)
      active ? active.label : '',         // G: Label sesi

      toNumber_(p.sample_id),             // G
      toNumber_(p.uptime_ms),             // H
      toText_(p.timestamp_utc, 30),       // I: waktu UTC dari ESP32, bila NTP tersedia
      toText_(p.firmware, 40),            // J
      toText_(p.co2_sensor, 60),          // K

      toNumber_(p.co2_raw_uart),          // L
      toNumber_(p.co2_scale),              // M
      toNumber_(p.co2_scale_valid),       // N
      toNumber_(p.co2_raw_ppm),           // O
      toNumber_(p.co2_corrected_ppm),     // P
      toNumber_(p.co2_percent_volume),   // Q
      toNumber_(p.co2_valid),             // R
      toNumber_(p.co2_filter),             // S
      toNumber_(p.co2_pressure_comp),     // T

      toNumber_(p.o2_raw),                 // U
      toNumber_(p.o2_valid),               // V
      toNumber_(p.temperature_raw),       // W
      toNumber_(p.humidity_raw),          // X
      toNumber_(p.sht_valid),              // Y

      toText_(p.pressure_sensor, 60),      // Z: model sensor tekanan
      toNumber_(p.pressure_kpa),           // AA: tekanan terkoreksi (kPa)
      toNumber_(p.pressure_mpa),           // AB: tekanan terkoreksi (MPa)
      toNumber_(p.pressure_v_sensor),      // AC: tegangan keluaran sensor (V)
      toNumber_(p.pressure_v_adc),         // AD: tegangan yang dibaca ADC ESP32 (V)
      toNumber_(p.pressure_valid)          // AE: status valid sensor tekanan
    ];

    const sheet = getSheet_();

    // Pastikan tersedia baris untuk menyimpan data berikutnya
    ensureRowsCapacity_(sheet);

    sheet.appendRow(row);
  } finally {
    lock.releaseLock();
  }

  return ContentService.createTextOutput('OK');
}

// ===== Perintah sesi dari dashboard =====
function handleSessionCommand_(text) {
  let req;
  try { req = JSON.parse(text); } catch (err) { return json_({ ok: false, error: 'Permintaan tidak valid.' }); }

  if (!ADMIN_PIN) return json_({ ok: false, error: 'PIN belum diatur. Isi ADMIN_PIN di Code.gs lalu deploy versi baru.' });
  if (String(req.pin || '') !== ADMIN_PIN) {
    Utilities.sleep(1500); // memperlambat tebakan PIN
    return json_({ ok: false, error: 'PIN salah.' });
  }

  // Perintah kalibrasi hanya diteruskan setelah PIN divalidasi.
  if (/^(co2|o2)Calibration/.test(String(req.action || ''))) {
    return handleCo2Calibration_(req);
  }

  const lock = LockService.getScriptLock();
  lock.waitLock(10000);
  try {
    const now = new Date();
    const active = getActive_();

    if (req.action === 'start') {
      const label = cleanLabel_(req.label);
      if (!label) return json_({ ok: false, error: 'Label tidak boleh kosong.' });
      if (active) closeSession_(active.id, now); // hanya satu sesi aktif dalam satu waktu
      const id = uniqueSessionId_('S' + Utilities.formatDate(now, Session.getScriptTimeZone(), 'yyyyMMdd-HHmmss'));
      getSessionSheet_().appendRow([id, label, now, '']);
      setActive_({ id: id, label: label, start: now.getTime() });
    } else if (req.action === 'stop') {
      if (!active) return json_({ ok: false, error: 'Tidak ada sesi yang sedang aktif.' });
      closeSession_(active.id, now);
      setActive_(null);
    } else if (req.action === 'deleteSession') {
      const sessionId = String(req.sessionId || '').trim();
      if (!sessionId) return json_({ ok: false, error: 'ID sesi tidak ditemukan.' });
      if (active && active.id === sessionId) {
        return json_({ ok: false, error: 'Sesi yang masih aktif tidak dapat dihapus. Akhiri sesi terlebih dahulu.' });
      }
      let deletedRows = 0;
      try {
        deletedRows = deleteSession_(sessionId);
      } catch (err) {
        return json_({ ok: false, error: String(err && err.message ? err.message : err) });
      }
      return json_({ ok: true, active: getActive_(), sessions: listSessions_(), deletedRows: deletedRows });
    } else {
      return json_({ ok: false, error: 'Perintah tidak dikenal.' });
    }
    return json_({ ok: true, active: getActive_(), sessions: listSessions_() });
  } finally {
    lock.releaseLock();
  }
}

// ===== Penyedia data untuk dashboard =====
function doGet(e) {
  const p = (e && e.parameter) || {};

  if (p.action === 'sessions') {
    try {
      return json_({ ok: true, serverTime: Date.now(), active: getActive_(), sessions: listSessions_() });
    } catch (err) {
      return json_({ ok: false, error: String(err) });
    }
  }

  const out = { ok: true, serverTime: Date.now(), columns: ['t', 'co2', 'o2', 'temp', 'rh', 'pressure_kpa'], rows: [] };
  try {
    const sheet = getSheet_();
    const lastRow = sheet.getLastRow();
    if (lastRow < 2) return json_(out);
    const dataCount = lastRow - 1;

    // Hanya baris terakhir (untuk status dan nilai terkini).
    if (p.latest) {
      out.rows = readRows_(sheet, lastRow, 1);
      return json_(out);
    }

    let start = p.start ? Number(p.start) : -Infinity;
    const end = p.end ? Number(p.end) : Infinity;

    // Jalur cepat untuk auto-refresh: cukup periksa baris-baris terakhir.
    if (p.since) {
      const since = Number(p.since);
      const tail = Math.min(dataCount, TAIL_ROWS);
      const tailRows = readRows_(sheet, lastRow - tail + 1, tail);
      if (tailRows.length && tailRows[0][0] <= since) {
        out.rows = tailRows.filter(function (r) { return r[0] > since; });
        return json_(out);
      }
      start = since + 1; // dashboard tertinggal jauh: pakai jalur lengkap
    }

    // Jalur lengkap: baca kolom waktu saja, cari batas rentang dengan binary search.
    const times = sheet.getRange(2, 1, dataCount, 1).getValues().map(function (r) { return toMs_(r[0]); });
    let i0 = lowerBound_(times, start);
    const i1 = upperBound_(times, end);

    // Mode halaman (dipakai fitur unduh CSV): ambil dari awal rentang, maksimal `limit` baris.
    if (p.limit) {
      const limit = Math.max(1, Math.min(Number(p.limit) || MAX_ROWS_PER_REQUEST, MAX_ROWS_PER_REQUEST));
      if (p.offset) i0 = Math.max(i0, Number(p.offset) || 0); // lanjutkan tepat dari baris berikutnya
      const stop = Math.min(i1, i0 + limit);
      if (p.full) {
        // Semua kolom yang ada di sheet, persis seperti di Google Sheets.
        const width = Math.max(HEADERS.length, sheet.getLastColumn());
        out.headers = sheet.getRange(1, 1, 1, width).getValues()[0].map(function (h) { return String(h); });
        out.full = true;
        if (stop > i0) out.rows = readFullRows_(sheet, 2 + i0, stop - i0, width);
      } else if (stop > i0) {
        out.rows = readRows_(sheet, 2 + i0, stop - i0);
      }
      out.paged = true;
      out.hasMore = stop < i1;
      if (out.hasMore) { out.nextStart = times[stop]; out.nextOffset = stop; }
      return json_(out);
    }

    if (i1 - i0 > MAX_ROWS_PER_REQUEST) {
      i0 = i1 - MAX_ROWS_PER_REQUEST;
      out.truncated = true;
    }
    if (i1 > i0) out.rows = readRows_(sheet, 2 + i0, i1 - i0);
    return json_(out);
  } catch (err) {
    return json_({ ok: false, error: String(err) });
  }
}

// ===== Hapus semua data (dijalankan manual dari editor) =====
// Menghapus semua baris data kecuali judul kolom. Tab Sesi tidak ikut dihapus. Tidak bisa dibatalkan.
function clearAllData() {
  const sheet = getSheet_();
  const lastRow = sheet.getLastRow();
  const headerRows = 1;
  if (lastRow > headerRows) sheet.deleteRows(headerRows + 1, lastRow - headerRows);
}

// ===== Sesi =====
function getActive_() {
  const raw = PropertiesService.getScriptProperties().getProperty(ACTIVE_KEY);
  if (!raw) return null;
  try { return JSON.parse(raw); } catch (err) { return null; }
}

function setActive_(session) {
  const props = PropertiesService.getScriptProperties();
  if (session) props.setProperty(ACTIVE_KEY, JSON.stringify(session));
  else props.deleteProperty(ACTIVE_KEY);
}

function getSessionSheet_() {
  const ss = getSpreadsheet_();
  let sheet = ss.getSheetByName(SESSION_SHEET_NAME);
  if (!sheet) {
    sheet = ss.insertSheet(SESSION_SHEET_NAME);
    sheet.appendRow(SESSION_HEADERS);
    sheet.setFrozenRows(1);
  }
  return sheet;
}

function closeSession_(id, when) {
  const sheet = getSessionSheet_();
  const last = sheet.getLastRow();
  if (last < 2) return;
  const ids = sheet.getRange(2, 1, last - 1, 1).getValues();
  for (let i = ids.length - 1; i >= 0; i--) {
    if (String(ids[i][0]) === id) {
      if (sheet.getRange(i + 2, 4).getValue() === '') sheet.getRange(i + 2, 4).setValue(when);
      return;
    }
  }
}

// Hapus satu sesi yang sudah selesai beserta rekaman pengukurannya.
// Rekaman dicocokkan dengan Label (kolom G) DAN rentang Timestamp (kolom A),
// karena struktur data saat ini belum menyimpan Session ID pada setiap baris.
function deleteSession_(sessionId) {
  const sessionSheet = getSessionSheet_();
  const sessionLast = sessionSheet.getLastRow();
  if (sessionLast < 2) throw new Error('Sesi tidak ditemukan.');

  const sessionRows = sessionSheet.getRange(2, 1, sessionLast - 1, 4).getValues();
  let sessionRowNumber = 0;
  let label = '';
  let startMs = NaN;
  let endMs = NaN;

  for (let i = 0; i < sessionRows.length; i++) {
    if (String(sessionRows[i][0]) === sessionId) {
      sessionRowNumber = i + 2;
      label = String(sessionRows[i][1] || '');
      startMs = toMs_(sessionRows[i][2]);
      endMs = toMs_(sessionRows[i][3]);
      break;
    }
  }

  if (!sessionRowNumber) throw new Error('Sesi tidak ditemukan atau sudah dihapus.');
  if (!label || !isFinite(startMs) || !isFinite(endMs) || endMs <= startMs) {
    throw new Error('Data waktu sesi tidak valid atau sesi belum selesai. Tidak ada data yang dihapus.');
  }

  const dataSheet = getSheet_();
  const lastDataRow = dataSheet.getLastRow();
  const rowsToDelete = [];

  if (lastDataRow >= 2) {
    const values = dataSheet.getRange(2, 1, lastDataRow - 1, 7).getValues();
    for (let i = 0; i < values.length; i++) {
      const timestamp = toMs_(values[i][0]);
      const rowLabel = String(values[i][6] || '');
      if (rowLabel === label && isFinite(timestamp) && timestamp >= startMs && timestamp <= endMs) {
        rowsToDelete.push(i + 2);
      }
    }
  }

  // Hapus kelompok baris dari bawah ke atas agar indeks tidak bergeser.
  let deletedRows = 0;
  for (let i = rowsToDelete.length - 1; i >= 0;) {
    let first = rowsToDelete[i];
    const last = first;
    while (i > 0 && rowsToDelete[i - 1] === first - 1) {
      i--;
      first = rowsToDelete[i];
    }
    const count = last - first + 1;
    dataSheet.deleteRows(first, count);
    deletedRows += count;
    i--;
  }

  // Metadata sesi dihapus setelah rekaman pengukurannya berhasil dihapus.
  sessionSheet.deleteRow(sessionRowNumber);
  return deletedRows;
}

function uniqueSessionId_(base) {
  const sheet = getSessionSheet_();
  const last = sheet.getLastRow();
  const ids = last < 2 ? [] : sheet.getRange(2, 1, last - 1, 1).getValues().map(function (r) { return String(r[0]); });
  let id = base, n = 2;
  while (ids.indexOf(id) >= 0) id = base + '-' + (n++);
  return id;
}

// Daftar sesi dibaca dari tab Sesi, jadi waktu mulai/selesai yang diedit manual di Sheet ikut terpakai.
function listSessions_() {
  const sheet = getSessionSheet_();
  const last = sheet.getLastRow();
  if (last < 2) return [];
  return sheet.getRange(2, 1, last - 1, 4).getValues()
    .map(function (r) {
      const end = toMs_(r[3]);
      return { id: String(r[0]), label: String(r[1]), start: toMs_(r[2]), end: isFinite(end) ? end : null };
    })
    .filter(function (s) { return s.id && isFinite(s.start); })
    .sort(function (a, b) { return a.start - b.start; });
}

function cleanLabel_(v) {
  return String(v || '')
    .replace(/[\r\n\t]+/g, ' ')
    .trim()
    .replace(/^[=+\-@]+/, '') // cegah label terbaca sebagai rumus di Sheet
    .trim()
    .slice(0, MAX_LABEL_LENGTH);
}

// ===== Fungsi bantu =====
function getSpreadsheet_() {
  return SPREADSHEET_ID ? SpreadsheetApp.openById(SPREADSHEET_ID) : SpreadsheetApp.getActiveSpreadsheet();
}

function getSheet_() {
  const ss = getSpreadsheet_();
  let sheet = SHEET_NAME ? ss.getSheetByName(SHEET_NAME) : ss.getSheets()[0];
  if (!sheet) sheet = ss.insertSheet(SHEET_NAME || 'Sheet1');

  // Pastikan sheet mempunyai kolom sampai AF (32 kolom).
  if (sheet.getMaxColumns() < HEADERS.length) {
    sheet.insertColumnsAfter(
      sheet.getMaxColumns(),
      HEADERS.length - sheet.getMaxColumns()
    );
  }

  if (sheet.getLastRow() === 0) {
    sheet.getRange(1, 1, 1, HEADERS.length).setValues([HEADERS]);
    sheet.setFrozenRows(1);
  } else {
    // Isi judul kolom yang masih kosong tanpa menimpa judul/data yang sudah ada.
    // Jika kolom G-Y sudah dipakai untuk struktur lain, hentikan dengan pesan jelas
    // agar data pengguna tidak tertimpa atau masuk ke kolom yang salah.
    const head = sheet.getRange(1, 1, 1, HEADERS.length).getValues()[0];
    const mismatches = [];

    for (let c = 0; c < HEADERS.length; c++) {
      const existing = String(head[c] === null ? '' : head[c]).trim();

      if (existing === '') {
        sheet.getRange(1, c + 1).setValue(HEADERS[c]);
      } else if (existing !== HEADERS[c] && existing !== LEGACY_MEASUREMENT_HEADERS[c]) {
        mismatches.push(
          'Kolom ' + (c + 1) + ': ditemukan "' + existing +
          '", seharusnya "' + HEADERS[c] + '"'
        );
      }
    }

    if (mismatches.length) {
      throw new Error(
        'Struktur header Google Sheets tidak sesuai dengan firmware CAS Research V1.2 + DP-102A. ' +
        mismatches.join('; ') +
        '. Periksa kolom A-Y sebelum melanjutkan; tidak ada header yang ditimpa.'
      );
    }
  }

  return sheet;
}
// ===== Penambahan baris otomatis =====
function ensureRowsCapacity_(sheet) {
  const ADD_ROWS = 1000;
  const MIN_REMAINING_ROWS = 100;

  const maxRows = sheet.getMaxRows();
  const lastRow = sheet.getLastRow();

  const remainingRows = maxRows - lastRow;

  // Tambahkan 1.000 baris jika tersisa 100 baris atau kurang
  if (remainingRows <= MIN_REMAINING_ROWS) {
    sheet.insertRowsAfter(maxRows, ADD_ROWS);

    Logger.log(
      'Kapasitas hampir penuh. Berhasil menambahkan ' +
      ADD_ROWS + ' baris baru.'
    );
  }
}
function readRows_(sheet, firstRow, count) {
  if (count <= 0) return [];
  return sheet.getRange(firstRow, 1, count, COL.pressureKpa + 1).getValues()
    .map(function (r) {
      // Urutan JSON untuk dashboard: [waktu, co2, o2, suhu, rh, tekanan_kPa]
      return [toMs_(r[COL.t]), toNumberOrNull_(r[COL.co2]), toNumberOrNull_(r[COL.o2]),
              toNumberOrNull_(r[COL.temp]), toNumberOrNull_(r[COL.rh]),
              toNumberOrNull_(r[COL.pressureKpa])];
    })
    .filter(function (r) { return isFinite(r[0]); });
}

// Semua kolom apa adanya. Kolom A (Timestamp) dikirim sebagai milidetik epoch;
// sel bertipe tanggal lainnya dikirim sebagai teks ISO.
function readFullRows_(sheet, firstRow, count, width) {
  if (count <= 0) return [];
  return sheet.getRange(firstRow, 1, count, width).getValues()
    .map(function (r) {
      const o = r.map(function (v) { return v instanceof Date ? v.toISOString() : v; });
      o[COL.t] = toMs_(r[COL.t]);
      return o;
    })
    .filter(function (r) { return isFinite(r[COL.t]); });
}

function toNumber_(v) {
  if (v === undefined || v === null || v === '') return '';
  const n = Number(v);
  return isFinite(n) ? n : '';
}

function toText_(v, maxLength) {
  if (v === undefined || v === null) return '';
  return String(v).replace(/[\r\n\t]+/g, ' ').trim().slice(0, maxLength || 100);
}

function toNumberOrNull_(v) {
  if (v === '' || v === null || v === undefined) return null;
  const n = Number(v);
  return isFinite(n) ? n : null;
}

function toMs_(v) {
  if (v instanceof Date) return v.getTime();
  if (typeof v === 'number') return v;
  if (v === '' || v === null || v === undefined) return NaN;
  const t = Date.parse(v);
  return isNaN(t) ? NaN : t;
}

// Indeks pertama dengan times[i] >= x (baris berwaktu tidak valid dianggap paling awal).
function lowerBound_(times, x) {
  let lo = 0, hi = times.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (!(times[mid] >= x)) lo = mid + 1; else hi = mid;
  }
  return lo;
}

// Indeks pertama dengan times[i] > x.
function upperBound_(times, x) {
  let lo = 0, hi = times.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (!(times[mid] > x)) lo = mid + 1; else hi = mid;
  }
  return lo;
}

function json_(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}


/**
 * Add to the existing Apps Script project alongside Code.gs.
 * In handleSessionCommand_, AFTER validating the admin PIN and BEFORE its
 * session lock, add:
 *   if (/^(co2|o2)Calibration/.test(String(req.action || '')))
 *     return handleCo2Calibration_(req);
 * All operations below must pass that existing PIN check.
 */
const CO2_CALIBRATION_KEY = 'RESPIRO_CO2_CALIBRATION';
const CO2_CALIBRATION_TTL_MS = 120000;

function handleCo2Calibration_(req) {
  const lock = LockService.getScriptLock();
  lock.waitLock(10000);
  try {
    const props = PropertiesService.getScriptProperties();
    const raw = props.getProperty(CO2_CALIBRATION_KEY);
    let state = raw ? JSON.parse(raw) : null;
    const now = Date.now();
    const isO2 = String(req.action || '').startsWith('o2Calibration');
    const requestedSensor = isO2 ? (String(req.action).startsWith('o2CalibrationV2') ? 'o2_v2' : 'o2') : 'co2';
    if (state && (state.status === 'queued' || state.status === 'dispatched') &&
        now - state.created > CO2_CALIBRATION_TTL_MS) {
      state.status = 'uncertain';
      props.setProperty(CO2_CALIBRATION_KEY, JSON.stringify(state));
    }
    if (req.action === 'co2CalibrationRequest' || req.action === 'o2CalibrationRequest' || req.action === 'o2CalibrationV2Request') {
      if (requestedSensor === 'o2_v2' && !['air', 'pure'].includes(req.stage))
        return json_({ok: false, error: 'Pilih tahap kalibrasi O₂ yang valid.'});
      if (getActive_())
        return json_({ok: false, error: 'Akhiri sesi pengujian sebelum kalibrasi.'});
      if (state && (state.status === 'queued' || state.status === 'dispatched'))
        return json_({ok: false, error: 'Kalibrasi sebelumnya masih menunggu.'});
      state = {id: Utilities.getUuid(), status: 'queued', created: now, sensor: requestedSensor};
      if (requestedSensor === 'o2_v2') state.stage = req.stage;
      props.setProperty(CO2_CALIBRATION_KEY, JSON.stringify(state));
    } else if (req.action === 'co2CalibrationClaim' || req.action === 'o2CalibrationClaim' || req.action === 'o2CalibrationV2Claim') {
      if (!state || state.status !== 'queued') return json_({ok: true, calibration: null});
      if ((state.sensor || 'co2') !== requestedSensor) return json_({ok: true, calibration: null});
      if (getActive_()) {
        state.status = 'rejected';
        props.setProperty(CO2_CALIBRATION_KEY, JSON.stringify(state));
        return json_({ok: true, calibration: null});
      }
      state.status = 'dispatched';
      props.setProperty(CO2_CALIBRATION_KEY, JSON.stringify(state));
    } else if (req.action === 'co2CalibrationResult' || req.action === 'o2CalibrationResult' || req.action === 'o2CalibrationV2Result') {
      if (!state || state.id !== req.id || state.status !== 'dispatched')
        return json_({ok: false, error: 'Permintaan kalibrasi tidak aktif.'});
      if ((state.sensor || 'co2') !== requestedSensor)
        return json_({ok: false, error: 'Jenis sensor tidak sesuai.'});
      if (!['acknowledged', 'uncertain', 'rejected'].includes(req.status))
        return json_({ok: false, error: 'Status kalibrasi tidak valid.'});
      state.status = req.status;
      state.completed = now;
      props.setProperty(CO2_CALIBRATION_KEY, JSON.stringify(state));
    } else if (req.action !== 'co2CalibrationStatus' && req.action !== 'o2CalibrationStatus' && req.action !== 'o2CalibrationV2Status') {
      return json_({ok: false, error: 'Perintah kalibrasi tidak dikenal.'});
    }
    if (state && (state.sensor || 'co2') !== requestedSensor)
      return json_({ok: true, calibration: null});
    return json_({ok: true, calibration: state});
  } catch (err) {
    return json_({ok: false, error: String(err)});
  } finally {
    lock.releaseLock();
  }
}
