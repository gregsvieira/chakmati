'use strict';
// Reading a folder without ever following a symbolic link: a link inside a cache folder must not lead the cleaning anywhere else.
const nodePath = require('node:path');
const fsp = require('node:fs/promises');

const DAY = 24 * 3600 * 1000;
const MAX_ENTRIES = 300000;   // a folder bigger than this is measured by what was read (flagged partial) instead of freezing the app

async function lstatOrNull(fs, p) {
  try { return await fs.lstat(p); } catch { return null; }
}

// -> { bytes, files, partial, newestMs } for the regular files under `root` (older than `olderThanDays` when given). Links count as nothing.
// `newestMs` is the latest change of ANY file there, counted or not: a folder with a file touched today is in use.
async function dirStats(root, { fs = fsp, now = Date.now(), olderThanDays = 0, skipTop = () => false } = {}) {
  const limit = now - olderThanDays * DAY;
  let bytes = 0, files = 0, seen = 0, partial = false, newestMs = 0;
  const stack = [[root, true]];
  while (stack.length) {
    const [dir, top] = stack.pop();
    let entries;
    try { entries = await fs.readdir(dir, { withFileTypes: true }); } catch { continue; }
    for (const e of entries) {
      if (++seen > MAX_ENTRIES) { partial = true; return { bytes, files, partial, newestMs }; }
      if (top && skipTop(e.name)) continue;
      const full = nodePath.join(dir, e.name);
      if (e.isSymbolicLink()) continue;
      if (e.isDirectory()) { stack.push([full, false]); continue; }
      const st = await lstatOrNull(fs, full);
      if (!st || !st.isFile()) continue;
      newestMs = Math.max(newestMs, st.mtimeMs);
      if (olderThanDays && st.mtimeMs > limit) continue;
      bytes += st.size;
      files += 1;
    }
  }
  return { bytes, files, partial, newestMs };
}

// Removes the regular files (and the folders left empty) under `root` that are older than `olderThanDays`; never the folder itself, never a link target.
// -> { bytes, files, skipped }
async function purgeDir(root, { fs = fsp, now = Date.now(), olderThanDays = 0, skipTop = () => false } = {}) {
  const limit = now - olderThanDays * DAY;
  let bytes = 0, files = 0, skipped = 0;
  async function walk(dir, top) {
    let entries;
    try { entries = await fs.readdir(dir, { withFileTypes: true }); } catch { skipped += 1; return true; }
    let empty = true;
    for (const e of entries) {
      if (top && skipTop(e.name)) { empty = false; continue; }
      const full = nodePath.join(dir, e.name);
      if (e.isSymbolicLink()) {   // the link itself is not ours to follow; removing only the link is safe but unnecessary: leave it
        empty = false;
        continue;
      }
      if (e.isDirectory()) {
        const gone = await walk(full, false);
        if (gone) { try { await fs.rmdir(full); } catch { empty = false; } } else empty = false;
        continue;
      }
      const st = await lstatOrNull(fs, full);
      if (!st || !st.isFile() || (olderThanDays && st.mtimeMs > limit)) { empty = false; continue; }
      try { await fs.unlink(full); bytes += st.size; files += 1; } catch { skipped += 1; empty = false; }
    }
    return empty;
  }
  await walk(root, true);
  return { bytes, files, skipped };
}

// A matcher of top-level names to leave alone; the list stays on the function so it can be saved with the item and rebuilt.
function skipNames(names) {
  const lower = names.map((n) => n.toLowerCase());
  const fn = (name) => lower.some((n) => String(name).toLowerCase().includes(n));
  fn.names = names;
  return fn;
}

module.exports = { skipNames, DAY, dirStats, purgeDir, lstatOrNull };
