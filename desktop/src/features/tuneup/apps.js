'use strict';
// Programs that take room and may not be used any more, and the pieces of the system cache that only the system itself should clean.
// Programs are never removed by a script: on macOS they go to the Trash (reversible), on Windows and Linux the person is taken to the system's own screen.
const nodePath = require('node:path');
const fsp = require('node:fs/promises');
const { DAY, dirStats, lstatOrNull } = require('./fsutil');
const { idFor, item } = require('./scan-common');
const { sizeText } = require('./model');

const MIN_UNUSED_DAYS = 180;
const MIN_APP_BYTES = 100 * 1048576;
const MAX_CHECKED_APPS = 60;
const FREE_APPLE_APPS = ['GarageBand.app', 'iMovie.app', 'Keynote.app', 'Pages.app', 'Numbers.app'];   // separate downloads from the App Store, not part of the system
const OWN = /chakmati|ollama/i;

// The screens the person can be taken to. Fixed: nothing from the page decides the address.
const OPEN_TARGETS = Object.freeze({
  'win-apps': { url: 'ms-settings:appsfeatures', os: 'win32', label: 'Abrir "Aplicativos instalados" do Windows', detail: 'Lá você desinstala o que não usa, pelo desinstalador do próprio Windows. O Chakmati não remove programas por script.' },
  'win-storage': { url: 'ms-settings:storagesense', os: 'win32', label: 'Abrir o Armazenamento do Windows (Sensor de Armazenamento)', detail: 'Em "Arquivos temporários" o Windows limpa sozinho o que sobrou de atualizações e instalações anteriores, coisa que só ele pode apagar com segurança.' },
});

const GB = 1024 ** 3;

async function macApps({ fs = fsp, exec, now, appsDir = '/Applications' }) {   // appsDir: the tests point it at a folder of their own
  let entries;
  try { entries = (await fs.readdir(appsDir)).filter((n) => n.endsWith('.app') && !OWN.test(n)); } catch { return []; }
  const out = [];
  for (const name of entries.filter((n) => FREE_APPLE_APPS.includes(n))) {
    const full = nodePath.join(appsDir, name);
    const { bytes } = await dirStats(full, { fs, now });
    if (!bytes) continue;
    out.push(item({ id: idFor('trash', full), kind: 'trash', group: 'apps', label: name.replace(/\.app$/, ''), detail: 'App gratuito da Apple, baixado da App Store: se precisar, baixa de novo. Vai para a Lixeira.', bytes, reversible: true, risk: 'medium', target: { path: full } }));
  }
  const unused = [];
  for (const name of entries.filter((n) => !FREE_APPLE_APPS.includes(n)).slice(0, MAX_CHECKED_APPS)) {
    const full = nodePath.join(appsDir, name);
    let last = null;
    try {
      const raw = (await exec('mdls', ['-name', 'kMDItemLastUsedDate', '-raw', full])).stdout.trim();
      const t = Date.parse(raw.replace(' +0000', 'Z').replace(' ', 'T'));
      last = Number.isFinite(t) ? t : null;
    } catch { /* unknown */ }
    const st = await lstatOrNull(fs, full);
    const since = last ?? (st && st.mtimeMs);
    if (!since || now - since < MIN_UNUSED_DAYS * DAY) continue;
    unused.push({ name, full, days: Math.floor((now - since) / DAY), known: last !== null });
  }
  for (const u of unused) {
    const { bytes } = await dirStats(u.full, { fs, now });
    if (bytes < MIN_APP_BYTES) continue;
    out.push(item({ id: idFor('trash', u.full), kind: 'trash', group: 'apps', label: u.name.replace(/\.app$/, ''), detail: `Sem abrir há ${u.days} dias${u.known ? '' : ' (sem registro de uso: contado desde a instalação)'}. Vai para a Lixeira; você pode trazer de volta.`, bytes, reversible: true, risk: 'medium', target: { path: u.full } }));
  }
  return out.sort((a, b) => b.bytes - a.bytes).slice(0, 15);
}

function parseCsvApps(stdout) {
  const rows = [];
  for (const line of String(stdout).split(/\r?\n/)) {
    const m = line.match(/^"(.+)","(\d+)"$/);
    if (m && Number(m[2]) > 0) rows.push({ name: m[1], bytes: Number(m[2]) * 1024 });   // EstimatedSize is in KB
  }
  return rows;
}

