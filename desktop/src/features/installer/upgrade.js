'use strict';
// After the app is updated: bring the engine copy (in the data folder) up to the version of the app. Without a running engine only: replacing
// the files under one that is running does nothing for it. A failure never stops the app: the engine that is already there keeps working.
const { readSetup, needsEngineSync, writeSetupDone } = require('./first-run');

async function updateEngineIfNeeded({ packaged, dataDir, appVersion, engineUp, sync, notify = () => {}, fs }) {
  if (!packaged || engineUp) return 'skipped';
  if (!needsEngineSync({ dataDir, appVersion, ...(fs ? { fs } : {}) })) return 'skipped';
  const marker = readSetup({ dataDir, ...(fs ? { fs } : {}) });
  const extras = Array.isArray(marker.extras) ? marker.extras : [];
  notify('Atualizando o motor do Chakmati. Leva um instante.');
  try {
    await sync(extras, () => {}, { reinstall: true });
    writeSetupDone({ dataDir, extras, appVersion, ...(fs ? { fs } : {}) });
    notify('Motor atualizado.');
    return 'updated';
  } catch {
    notify('Não consegui atualizar o motor agora. Vou usar o que já está instalado e tento de novo na próxima vez.');
    return 'failed';
  }
}

// An optional package the person turned on in Ajustes after the setup (the automatic browser): true when the engine copy does not have it yet. Only for the installed app
// with a finished setup; a development run uses the repository's own environment.
function extraMissing({ packaged, dataDir, extra, fs }) {
  if (!packaged) return false;
  const marker = readSetup({ dataDir, ...(fs ? { fs } : {}) });
  if (!marker || marker.done !== true) return false;
  return !(Array.isArray(marker.extras) ? marker.extras : []).includes(extra);
}

// At start, before the engine is up: installs the ONE package the settings asked for and the copy does not have, keeping the others as they were. It is only ever
// the extra named by the caller (never every extra the settings imply), so nothing else is downloaded behind the person's back.
async function installExtraIfNeeded({ packaged, dataDir, extra, engineUp, sync, notify = () => {}, fs }) {
  if (engineUp || !extraMissing({ packaged, dataDir, extra, fs })) return 'skipped';
  const marker = readSetup({ dataDir, ...(fs ? { fs } : {}) });
  const extras = [...new Set([...(Array.isArray(marker.extras) ? marker.extras : []), extra])];
  notify('Instalando o navegador automático. Leva um instante.');
  try {
    await sync(extras, () => {});
    writeSetupDone({ dataDir, extras, ...(marker.appVersion ? { appVersion: marker.appVersion } : {}), ...(fs ? { fs } : {}) });
    notify('Navegador automático instalado.');
    return 'installed';
  } catch {
    notify('Não consegui instalar o navegador automático agora. Tente ligar de novo em Ajustes.');
    return 'failed';
  }
}

module.exports = { updateEngineIfNeeded, installExtraIfNeeded, extraMissing };
