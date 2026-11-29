'use strict';
// The public API of the engine feature: what the rest of the app may require. Everything else in this folder is private to it.
// (Getters, so the parts that need each other at run time never meet half-loaded.)
module.exports = {
  get cloudSetup() { return require('./cloud-setup'); },
  get cloudKey() { return require('./cloud-key'); },
  get client() { return require('./client'); },
  get errors() { return require('./errors'); },
  get launch() { return require('./launch'); },
  get ollama() { return require('./ollama'); },
  get service() { return require('./service'); },
};
