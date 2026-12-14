'use strict';
// Why an old computer is slow, from what can be measured: the kind of disk and whether memory is short. Nothing here changes anything.
const nodePath = require('node:path');
const { item } = require('./scan-common');

const LOW_RAM_GB = 4.5;        // a "4 GB" computer reports about 3.7
const SWAP_USED_GB = 1;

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

// -> { items, lowEnd, disk, swapGb }
async function diagnose(deps) {
  const ramGb = deps.ramGb;
  const disk = await diskKind(deps);
  const swapGb = await swapUsedGb(deps);
  const items = [];
  const tip = (id, label, detail) => items.push(item({ id: `tip:${id}`, kind: 'tip', group: 'diagnosis', label, detail }));
  if (disk === 'hdd') tip('hdd', 'O disco deste computador é um HD (mecânico)', 'Trocar por um SSD é a melhoria que mais muda a velocidade de um computador antigo, e nenhum programa de limpeza faz isso. Se o sistema novo foi instalado em cima de um HD, é isso que mais pesa.');
  if (typeof ramGb === 'number' && ramGb <= LOW_RAM_GB) tip('ram', `Pouca memória: ${ramGb} GB`, 'Com esse tanto o sistema novo disputa memória com tudo que está aberto. Fechar abas, programas em segundo plano e itens de inicialização é o que mais ajuda aqui.');
  if (swapGb !== null && swapGb >= SWAP_USED_GB) tip('swap', `O sistema está usando o disco como memória (${swapGb.toFixed(1)} GB)`, 'É sinal de que a memória está curta agora: tudo fica lento porque parte dela vive no disco. Feche o que não precisa e veja os itens de segundo plano abaixo.');
  const lowEnd = disk === 'hdd' || (typeof ramGb === 'number' && ramGb <= LOW_RAM_GB);
  return { items, lowEnd, disk, swapGb };
}

module.exports = { diagnose, diskKind, swapUsedGb, LOW_RAM_GB, SWAP_USED_GB };
