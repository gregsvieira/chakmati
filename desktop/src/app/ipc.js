'use strict';
// Registers every feature's IPC handlers. Every input is validated by the handler that receives it.
const widgetIpc = require('../features/widget').ipc;
const panelIpc = require('../features/panel').ipc;
const whatsappIpc = require('../features/whatsapp').ipc;
const homeIpc = require('../features/home').ipc;
const cloudIpc = require('../features/cloud').ipc;
const autochatIpc = require('../features/autochat').ipc;
const voiceIpc = require('../features/voice').ipc;
const approvalsIpc = require('../features/approvals').ipc;
const filesIpc = require('../features/files').ipc;
const tuneupIpc = require('../features/tuneup').ipc;

function registerIpc() {
  widgetIpc.register();
  panelIpc.register();
  whatsappIpc.register();
  homeIpc.register();
  cloudIpc.register();
  autochatIpc.register();
  voiceIpc.register();
  approvalsIpc.register();
  filesIpc.register();
  tuneupIpc.register();
}

module.exports = { registerIpc };
