'use strict';
// Why an old computer is slow, from what can be measured: the kind of disk and whether memory is short. Nothing here changes anything.
const nodePath = require('node:path');
const { item } = require('./scan-common');

const LOW_RAM_GB = 4.5;        // a "4 GB" computer reports about 3.7
const SWAP_USED_GB = 1;
const TIGHT_FREE_PCT = 20;     // less than this free right now: memory is tight

async function diskKind({ platform, exec, fs, sysBlock = '/sys/block' }) {
  try {
    if (platform === 'darwin') {
      const out = (await exec('diskutil', ['info', '/'])).stdout;
      const m = out.match(/Solid State:\s+(Yes|No)/i);
      return m ? (m[1].toLowerCase() === 'yes' ? 'ssd' : 'hdd') : null;
    }
    if (platform === 'linux') {
      const names = (await fs.readdir(sysBlock)).filter((n) => !/^(loop|ram|zram|dm-|sr|fd|md|nbd)/.test(n));
      let any = false, rotational = false;
      for (const n of names) {
        try {
          const v = (await fs.readFile(nodePath.join(sysBlock, n, 'queue', 'rotational'), 'utf8')).trim();
          any = true;
          if (v === '1') rotational = true;
        } catch { /* not a disk */ }
      }
      return any ? (rotational ? 'hdd' : 'ssd') : null;
    }
    if (platform === 'win32') {
      const out = (await exec('powershell', ['-NoProfile', '-NonInteractive', '-Command', 'Get-PhysicalDisk | Select-Object -ExpandProperty MediaType'])).stdout;
      const kinds = out.split(/\r?\n/).map((s) => s.trim().toUpperCase()).filter(Boolean);
      if (kinds.includes('HDD')) return 'hdd';
      return kinds.includes('SSD') ? 'ssd' : null;
    }
  } catch { /* could not tell */ }
  return null;
}

// GB of memory swapped out to the disk right now (null = could not tell)
async function swapUsedGb({ platform, exec, fs, procMeminfo = '/proc/meminfo' }) {
  try {
    if (platform === 'darwin') {
      const m = (await exec('sysctl', ['-n', 'vm.swapusage'])).stdout.match(/used\s*=\s*([\d.]+)([MG])/i);
      return m ? Number(m[1]) / (m[2].toUpperCase() === 'G' ? 1 : 1024) : null;
    }
    if (platform === 'linux') {
      const text = await fs.readFile(procMeminfo, 'utf8');
      const total = Number((text.match(/SwapTotal:\s+(\d+)/) || [])[1]);
      const free = Number((text.match(/SwapFree:\s+(\d+)/) || [])[1]);
      return Number.isFinite(total) && Number.isFinite(free) ? (total - free) / 1048576 : null;
    }
  } catch { /* could not tell */ }
  return null;
}

// Percent of memory that is free or reclaimable right now (null = could not tell). Swap in use alone does not say this: the system keeps old
// pages on the disk long after a busy moment is over.
async function memFreePct({ platform, exec, fs, procMeminfo = '/proc/meminfo' }) {
  try {
    if (platform === 'darwin') {
      const m = (await exec('memory_pressure', [])).stdout.match(/free percentage:\s*(\d+)%/i);
      return m ? Number(m[1]) : null;
    }
    if (platform === 'linux') {
      const text = await fs.readFile(procMeminfo, 'utf8');
      const total = Number((text.match(/MemTotal:\s+(\d+)/) || [])[1]);
      const avail = Number((text.match(/MemAvailable:\s+(\d+)/) || [])[1]);
      return total > 0 && Number.isFinite(avail) ? Math.round((avail / total) * 100) : null;
    }
  } catch { /* could not tell */ }
  return null;
}

// The three programs holding the most memory, as "Name (N MB)" (several processes of one program are added up)
async function topMemory({ platform, exec }) {
  if (platform !== 'darwin' && platform !== 'linux') return [];
  try {
    const rows = (await exec('ps', ['-axo', 'rss=,comm='])).stdout.split('\n').map((l) => l.trim().match(/^(\d+)\s+(.+)$/)).filter(Boolean);
    const by = new Map();
    for (const [, rss, comm] of rows) {
      const app = comm.match(/\/([^/]+)\.app\//);
      const name = (app ? app[1] : nodePath.basename(comm)).replace(/ Helper.*$/, '');
      by.set(name, (by.get(name) || 0) + Number(rss) / 1024);
    }
    return [...by].sort((a, b) => b[1] - a[1]).slice(0, 3).map(([n, mb]) => `${n} (${Math.round(mb)} MB)`);
  } catch { return []; }
}

// -> { items, lowEnd, disk, swapGb }
async function diagnose(deps) {
  const ramGb = deps.ramGb;
  const disk = await diskKind(deps);
  const swapGb = await swapUsedGb(deps);
  const freePct = await memFreePct(deps);
  const items = [];
  const tip = (id, label, detail) => items.push(item({ id: `tip:${id}`, kind: 'tip', group: 'diagnosis', label, detail }));
  if (disk === 'hdd') tip('hdd', 'O disco deste computador é um HD (mecânico)', 'Trocar por um SSD é a melhoria que mais muda a velocidade de um computador antigo, e nenhum programa de limpeza faz isso. Se o sistema novo foi instalado em cima de um HD, é isso que mais pesa.');
  if (typeof ramGb === 'number' && ramGb <= LOW_RAM_GB) tip('ram', `Pouca memória: ${ramGb} GB`, 'Com esse tanto o sistema novo disputa memória com tudo que está aberto. Fechar abas, programas em segundo plano e itens de inicialização é o que mais ajuda aqui.');
  const tight = freePct !== null ? freePct < TIGHT_FREE_PCT : (typeof ramGb === 'number' && ramGb <= LOW_RAM_GB);
  if (tight && (swapGb === null || swapGb >= SWAP_USED_GB || freePct !== null)) {
    const top = await topMemory(deps);
    tip('memory', `A memória está apertada agora${freePct !== null ? ` (só ${freePct}% livre)` : ''}`, `${top.length ? `Quem mais usa: ${top.join(', ')}. ` : ''}Feche o que você não está usando, começando por esses; é o que mais alivia. Os itens de "segundo plano" abaixo deixam o Chakmati pedir para fechar.`);
  } else if (swapGb !== null && swapGb >= SWAP_USED_GB) {
    tip('swap-old', `Sobrou memória guardada no disco (${swapGb.toFixed(1)} GB), mas sem aperto agora`, `Isso é resto de um momento em que a memória apertou antes${freePct !== null ? `; agora ${freePct}% está livre` : ''}. Não é a causa de lentidão neste instante. Reiniciar o computador zera isso; se ele está rápido, não precisa fazer nada.`);
  }
  const lowEnd = disk === 'hdd' || (typeof ramGb === 'number' && ramGb <= LOW_RAM_GB);
  return { items, lowEnd, disk, swapGb };
}

module.exports = { diagnose, diskKind, swapUsedGb, LOW_RAM_GB, SWAP_USED_GB };
