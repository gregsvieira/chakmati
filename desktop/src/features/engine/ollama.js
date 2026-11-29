'use strict';
// Starts Ollama (the program that runs the model) when it is installed but not running, so the person does not have to open it first.
// The app never installs it: it only runs the `ollama serve` that is already on the computer, and only talks to it on this computer.
const { spawn: nodeSpawn } = require('node:child_process');
const nodeFs = require('node:fs');
const path = require('node:path');
const { assertLoopback } = require('./client');

const OLLAMA_URL = 'http://127.0.0.1:11434';

// Where the Ollama installers put the program, per system. Last resort (not listed): the "ollama" on the PATH.
function ollamaCandidates({ platform = process.platform, env = process.env } = {}) {
  if (platform === 'win32') return env.LOCALAPPDATA ? [path.win32.join(env.LOCALAPPDATA, 'Programs', 'Ollama', 'ollama.exe')] : [];
  if (platform === 'darwin') return ['/Applications/Ollama.app/Contents/Resources/ollama', '/opt/homebrew/bin/ollama', '/usr/local/bin/ollama'];
  return ['/usr/local/bin/ollama', '/usr/bin/ollama'];
}

async function isUp(fetchFn, baseUrl) {
  try { return (await fetchFn(`${baseUrl}/api/version`, { signal: AbortSignal.timeout(2000) })).ok === true; } catch { return false; }
}

// 'running' (it already was), 'started' (it answers now), 'missing' (not installed), 'not-ready' (started, did not answer in time).
async function ensureOllama({
  fetchFn = fetch, spawnFn = nodeSpawn, exists = nodeFs.existsSync, platform = process.platform, env = process.env,
  sleep = (ms) => new Promise((r) => setTimeout(r, ms)), tries = 15, intervalMs = 1000, baseUrl = OLLAMA_URL,
} = {}) {
  assertLoopback(baseUrl);
  if (await isUp(fetchFn, baseUrl)) return 'running';

  const command = ollamaCandidates({ platform, env }).find((p) => exists(p)) || 'ollama';
  let spawnFailed = false;
  try {
    const child = spawnFn(command, ['serve'], { detached: true, stdio: 'ignore', windowsHide: true });
    child.on('error', () => { spawnFailed = true; });
    child.unref();
  } catch { return 'missing'; }

  for (let i = 0; i < tries; i += 1) {
    await sleep(intervalMs);
    if (spawnFailed) return 'missing';
    if (await isUp(fetchFn, baseUrl)) return 'started';
  }
  return spawnFailed ? 'missing' : 'not-ready';
}

module.exports = { OLLAMA_URL, ollamaCandidates, ensureOllama };
