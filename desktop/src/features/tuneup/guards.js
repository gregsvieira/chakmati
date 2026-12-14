'use strict';
// What the cleaning may touch. Every path is checked again right before it is changed, against roots computed here, not against what the page said.
const nodePath = require('node:path');
const fsp = require('node:fs/promises');

const INSTALLER_EXT = new Set(['.dmg', '.pkg', '.iso', '.exe', '.msi', '.deb', '.rpm', '.appimage']);

// Programs and things that must never be offered to close, whatever they use: the system, this app, the model server, terminals and editors.
const PROTECTED = [
  'kernel_task', 'launchd', 'windowserver', 'loginwindow', 'finder', 'dock', 'systemuiserver', 'controlcenter', 'spotlight', 'mds', 'coreaudiod', 'bluetoothd',
  'systemd', 'xorg', 'xwayland', 'gnome-shell', 'plasmashell', 'kwin', 'pulseaudio', 'pipewire', 'dbus', 'sshd', 'gdm', 'lightdm',
  'explorer.exe', 'dwm.exe', 'csrss', 'winlogon', 'svchost', 'services.exe', 'lsass', 'system', 'registry', 'searchhost', 'taskhostw',
  'chakmati', 'electron', 'ollama', 'terminal', 'iterm', 'warp', 'code', 'cursor', 'claude', 'windsurf', 'idea', 'pycharm', 'webstorm', 'xcode', 'tmux', 'zsh', 'bash', 'fish', 'powershell', 'cmd.exe',
];

function isProtectedProcess(name) {
  const n = String(name || '').toLowerCase();
  return !n || PROTECTED.some((p) => n === p || n.includes(p));
}

function isInside(root, target) {
  const rel = nodePath.relative(root, target);
  return rel !== '' && !rel.startsWith('..') && !nodePath.isAbsolute(rel);
}

// The only places each kind of change may happen. `purge` deletes for real (regenerable files only), `trash` moves to the Trash, `startup` edits the start-up entries.
function allowedRoots(platform, home, env = {}) {
  const j = (...p) => nodePath.join(home, ...p);
  if (platform === 'darwin') {
    return {
      purge: [j('Library', 'Caches'), j('Library', 'Logs'), j('.npm', '_cacache'), j('.Trash')],
      trash: [j('Downloads'), j('Library', 'Application Support'), j('Library', 'Preferences'), j('Library', 'Saved Application State'), env.APPLICATIONS_DIR || '/Applications'],
      startup: [j('Library', 'LaunchAgents')],
    };
  }
  if (platform === 'win32') {
    const local = env.LOCALAPPDATA || j('AppData', 'Local');
    const roaming = env.APPDATA || j('AppData', 'Roaming');
    return {
      purge: [env.TEMP || j('AppData', 'Local', 'Temp'), nodePath.join(local, 'CrashDumps'), nodePath.join(local, 'Google', 'Chrome', 'User Data', 'Default', 'Cache'), nodePath.join(local, 'Microsoft', 'Edge', 'User Data', 'Default', 'Cache'), j('.npm', '_cacache')],
      trash: [j('Downloads'), local, roaming],
      startup: [],
    };
  }
  return {
    purge: [j('.cache'), j('.local', 'share', 'Trash'), j('.npm', '_cacache')],
    trash: [j('Downloads'), j('.config'), j('.local', 'share')],
    startup: [j('.config', 'autostart')],
  };
}

// A path is allowed when, after resolving the folders above it, it still lies inside one of the roots and is not itself a link.
async function allowed(kind, target, { platform, home, env, fs = fsp }) {
  const roots = allowedRoots(platform, home, env)[kind] || [];
  const abs = nodePath.resolve(target);
  const root = roots.find((r) => abs === r || isInside(r, abs));
  if (!root) return false;
  try {
    const realRoot = await fs.realpath(root);
    const realParent = await fs.realpath(nodePath.dirname(abs));
    if (!(realParent === realRoot || isInside(realRoot, realParent) || abs === root)) return false;
    const st = await fs.lstat(abs);
    return !st.isSymbolicLink();
  } catch { return false; }
}

module.exports = { INSTALLER_EXT, PROTECTED, isProtectedProcess, isInside, allowedRoots, allowed };
