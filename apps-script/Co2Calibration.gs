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
