#!/usr/bin/env node
'use strict';
// Read-only verifier for @unfortunatelyhuman_. It cannot edit or upload to YouTube.
// Keep startup failures useful without exposing credential values or requiring log-file navigation.
process.on('uncaughtException', error => {
  console.error('ERROR: Verifier startup failed: ' + String(error?.message || 'unknown error').replace(/[\r\n]/g, ' ').slice(0, 160));
  process.exitCode = 1;
});
process.on('unhandledRejection', error => {
  console.error('ERROR: Verifier startup failed: ' + String(error?.message || error || 'unknown error').replace(/[\r\n]/g, ' ').slice(0, 160));
  process.exitCode = 1;
});
const fs = require('fs');
const path = require('path');
const os = require('os');
const http = require('http');
const crypto = require('crypto');
const cp = require('child_process');
const APP_DIR = process.env.OWNER_VERIFIER_APP ? path.resolve(process.env.OWNER_VERIFIER_APP) : __dirname;

// V8 accepts an installer-selected, fresh per-attempt state root. This avoids
// ever overwriting a stale Windows ACL from an earlier failed installation.
const CLI_ARGS = process.argv.slice(2);
let runtimeArgs = [...CLI_ARGS];
let homeOverride = null;
if (runtimeArgs[0] === '--home') {
  homeOverride = runtimeArgs[1];
  runtimeArgs = runtimeArgs.slice(2);
  if (!homeOverride || !path.isAbsolute(homeOverride) || homeOverride.includes('\0')) {
    throw Error('V8 local state path is invalid');
  }
}
const HOME = homeOverride || path.join(process.env.LOCALAPPDATA || path.join(os.homedir(), 'AppData', 'Local'), 'UnfortunatelyHumanVerifierV8');
const CLIENT = path.join(HOME, 'client.dpapi');
const DRIVE_TOKEN = path.join(HOME, 'drive.dpapi');
const YT_TOKEN = path.join(HOME, 'youtube.dpapi');
const CONFIG = path.join(HOME, 'config.json');
const LOG = path.join(HOME, 'verifier.log');
const LOCK = path.join(HOME, 'poll.lock');
const EXPECTED_HANDLE = '@unfortunatelyhuman_';
const DRIVE = 'https://www.googleapis.com/drive/v3';
const YT = 'https://www.googleapis.com/youtube/v3';
const DRIVE_SCOPES = ['https://www.googleapis.com/auth/drive.file'];
const YT_SCOPES = ['https://www.googleapis.com/auth/youtube.readonly'];
fs.mkdirSync(HOME, {recursive: true});

