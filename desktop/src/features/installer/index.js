'use strict';
// The public API of the installer feature: what the rest of the app may require. Everything else in this folder is private to it.
// (Getters, so the parts that need each other at run time never meet half-loaded.)
module.exports = {
  get firstRun() { return require('./first-run'); },
  get upgrade() { return require('./upgrade'); },
  get engineSync() { return require('./engine-sync'); },
  get openSetup() { return require('./wizard').openSetup; },
  // the speech-recognition model this computer should run ("small", "base" or null: the microphone is not suggested here)
  get speechModel() { return () => require('./tiers').speechModel(require('./hardware').readHardware()); },
};
