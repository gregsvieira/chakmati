'use strict';
// Where the OpenWA script (the WhatsApp bridge) is, and whether it can be offered. Pure: no Electron, so it can be tested.
// Installed app: the script travels in resources/scripts (read-only). Development: in the checkout. It is a bash script that
// drives Chrome through macOS, so Windows does not get the button.
const nodeFs = require('node:fs');
const path = require('node:path');

function openwaScriptPath({ packaged, resourcesPath, repoRoot, platform = process.platform }) {
  const p = platform === 'win32' ? path.win32 : path.posix;
  if (packaged) return resourcesPath ? p.join(resourcesPath, 'scripts', 'openwa.sh') : null;
  return repoRoot ? p.join(repoRoot, 'scripts', 'openwa.sh') : null;
}

function canOpenWa({ platform = process.platform, exists = nodeFs.existsSync, ...where }) {
  if (platform === 'win32') return false;
  const script = openwaScriptPath({ ...where, platform });
  return !!script && exists(script);
}

module.exports = { openwaScriptPath, canOpenWa };
