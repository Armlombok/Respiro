const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const data = new Map();
let currentTime = 1000000;
let ids = 0;
let active = false;
class TestDate extends Date { static now() { return currentTime; } }
const context = vm.createContext({
  Date: TestDate,
  JSON,
  String,
  Utilities: {getUuid: () => String(++ids)},
  LockService: {getScriptLock: () => ({waitLock() {}, releaseLock() {}})},
  PropertiesService: {getScriptProperties: () => ({
    getProperty: (key) => data.get(key) || null,
    setProperty: (key, value) => data.set(key, value),
  })},
  json_: (value) => value,
  getActive_: () => active ? {id: "session"} : null,
});
vm.runInContext(fs.readFileSync("apps-script/Co2Calibration.gs", "utf8"), context);
const call = (action, fields = {}) => context.handleCo2Calibration_({action, ...fields});
active = true;
assert.equal(call("co2CalibrationRequest").ok, false);
active = false;
const request = call("co2CalibrationRequest");
assert.equal(request.calibration.status, "queued");
assert.equal(call("co2CalibrationRequest").ok, false);
assert.equal(call("co2CalibrationClaim").calibration.status, "dispatched");
assert.equal(call("co2CalibrationClaim").calibration, null);
assert.equal(call("co2CalibrationResult", {id: "wrong", status: "acknowledged"}).ok, false);
assert.equal(call("co2CalibrationResult", {id: request.calibration.id, status: "acknowledged"}).calibration.status, "acknowledged");
const next = call("co2CalibrationRequest");
currentTime += 120001;
assert.equal(call("co2CalibrationStatus").calibration.status, "uncertain");
assert.equal(call("co2CalibrationClaim").calibration, null);
assert.notEqual(next.calibration.id, request.calibration.id);
const o2 = call("o2CalibrationRequest");
assert.equal(o2.calibration.sensor, "o2");
assert.equal(call("co2CalibrationRequest").ok, false);
assert.equal(call("co2CalibrationClaim").calibration, null);
assert.equal(call("o2CalibrationClaim").calibration.status, "dispatched");
assert.equal(call("o2CalibrationClaim").calibration, null);
assert.equal(call("co2CalibrationResult", {id: o2.calibration.id, status: "acknowledged"}).ok, false);
assert.equal(call("o2CalibrationResult", {id: o2.calibration.id, status: "uncertain"}).calibration.status, "uncertain");
const queuedO2 = call("o2CalibrationRequest");
active = true;
assert.equal(call("o2CalibrationClaim").calibration, null);
assert.equal(call("o2CalibrationStatus").calibration.status, "rejected");
active = false;
data.set("RESPIRO_CO2_CALIBRATION", JSON.stringify({id: "legacy", status: "queued", created: currentTime}));
assert.equal(call("o2CalibrationClaim").calibration, null);
assert.equal(call("co2CalibrationClaim").calibration.id, "legacy");
assert.ok(queuedO2.calibration.id);
data.clear();
assert.equal(call("o2CalibrationV2Request", {stage: "invalid"}).ok, false);
const pure = call("o2CalibrationV2Request", {stage: "pure"});
assert.equal(pure.calibration.stage, "pure");
assert.equal(call("o2CalibrationClaim").calibration, null); // Old firmware cannot claim a two-point request.
assert.equal(call("o2CalibrationV2Claim").calibration.stage, "pure");
assert.equal(call("o2CalibrationV2Result", {id: pure.calibration.id, status: "acknowledged"}).ok, true);
console.log("CO₂/O₂ calibration queue: passed");