function loadConfig() {
  if (!fs.existsSync(CONFIG)) return null;
  try { return JSON.parse(fs.readFileSync(CONFIG, 'utf8')); }
  catch { throw Error('Local verifier configuration is corrupt; refusing to replace identity state'); }
}
function validateConfig(config) {
  if (config && (config.version !== 1 || config.expectedHandle !== EXPECTED_HANDLE || !/^[a-f0-9]{16}$/.test(String(config.bridgeCode || '')))) {
    throw Error('Local identity configuration is invalid; refusing to replace it');
  }
  return config;
}
function write(file, value) {
  const temp = file + '.tmp';
  fs.writeFileSync(temp, JSON.stringify(value, null, 2), {mode: 0o600});
  fs.renameSync(temp, file);
}
function note(message) {
  const safe = String(message).replace(/[\r\n]/g, ' ').slice(0, 240);
  fs.appendFileSync(LOG, new Date().toISOString() + ' ' + safe + '\n', {mode: 0o600});
  console.log(safe);
}
function dpapi(mode, input) {
  const script = path.join(APP_DIR, 'dpapi.ps1');
  const result = cp.spawnSync('powershell.exe', ['-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', script, mode], {
    input, encoding: 'utf8', timeout: 20000, windowsHide: true, maxBuffer: 1024 * 1024
  });
  if (result.status !== 0) throw Error('Windows credential protection failed');
  return result.stdout.trim();
}
function protectFile(file, value) { fs.writeFileSync(file, dpapi('protect', JSON.stringify(value)), {mode: 0o600}); }
function unprotectFile(file) {
  if (!fs.existsSync(file)) throw Error('Local encrypted authorization is missing; run setup');
  try { return JSON.parse(dpapi('unprotect', fs.readFileSync(file, 'utf8'))); }
  catch { throw Error('Local encrypted authorization cannot be opened by this Windows user'); }
}
function client() {
  const value = unprotectFile(CLIENT).installed;
  if (!value?.client_id) throw Error('Encrypted Desktop OAuth client is invalid');
  return value;
}
async function jsonFetch(url, options = {}) {
  const response = await fetch(url, options);
  const text = await response.text();
  let data; try { data = JSON.parse(text); } catch { data = {}; }
  if (!response.ok) throw Error('Google API HTTP ' + response.status + ': ' + String(data?.error?.message || data?.error_description || response.status).slice(0, 120));
  return data;
}
async function refresh(file) {
  const token = unprotectFile(file);
  if (token.access_token && Date.now() < Number(token.expiry) - 90000) return token.access_token;
  if (!token.refresh_token) throw Error('Refresh authorization missing; run setup again');
  const oauth = client();
  const body = new URLSearchParams({client_id: oauth.client_id, client_secret: oauth.client_secret || '', refresh_token: token.refresh_token, grant_type: 'refresh_token'});
  const next = await jsonFetch('https://oauth2.googleapis.com/token', {method: 'POST', headers: {'Content-Type': 'application/x-www-form-urlencoded'}, body});
  protectFile(file, {...token, ...next, refresh_token: token.refresh_token, expiry: Date.now() + Number(next.expires_in || 3600) * 1000});
  return next.access_token;
}
async function api(tokenFile, base, uri, method = 'GET', body = null) {
  if (method !== 'GET' && base === YT) throw Error('YouTube verifier is read-only');
  const headers = {Authorization: 'Bearer ' + await refresh(tokenFile)};
  if (body !== null) headers['Content-Type'] = 'application/json';
  return jsonFetch(base + uri, {method, headers, body: body === null ? undefined : JSON.stringify(body)});
}
async function driveGet(id) { return api(DRIVE_TOKEN, DRIVE, '/files/' + encodeURIComponent(id) + '?alt=media'); }
async function driveWrite(id, value) {
  const token = await refresh(DRIVE_TOKEN);
  return jsonFetch('https://www.googleapis.com/upload/drive/v3/files/' + encodeURIComponent(id) + '?uploadType=media', {
    method: 'PATCH', headers: {Authorization: 'Bearer ' + token, 'Content-Type': 'application/json'}, body: JSON.stringify(value)
  });
}
async function driveCreate(name, value) {
  const metadata = await api(DRIVE_TOKEN, DRIVE, '/files?fields=id,name', 'POST', {name, mimeType: 'application/json'});
  await driveWrite(metadata.id, value);
  return metadata.id;
}
async function oauth(scopes, tokenFile, label) {
  const oauthClient = client();
  const verifier = crypto.randomBytes(48).toString('base64url');
  const challenge = crypto.createHash('sha256').update(verifier).digest('base64url');
  const state = crypto.randomBytes(24).toString('hex');
  let server;
  const codePromise = new Promise((resolve, reject) => {
    server = http.createServer((request, response) => {
      const url = new URL(request.url, 'http://127.0.0.1');
      if (url.pathname !== '/oauth') { response.writeHead(404).end(); return; }
      if (url.searchParams.get('state') !== state) { response.writeHead(400).end('Wrong state'); return; }
      if (url.searchParams.has('error')) { response.writeHead(400).end('Authorization declined'); reject(Error('Authorization declined')); return; }
      const code = url.searchParams.get('code');
      if (!code) { response.writeHead(400).end('Missing code'); return; }
      response.writeHead(200, {'Content-Type': 'text/html'}).end('<h2>Verified. Return to the setup window.</h2>');
      resolve(code);
    });
    server.on('error', reject);
    server.listen(0, '127.0.0.1');
  });
  try {
    await new Promise((resolve, reject) => { if (server.listening) resolve(); else { server.once('listening', resolve); server.once('error', reject); } });
    const redirect = 'http://127.0.0.1:' + server.address().port + '/oauth';
    const url = new URL('https://accounts.google.com/o/oauth2/v2/auth');
    for (const [key, value] of Object.entries({client_id: oauthClient.client_id, redirect_uri: redirect, response_type: 'code', scope: scopes.join(' '), access_type: 'offline', prompt: 'consent select_account', state, code_challenge: challenge, code_challenge_method: 'S256'})) url.searchParams.set(key, value);
    // Invoke the Windows URL handler directly; do not interpolate the URL into a shell command.
    const launched = cp.spawnSync('rundll32.exe', ['url.dll,FileProtocolHandler', url.toString()], {stdio: 'ignore', windowsHide: true, timeout: 10000});
    if (launched.error || launched.status !== 0) throw Error('Could not open the Google authorization page');
    note('Google authorization opened: ' + label + '. Choose the correct account/channel.');
    const code = await Promise.race([codePromise, new Promise((_, reject) => setTimeout(() => reject(Error('Authorization timed out')), 300000))]);
    const body = new URLSearchParams({code, client_id: oauthClient.client_id, client_secret: oauthClient.client_secret || '', code_verifier: verifier, redirect_uri: redirect, grant_type: 'authorization_code'});
    const token = await jsonFetch('https://oauth2.googleapis.com/token', {method: 'POST', headers: {'Content-Type': 'application/x-www-form-urlencoded'}, body});
    if (!token.refresh_token) throw Error('Offline refresh authorization missing');
    const grant = await jsonFetch('https://oauth2.googleapis.com/tokeninfo?access_token=' + encodeURIComponent(token.access_token));
    const grantedScopes = String(grant.scope || token.scope || '').split(/\s+/).filter(Boolean);
    if (!scopes.every(scope => grantedScopes.includes(scope)) || grantedScopes.some(scope => !scopes.includes(scope))) {
      throw Error('Google returned an unexpected OAuth scope; authorization was refused');
    }
    protectFile(tokenFile, {...token, scope: grantedScopes.join(' '), expiry: Date.now() + Number(token.expires_in || 3600) * 1000});
  } finally { if (server) server.close(); }
}
function normalizedHandle(value) {
  const text = String(value || '').trim().toLowerCase();
  return text && !text.startsWith('@') ? '@' + text : text;
}
async function channel(tokenFile = YT_TOKEN) {
  const result = await api(tokenFile, YT, '/channels?part=snippet,contentDetails,statistics&mine=true');
  const item = result.items?.[0];
  if (!item) throw Error('Authorized Google account exposes no YouTube channel');
  return item;
}
function verifyChannel(item, pinnedId = null) {
  const handle = normalizedHandle(item?.snippet?.customUrl);
  if (!/^UC[A-Za-z0-9_-]{22}$/.test(String(item?.id || '')) || handle !== EXPECTED_HANDLE) throw Error('Wrong channel selected; expected ' + EXPECTED_HANDLE);
  if (pinnedId && item.id !== pinnedId) throw Error('Channel identity changed; verifier is held');
  return {channelId: item.id, channelTitle: item.snippet?.title || '', handle};
}
async function recentUploads(item) {
  const playlist = item.contentDetails?.relatedPlaylists?.uploads;
  if (!playlist) return [];
  const listing = await api(YT_TOKEN, YT, '/playlistItems?part=contentDetails&playlistId=' + encodeURIComponent(playlist) + '&maxResults=25');
  const ids = (listing.items || []).map(row => row.contentDetails?.videoId).filter(Boolean);
  if (!ids.length) return [];
  const videos = await api(YT_TOKEN, YT, '/videos?part=snippet,status&id=' + encodeURIComponent(ids.join(',')));
  return (videos.items || []).map(video => ({id: video.id, title: video.snippet?.title || '', privacy: video.status?.privacyStatus || null, publishAt: video.status?.publishAt || null}));
}
async function setup(clientPath) {
  if (!fs.existsSync(clientPath)) throw Error('Desktop OAuth JSON not found');
  const raw = JSON.parse(fs.readFileSync(clientPath, 'utf8'));
  if (!raw.installed?.client_id) throw Error('Select an installed-type Desktop OAuth JSON');
  if (fs.existsSync(CLIENT)) {
    const currentId = client().client_id;
    if (currentId !== raw.installed.client_id) throw Error('A different OAuth client is already pinned; remove the verifier before replacing it');
  }
  protectFile(CLIENT, raw);
  let config = validateConfig(loadConfig());
  if (!config) config = {version: 1, bridgeCode: crypto.randomBytes(8).toString('hex'), statusFileId: null, channelId: null, expectedHandle: EXPECTED_HANDLE};
  if (!config.statusFileId) {
    await oauth(DRIVE_SCOPES, DRIVE_TOKEN, 'private Drive status file');
    config.statusFileId = await driveCreate('UnfortunatelyHuman-verifier-' + config.bridgeCode + '.json', {version: 1, bridgeCode: config.bridgeCode, ready: false});
    write(CONFIG, config); // Persist recovery state before the separate YouTube authorization.
  } else { await driveGet(config.statusFileId); }
  const stagedYouTubeToken = YT_TOKEN + '.next';
  try {
    await oauth(YT_SCOPES, stagedYouTubeToken, 'read-only ' + EXPECTED_HANDLE + ' verification');
    const item = await channel(stagedYouTubeToken);
    const verified = verifyChannel(item, config.channelId);
    protectFile(YT_TOKEN, unprotectFile(stagedYouTubeToken));
    config.channelId = verified.channelId;
    write(CONFIG, config);
  } finally { try { fs.unlinkSync(stagedYouTubeToken); } catch {} }
  const item = await channel();
  const verified = verifyChannel(item, config.channelId);
  await poll();
  note('READY READ-ONLY: ' + verified.channelTitle + ' ' + verified.handle);
  console.log('Send ONLY this bridge code: ' + config.bridgeCode);
}
async function poll() {
  const config = validateConfig(loadConfig());
  if (!config?.statusFileId || !config?.channelId) throw Error('Setup is incomplete');
  let lockHandle;
  try { lockHandle = fs.openSync(LOCK, 'wx', 0o600); }
  catch {
    try { if (Date.now() - fs.statSync(LOCK).mtimeMs < 180000) return; fs.unlinkSync(LOCK); lockHandle = fs.openSync(LOCK, 'wx', 0o600); }
    catch { return; }
  }
  try {
    const item = await channel();
    const verified = verifyChannel(item, config.channelId);
    const uploads = await recentUploads(item);
    await driveWrite(config.statusFileId, {version: 1, bridgeCode: config.bridgeCode, at: new Date().toISOString(), ready: true, readOnly: true, scopes: ['drive.file', 'youtube.readonly'], ...verified, statistics: item.statistics || {}, recentUploads: uploads, writesSupported: []});
    note('Read-only verification healthy for ' + verified.handle + '; recent uploads: ' + uploads.length);
  } finally {
    if (lockHandle !== undefined) fs.closeSync(lockHandle);
    try { fs.unlinkSync(LOCK); } catch {}
  }
}
function probe() {
  const file = path.join(HOME, '.node-write-test');
  const marker = 'v8-node-dpapi-probe';
  try {
    fs.writeFileSync(file, marker, {mode: 0o600, flag: 'wx'});
    if (fs.readFileSync(file, 'utf8') !== marker) throw Error('Node local-state read-back mismatch');
    const protectedMarker = dpapi('protect', marker);
    if (dpapi('unprotect', protectedMarker) !== marker) throw Error('Windows credential protection read-back mismatch');
  } finally { try { fs.unlinkSync(file); } catch {} }
  console.log('NODE AND DPAPI PREFLIGHT OK');
}
function status() {
  const config = validateConfig(loadConfig());
  if (!config) throw Error('Verifier is not configured');
  console.log(JSON.stringify({configured: true, bridgeCode: config.bridgeCode, expectedHandle: config.expectedHandle, channelId: config.channelId || null, readOnly: true, tokenValuesExposed: false}, null, 2));
}
if (require.main === module || process.argv[1] === '-') {
  (async () => {
    try {
      const mode = runtimeArgs[0];
      if (mode === 'setup') await setup(runtimeArgs[1] || '');
      else if (mode === 'poll') await poll();
      else if (mode === 'probe') probe();
      else if (mode === 'status') status();
      else throw Error('Usage: [--home <absolute path>] probe | setup <Desktop OAuth JSON> | poll | status');
    } catch (error) {
      const safeError = 'ERROR: ' + String(error?.message || 'Unknown verifier failure').replace(/[\r\n]/g, ' ').slice(0, 180);
      try { note(safeError); }
      catch { console.error(safeError); } // Never hide the useful cause if local log creation itself fails.
      process.exitCode = 1;
    }
  })();
} else module.exports = {normalizedHandle, verifyChannel};