async function winApps({ exec }) {
  const ps = 'Get-ItemProperty HKLM:\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\*, HKLM:\\Software\\WOW6432Node\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\*, HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\* | Where-Object { $_.DisplayName -and $_.EstimatedSize } | Sort-Object EstimatedSize -Descending | Select-Object -First 12 DisplayName, EstimatedSize | ConvertTo-Csv -NoTypeInformation';
  let rows = [];
  try { rows = parseCsvApps((await exec('powershell', ['-NoProfile', '-NonInteractive', '-Command', ps])).stdout); } catch { /* none */ }
  const seen = new Set();
  const out = rows.filter((r) => !seen.has(r.name) && seen.add(r.name)).slice(0, 10).map((r) => item({
    id: `tip:app:${idFor('app', r.name)}`, kind: 'tip', group: 'apps', label: r.name, detail: `Ocupa cerca de ${sizeText(r.bytes)}. Se você não usa, desinstale pela tela do Windows (botão abaixo).`,
  }));
  if (out.length) out.push(openItem('win-apps', 'apps'));
  return out;
}

function openItem(id, group) {
  const t = OPEN_TARGETS[id];
  return item({ id: idFor('open', id), kind: 'open', group, label: t.label, detail: t.detail, reversible: true, target: { open: id } });
}

async function winSystem({ fs = fsp, env = {}, exec }) {
  const drive = env.SystemDrive || 'C:';
  const out = [];
  const old = nodePath.join(drive, 'Windows.old');
  const st = await lstatOrNull(fs, old);
  if (st && st.isDirectory()) {
    const { bytes } = await dirStats(old, { fs });
    if (bytes) out.push(item({ id: 'tip:windows-old', kind: 'tip', group: 'space', label: `Windows.old ocupa ${sizeText(bytes)}`, detail: 'É a cópia do Windows de antes da atualização. O Windows apaga sozinho depois de uns dias; para apagar já, use o botão do Armazenamento abaixo (Arquivos temporários > Instalações anteriores do Windows). Depois disso não dá para voltar ao Windows antigo.' }));
  }
  const hib = await lstatOrNull(fs, nodePath.join(drive, 'hiberfil.sys'));
  if (hib && hib.size > 0) out.push(item({ id: 'tip:hiberfil', kind: 'tip', group: 'space', label: `O arquivo de hibernação ocupa ${sizeText(hib.size)}`, detail: 'Se você nunca usa Hibernar, pode liberar esse espaço: abra o Prompt de Comando como administrador e rode  powercfg /hibernate off  (o Chakmati não roda comandos de administrador). Isso também desliga a inicialização rápida.' }));
  out.push(openItem('win-storage', 'space'));
  return out;
}

async function linuxApps({ exec, lowEnd }) {
  const out = [];
  if (lowEnd) {
    try {
      await exec('snap', ['list']);
      out.push(item({ id: 'tip:snap', kind: 'tip', group: 'apps', label: 'Snap pesa em computador com pouca memória', detail: 'Programas em Snap abrem mais devagar e usam mais memória. Se algum que você usa tem versão normal (apt) ou Flatpak, vale trocar. Remover o Snap inteiro exige administrador: faça no terminal, sabendo o que depende dele.' }));
    } catch { /* no snap */ }
  }
  try {
    const rows = (await exec('dpkg-query', ['-Wf', '${Installed-Size}\t${Package}\n'])).stdout.split('\n').map((l) => l.split('\t')).filter((p) => p.length === 2 && Number(p[0]) > 0)
      .map((p) => ({ name: p[1], bytes: Number(p[0]) * 1024 })).sort((a, b) => b.bytes - a.bytes).slice(0, 10);
    if (rows.length) out.push(item({ id: 'tip:big-packages', kind: 'tip', group: 'apps', label: 'Maiores pacotes instalados', detail: `${rows.map((r) => `${r.name} (${sizeText(r.bytes)})`).join(', ')}. Para tirar um que você não usa: sudo apt remove NOME (administrador; o Chakmati não roda isso).` }));
  } catch { /* not a Debian-based system */ }
  return out;
}

async function appItems(deps) {
  if (deps.platform === 'darwin') return macApps(deps);
  if (deps.platform === 'win32') return [...await winApps(deps), ...await winSystem(deps)];
  if (deps.platform === 'linux') return linuxApps(deps);
  return [];
}

module.exports = { appItems, OPEN_TARGETS, FREE_APPLE_APPS, parseCsvApps, GB };
