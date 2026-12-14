'use strict';
// Visual effects that weigh on an old computer: animations and transparency. Each one is a fixed, named setting of the system (never a path or a
// command that came from the page); turning it off is verified by reading it back, and the previous value is kept so it can be undone.
const { idFor, item } = require('./scan-common');

const REG_PERSONALIZE = 'HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize';
const REG_ADVANCED = 'HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Explorer\\Advanced';
const REG_METRICS = 'HKCU\\Control Panel\\Desktop\\WindowMetrics';

const DEFS = Object.freeze({
  'mac-reduce-motion': { os: 'darwin', type: 'defaults', domain: 'com.apple.universalaccess', key: 'reduceMotion', desired: true,
    label: 'Reduzir movimento do sistema', detail: 'Troca as animações de tela por transições simples (o mesmo de Acessibilidade > Tela > Reduzir movimento). Se o macOS bloquear a mudança, eu aviso e você liga lá.' },
  'mac-reduce-transparency': { os: 'darwin', type: 'defaults', domain: 'com.apple.universalaccess', key: 'reduceTransparency', desired: true,
    label: 'Reduzir transparência', detail: 'Barras e janelas deixam de ser translúcidas, o que alivia a placa de vídeo (Acessibilidade > Tela > Reduzir transparência). Se o macOS bloquear a mudança, eu aviso e você liga lá.' },
  'mac-window-animations': { os: 'darwin', type: 'defaults', domain: 'NSGlobalDomain', key: 'NSAutomaticWindowAnimationsEnabled', desired: false,
    label: 'Sem animação ao abrir e fechar janelas', detail: 'Vale para os programas que você abrir a partir de agora.' },
  'win-transparency': { os: 'win32', type: 'reg', key: REG_PERSONALIZE, name: 'EnableTransparency', regType: 'REG_DWORD', desired: '0',
    label: 'Desligar a transparência', detail: 'Janelas e menu Iniciar deixam de ser translúcidos (Configurações > Personalização > Cores). Pode ser preciso entrar de novo no Windows para valer em tudo.' },
  'win-taskbar-animations': { os: 'win32', type: 'reg', key: REG_ADVANCED, name: 'TaskbarAnimations', regType: 'REG_DWORD', desired: '0',
    label: 'Sem animações na barra de tarefas', detail: 'Pode ser preciso entrar de novo no Windows para valer.' },
  'win-min-animate': { os: 'win32', type: 'reg', key: REG_METRICS, name: 'MinAnimate', regType: 'REG_SZ', desired: '0',
    label: 'Sem animação ao minimizar e maximizar', detail: 'Pode ser preciso entrar de novo no Windows para valer.' },
  'gnome-animations': { os: 'linux', type: 'gsettings', schema: 'org.gnome.desktop.interface', key: 'enable-animations', desired: false,
    label: 'Desligar as animações do GNOME', detail: 'Janelas e áreas de trabalho passam sem efeito. Vale na hora.' },
});

async function readValue(def, exec) {
  try {
    if (def.type === 'defaults') {
      const out = (await exec('defaults', ['read', def.domain, def.key])).stdout.trim();
      return out === '1' || out === '0' ? out : null;
    }
    if (def.type === 'gsettings') {
      const out = (await exec('gsettings', ['get', def.schema, def.key])).stdout.trim();
      return out === 'true' || out === 'false' ? out : null;
    }
    const out = (await exec('reg', ['query', def.key, '/v', def.name])).stdout;
    const m = out.match(new RegExp(`${def.name}\\s+(REG_\\w+)\\s+(.*)`, 'i'));
    if (!m) return null;
    const data = m[2].trim();
    return { regType: m[1], data: /^0x/i.test(data) ? String(parseInt(data, 16)) : data };
  } catch { return null; }
}

function isDesired(def, value) {
  if (value === null) return false;
  if (def.type === 'defaults') return value === (def.desired ? '1' : '0');
  if (def.type === 'gsettings') return value === String(def.desired);
  return value.data === def.desired;
}

// The settings that are still on (so there is something to turn off) on this computer.
async function list({ platform, exec }) {
  const out = [];
  for (const [id, def] of Object.entries(DEFS)) {
    if (def.os !== platform) continue;
    const value = await readValue(def, exec);
    if (def.type === 'gsettings' && value === null) continue;   // no GNOME here
    if (isDesired(def, value)) continue;
    out.push(item({ id: idFor('setting', id), kind: 'setting', group: 'effects', label: def.label, detail: def.detail, reversible: true, target: { def: id, prev: value } }));
  }
  return out;
}

async function write(def, exec, value) {   // value: what to put (the desired one, or a previous one); null = remove the setting we added
  if (def.type === 'defaults') {
    if (value === null) return exec('defaults', ['delete', def.domain, def.key]);
    return exec('defaults', ['write', def.domain, def.key, '-bool', value === '1' || value === true ? 'true' : 'false']);
  }
  if (def.type === 'gsettings') return exec('gsettings', ['set', def.schema, def.key, String(value)]);
  if (value === null) return exec('reg', ['delete', def.key, '/v', def.name, '/f']);
  const v = typeof value === 'object' ? value : { regType: def.regType, data: value };
  return exec('reg', ['add', def.key, '/v', def.name, '/t', v.regType, '/d', v.data, '/f']);
}

// -> { ok, prev } ; ok false when the system did not take the change (read back is not what was written)
async function turnOff(defId, { platform, exec }) {
  const def = DEFS[defId];
  if (!def || def.os !== platform) return { ok: false, reason: 'unknown' };
  const prev = await readValue(def, exec);
  await write(def, exec, def.type === 'defaults' ? (def.desired ? '1' : '0') : def.type === 'gsettings' ? String(def.desired) : def.desired);
  const after = await readValue(def, exec);
  return { ok: isDesired(def, after), prev };
}

async function restore(defId, prev, { platform, exec }) {
  const def = DEFS[defId];
  if (!def || def.os !== platform) return false;
  await write(def, exec, prev);
  return true;
}

module.exports = { DEFS, list, turnOff, restore, readValue, isDesired };
