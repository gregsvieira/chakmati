'use strict';
// Decides when an installed app must run the setup wizard: no finished marker, or the Python environment is gone.
const nodeFs = require('node:fs');
const path = require('node:path');
const { venvPython } = require('../engine').launch;

const markerPath = (dataDir) => path.join(dataDir, 'setup.json');

function needsSetup({ packaged, dataDir, platform = process.platform, fs = nodeFs }) {
  if (!packaged) return false;
  try {
    const marker = JSON.parse(fs.readFileSync(markerPath(dataDir), 'utf8'));
    if (marker && marker.done === true && fs.existsSync(venvPython({ dataDir, platform }))) return false;
  } catch { /* no marker, or unreadable: set up again */ }
  return true;
}

function writeSetupDone({ dataDir, extras, appVersion, fs = nodeFs }) {
  fs.mkdirSync(dataDir, { recursive: true });
  const file = markerPath(dataDir);
  const tmp = `${file}.${process.pid}.tmp`;
  fs.writeFileSync(tmp, JSON.stringify({ done: true, extras: [...extras], ...(appVersion ? { appVersion } : {}) }, null, 2));
  fs.renameSync(tmp, file); // atomic: a crash never leaves a half-written marker
}

// The marker as written, or null when there is none or it is unreadable.
function readSetup({ dataDir, fs = nodeFs }) {
  try { const marker = JSON.parse(fs.readFileSync(markerPath(dataDir), 'utf8')); return marker && typeof marker === 'object' ? marker : null; } catch { return null; }
}

// The engine is a COPY made by the setup wizard, once. A newer app brings newer engine code in its resources, but nothing copies it over the old one,
// so after an update the app ran with the engine of the version that was installed first. This says when the copy is out of date: a finished
// setup that was made by another version of the app (an install from before the version was recorded counts as another one).
function needsEngineSync({ dataDir, appVersion, fs = nodeFs }) {
  const marker = readSetup({ dataDir, fs });
  return !!(marker && marker.done === true && appVersion && marker.appVersion !== appVersion);
}

module.exports = { needsSetup, writeSetupDone, readSetup, needsEngineSync };
