'use strict';
// Looks at this computer and lists what could be improved, each with its size and its risk. It only reads.
const nodeOs = require('node:os');
const nodeFs = require('node:fs');
const fsp = require('node:fs/promises');
const { execFile } = require('node:child_process');
const { scanDarwin } = require('./scan-darwin');
const { scanLinux } = require('./scan-linux');
const { scanWin32 } = require('./scan-win32');
const effects = require('./effects');
const { diagnose } = require('./diagnose');
const { appItems } = require('./apps');

const GB = 1024 ** 3;
const UPTIME_TIP_DAYS = 14;
const LOW_DISK = 0.1;

const run = (file, args) => new Promise((resolve, reject) => {
  execFile(file, args, { timeout: 15000, maxBuffer: 8 * 1024 * 1024, windowsHide: true }, (err, stdout) => (err ? reject(err) : resolve({ stdout: String(stdout) })));
});

function defaults() {
  return {
    platform: process.platform, home: nodeOs.homedir(), env: process.env, fs: fsp, exec: run, now: Date.now(), username: nodeOs.userInfo().username,
    selfPids: [process.pid, process.ppid], ramGb: nodeOs.totalmem() / GB, uptimeSec: nodeOs.uptime(), disk: () => { const s = nodeFs.statfsSync(nodeOs.homedir()); return { totalGb: Number(s.blocks) * Number(s.bsize) / GB, freeGb: Number(s.bavail) * Number(s.bsize) / GB }; },
  };
}

// Hints that carry no action: the person does them (or not). Nothing here is run.
function tips({ platform, uptimeSec, disk }) {
  const out = [];
  try {
    const d = disk();
    if (d.totalGb && d.freeGb / d.totalGb < LOW_DISK) out.push({ id: 'tip:disk', kind: 'tip', group: 'tips', label: 'Pouco espaço livre no disco', detail: `Só ${d.freeGb.toFixed(1)} GB livres de ${d.totalGb.toFixed(0)} GB. Disco quase cheio deixa o computador lento: libere espaço com os itens acima.` });
  } catch { /* could not measure */ }
  if (uptimeSec / 86400 > UPTIME_TIP_DAYS) out.push({ id: 'tip:uptime', kind: 'tip', group: 'tips', label: 'Reiniciar o computador', detail: `Está ligado há ${Math.floor(uptimeSec / 86400)} dias seguidos. Reiniciar libera memória e termina atualizações pendentes.` });
  if (platform === 'linux') out.push({ id: 'tip:apt', kind: 'tip', group: 'tips', label: 'Pacotes que sobraram (precisa de administrador)', detail: 'O Chakmati não roda comandos de administrador. Se quiser, rode você mesmo no terminal: sudo apt autoremove --purge && sudo journalctl --vacuum-time=14d' });
  if (platform === 'win32') out.push({ id: 'tip:storage', kind: 'tip', group: 'tips', label: 'Limpeza do Windows', detail: 'Configurações > Sistema > Armazenamento > Arquivos temporários limpa também o que exige administrador.' });
  if (platform === 'darwin') out.push({ id: 'tip:login', kind: 'tip', group: 'tips', label: 'Itens de início de sessão', detail: 'Ajustes do Sistema > Geral > Itens de Início de Sessão mostra os programas que abrem junto com o Mac e não aparecem acima.' });
  return out;
}

// -> the list of items (with `target`, which never leaves the main process)
async function scan(over = {}) {
  const deps = { ...defaults(), ...over };
  const scanner = { darwin: scanDarwin, linux: scanLinux, win32: scanWin32 }[deps.platform];
  const found = scanner ? await scanner(deps) : [];
  const why = await diagnose(deps);   // what makes this computer slow, from what can be measured
  const more = [...await effects.list(deps), ...await appItems({ ...deps, lowEnd: why.lowEnd })];
  return [...why.items, ...found, ...more, ...tips(deps)];
}

// What the page gets: everything but the targets.
const publicItem = ({ target, ...rest }) => rest; // eslint-disable-line no-unused-vars

module.exports = { scan, publicItem, tips, run, defaults };
