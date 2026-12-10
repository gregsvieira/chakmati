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

module.exports = { updateEngineIfNeeded };
