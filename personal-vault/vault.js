#!/usr/bin/env node
'use strict';

/**
 * Personal Vault: dependency-free, local, authenticated file encryption.
 *
 * Secrets and filenames are never printed. The passphrase is read from the
 * terminal without echo or, for automation/tests only, from a private file.
 */
const crypto = require('crypto');
const fs = require('fs');
const fsp = fs.promises;
const path = require('path');
const { pipeline } = require('stream/promises');
const { Readable, Transform } = require('stream');

const MAGIC = Buffer.from('PVAULT01', 'ascii');
const FOOTER_MAGIC = Buffer.from('PVEND001', 'ascii');
const VERSION = 1;
const HEADER_SIZE = 56;
const FOOTER_SIZE = 24;
const SCRYPT_N = 1 << 17;
const SCRYPT_R = 8;
const SCRYPT_P = 1;
const MAX_MANIFEST = 64 * 1024 * 1024;
const MIN_PASSPHRASE_BYTES = 16;
const MAX_PASSPHRASE_BYTES = 4096;

class VaultError extends Error {}

function fail(message) { throw new VaultError(message); }
function u64(value) { const b = Buffer.alloc(8); b.writeBigUInt64LE(BigInt(value)); return b; }
function fromU64(buffer, offset = 0) {
  const value = buffer.readBigUInt64LE(offset);
  if (value > BigInt(Number.MAX_SAFE_INTEGER)) fail('vault size exceeds safe local limits');
  return Number(value);
}
function b64(value) { return value.toString('base64'); }
function unb64(value, bytes, label) {
  const text = String(value);
  if (!/^[A-Za-z0-9+/]+={0,2}$/.test(text) || text.length % 4 !== 0)
    fail(`${label} encoding is invalid`);
  const out = Buffer.from(text, 'base64');
  if (out.length !== bytes || out.toString('base64') !== text) fail(`${label} length is invalid`);
  return out;
}
function canonical(value) { return Buffer.from(JSON.stringify(value), 'utf8'); }
function timingSafeEqualText(a, b) {
  const left = Buffer.from(a); const right = Buffer.from(b);
  return left.length === right.length && crypto.timingSafeEqual(left, right);
}

function validatePassphrase(passphrase) {
  if (!Buffer.isBuffer(passphrase)) fail('passphrase is invalid');
  if (passphrase.length < MIN_PASSPHRASE_BYTES || passphrase.length > MAX_PASSPHRASE_BYTES)
    fail('passphrase must be 16-4096 bytes');
  if (passphrase.includes(0) || passphrase.includes(10) || passphrase.includes(13))
    fail('passphrase must be one line without NUL bytes');
}

async function readPassphraseFile(file) {
  const resolved = path.resolve(file);
  const st = await fsp.lstat(resolved).catch(() => null);
  if (!st || !st.isFile() || st.isSymbolicLink()) fail('passphrase input must be a regular non-symlink file');
  if (process.platform !== 'win32' && (st.mode & 0o077)) fail('passphrase file permissions must be 0600 or stricter');
  if (st.size > MAX_PASSPHRASE_BYTES + 2) fail('passphrase file is too large');
  const value = (await fsp.readFile(resolved)).toString('utf8').replace(/[\r\n]+$/, '');
  const result = Buffer.from(value, 'utf8');
  validatePassphrase(result);
  return result;
}

async function hiddenPrompt(label) {
  if (!process.stdin.isTTY || !process.stdout.isTTY || typeof process.stdin.setRawMode !== 'function')
    fail('interactive terminal required; use --passphrase-file only for private local automation');
  process.stdout.write(label);
  process.stdin.setRawMode(true);
  process.stdin.resume();
  process.stdin.setEncoding('utf8');
  return new Promise((resolve, reject) => {
    let value = '';
    const cleanup = () => {
      process.stdin.removeListener('data', onData);
      process.stdin.setRawMode(false);
      process.stdin.pause();
      process.stdout.write('\n');
    };
    const onData = chunk => {
      for (const ch of chunk) {
        if (ch === '\u0003') { cleanup(); reject(new VaultError('cancelled')); return; }
        if (ch === '\r' || ch === '\n') {
          cleanup();
          const result = Buffer.from(value, 'utf8');
          try { validatePassphrase(result); resolve(result); } catch (error) { reject(error); }
          return;
        }
        if (ch === '\u007f' || ch === '\b') value = value.slice(0, -1);
        else if (value.length < MAX_PASSPHRASE_BYTES) value += ch;
      }
    };
    process.stdin.on('data', onData);
  });
}

async function readPassphraseStdin(confirm) {
  let raw = '';
  process.stdin.setEncoding('utf8');
  for await (const chunk of process.stdin) {
    raw += chunk;
    if (Buffer.byteLength(raw, 'utf8') > (MAX_PASSPHRASE_BYTES * 3 + 1024)) fail('secret input is too large');
  }
  let payload;
  try { payload = JSON.parse(raw); } catch { fail('secret input protocol is invalid'); }
  raw = '';
  if (!payload || typeof payload.passphrase !== 'string') fail('secret input protocol is invalid');
  const first = Buffer.from(payload.passphrase, 'utf8');
  validatePassphrase(first);
  if (confirm) {
    if (typeof payload.confirmation !== 'string') { first.fill(0); fail('passphrase confirmation is missing'); }
    const second = Buffer.from(payload.confirmation, 'utf8');
    const matches = first.length === second.length && crypto.timingSafeEqual(first, second);
    second.fill(0);
    if (!matches) { first.fill(0); fail('passphrases do not match'); }
  }
  return first;
}

async function getPassphrase(args, confirm) {
  const methods = Number(Boolean(args['passphrase-file'])) + Number(Boolean(args['passphrase-stdin']));
  if (methods > 1) fail('choose exactly one private passphrase input method');
  if (args['passphrase-file']) return readPassphraseFile(args['passphrase-file']);
  if (args['passphrase-stdin']) return readPassphraseStdin(confirm);
  const first = await hiddenPrompt('Passphrase (hidden): ');
  if (confirm) {
    const second = await hiddenPrompt('Repeat passphrase (hidden): ');
    if (first.length !== second.length || !crypto.timingSafeEqual(first, second)) fail('passphrases do not match');
  }
  return first;
}

function deriveKeys(passphrase, salt) {
  validatePassphrase(passphrase);
  const master = crypto.scryptSync(passphrase, salt, 32, {
    N: SCRYPT_N, r: SCRYPT_R, p: SCRYPT_P, maxmem: 256 * 1024 * 1024,
  });
  const fileKey = crypto.createHmac('sha256', master).update('personal-vault/files/v1').digest();
  const manifestKey = crypto.createHmac('sha256', master).update('personal-vault/manifest/v1').digest();
  master.fill(0);
  return { fileKey, manifestKey };
}

function makeHeader(salt, vaultId) {
  const header = Buffer.alloc(HEADER_SIZE);
  MAGIC.copy(header, 0);
  header.writeUInt32LE(VERSION, 8);
  header.writeUInt32LE(SCRYPT_N, 12);
  header.writeUInt32LE(SCRYPT_R, 16);
  header.writeUInt32LE(SCRYPT_P, 20);
  salt.copy(header, 24);
  vaultId.copy(header, 40);
  return header;
}

function parseHeader(header) {
  if (header.length !== HEADER_SIZE || !header.subarray(0, 8).equals(MAGIC)) fail('not a Personal Vault file');
  if (header.readUInt32LE(8) !== VERSION) fail('unsupported vault version');
  if (header.readUInt32LE(12) !== SCRYPT_N || header.readUInt32LE(16) !== SCRYPT_R || header.readUInt32LE(20) !== SCRYPT_P)
    fail('vault key-derivation policy is invalid');
  return { salt: header.subarray(24, 40), vaultId: header.subarray(40, 56) };
}

async function writeAll(handle, buffer, position) {
  let offset = 0;
  while (offset < buffer.length) {
    const result = await handle.write(buffer, offset, buffer.length - offset, position + offset);
    if (!result.bytesWritten) fail('local vault write failed');
    offset += result.bytesWritten;
  }
}

async function readExact(handle, length, position) {
  const buffer = Buffer.alloc(length);
  let offset = 0;
  while (offset < length) {
    const result = await handle.read(buffer, offset, length - offset, position + offset);
    if (!result.bytesRead) fail('vault is truncated');
    offset += result.bytesRead;
  }
  return buffer;
}

function safeRelative(relative) {
  if (typeof relative !== 'string' || !relative || relative.includes('\0')) fail('manifest path is invalid');
  const normalized = relative.replace(/\\/g, '/');
  if (normalized.startsWith('/') || normalized.split('/').some(part => !part || part === '.' || part === '..'))
    fail('manifest path is unsafe');
  return normalized;
}

async function collectSource(source, output) {
  const root = path.resolve(source);
  const outputPath = path.resolve(output);
  const rootStat = await fsp.lstat(root).catch(() => null);
  if (!rootStat || rootStat.isSymbolicLink() || (!rootStat.isFile() && !rootStat.isDirectory()))
    fail('source must be a regular file or directory, not a symlink');
  if (rootStat.isDirectory() && (outputPath === root || outputPath.startsWith(root + path.sep)))
    fail('output vault must be outside the source directory');
  const files = [];
  const dirs = [];
  async function walk(current, relative) {
    const stat = await fsp.lstat(current);
    if (stat.isSymbolicLink()) fail('source contains a symlink; refusing ambiguous content');
    if (stat.isDirectory()) {
      if (relative) dirs.push({ path: safeRelative(relative), mtimeMs: Math.trunc(stat.mtimeMs) });
      const names = await fsp.readdir(current);
      names.sort((a, b) => a.localeCompare(b, 'en'));
      for (const name of names) await walk(path.join(current, name), relative ? `${relative}/${name}` : name);
    } else if (stat.isFile()) {
      files.push({ source: current, path: safeRelative(relative || path.basename(current)), size: stat.size, mtimeMs: Math.trunc(stat.mtimeMs) });
    } else fail('source contains an unsupported special file');
  }
  if (rootStat.isFile()) await walk(root, path.basename(root));
  else await walk(root, '');
  if (!files.length && !dirs.length) fail('source is empty');
  return { root, files, dirs };
}

function fileAad(vaultId, id, size) {
  return Buffer.concat([Buffer.from('PVAULT-FILE-1\0'), vaultId, u64(id), u64(size)]);
}

async function encryptFile(entry, id, handle, position, key, vaultId) {
  const nonce = crypto.randomBytes(12);
  const cipher = crypto.createCipheriv('aes-256-gcm', key, nonce, { authTagLength: 16 });
  cipher.setAAD(fileAad(vaultId, id, entry.size));
  const hash = crypto.createHash('sha256');
  let written = 0;
  const sink = new Transform({
    transform(chunk, _encoding, callback) {
      writeAll(handle, chunk, position + written).then(() => { written += chunk.length; callback(); }, callback);
    }
  });
  const hasher = new Transform({ transform(chunk, _encoding, callback) { hash.update(chunk); callback(null, chunk); } });
  await pipeline(fs.createReadStream(entry.source), hasher, cipher, sink);
  if (written !== entry.size) fail('encrypted file length mismatch');
  return { id, path: entry.path, size: entry.size, mtimeMs: entry.mtimeMs, offset: position,
    length: written, nonce: b64(nonce), tag: b64(cipher.getAuthTag()), sha256: hash.digest('hex') };
}

function encryptManifest(manifest, key, vaultId) {
  const nonce = crypto.randomBytes(12);
  const cipher = crypto.createCipheriv('aes-256-gcm', key, nonce, { authTagLength: 16 });
  cipher.setAAD(Buffer.concat([Buffer.from('PVAULT-MANIFEST-1\0'), vaultId]));
  const ciphertext = Buffer.concat([cipher.update(canonical(manifest)), cipher.final()]);
  return Buffer.concat([nonce, cipher.getAuthTag(), ciphertext]);
}

function decryptManifest(blob, key, vaultId) {
  if (blob.length < 29) fail('encrypted manifest is invalid');
  const decipher = crypto.createDecipheriv('aes-256-gcm', key, blob.subarray(0, 12), { authTagLength: 16 });
  decipher.setAAD(Buffer.concat([Buffer.from('PVAULT-MANIFEST-1\0'), vaultId]));
  decipher.setAuthTag(blob.subarray(12, 28));
  let plaintext;
  try { plaintext = Buffer.concat([decipher.update(blob.subarray(28)), decipher.final()]); }
  catch { fail('wrong passphrase or vault authentication failed'); }
  let manifest;
  try { manifest = JSON.parse(plaintext.toString('utf8')); } catch { fail('vault manifest is invalid'); }
  if (!manifest || manifest.version !== VERSION || !Array.isArray(manifest.files) || !Array.isArray(manifest.directories))
    fail('vault manifest is invalid');
  return manifest;
}

async function loadVault(file, passphrase) {
  const resolved = path.resolve(file);
  const stat = await fsp.lstat(resolved).catch(() => null);
  if (!stat || !stat.isFile() || stat.isSymbolicLink() || stat.size < HEADER_SIZE + FOOTER_SIZE + 29)
    fail('vault file is missing or unsafe');
  const handle = await fsp.open(resolved, 'r');
  try {
    const header = await readExact(handle, HEADER_SIZE, 0);
    const { salt, vaultId } = parseHeader(header);
    const footer = await readExact(handle, FOOTER_SIZE, stat.size - FOOTER_SIZE);
    if (!footer.subarray(0, 8).equals(FOOTER_MAGIC)) fail('vault footer is invalid');
    const manifestOffset = fromU64(footer, 8);
    const manifestLength = fromU64(footer, 16);
    if (manifestLength < 29 || manifestLength > MAX_MANIFEST || manifestOffset < HEADER_SIZE ||
        manifestOffset + manifestLength + FOOTER_SIZE !== stat.size) fail('vault manifest bounds are invalid');
    const keys = deriveKeys(passphrase, salt);
    const encrypted = await readExact(handle, manifestLength, manifestOffset);
    const manifest = decryptManifest(encrypted, keys.manifestKey, vaultId);
    return { resolved, stat, handle, vaultId, keys, manifest, manifestOffset };
  } catch (error) { await handle.close(); throw error; }
}

async function createVault(args) {
  if (!args.source || !args.output) fail('create requires --source and --output');
  const output = path.resolve(args.output);
  if (await fsp.lstat(output).catch(() => null)) fail('output already exists; refusing overwrite');
  const source = await collectSource(args.source, output);
  await fsp.mkdir(path.dirname(output), { recursive: true, mode: 0o700 });
  const passphrase = await getPassphrase(args, true);
  const salt = crypto.randomBytes(16), vaultId = crypto.randomBytes(16);
  const keys = deriveKeys(passphrase, salt);
  passphrase.fill(0);
  const temporary = `${output}.partial-${process.pid}-${crypto.randomBytes(4).toString('hex')}`;
  const handle = await fsp.open(temporary, 'wx', 0o600);
  let position = HEADER_SIZE;
  try {
    await writeAll(handle, makeHeader(salt, vaultId), 0);
    const records = [];
    for (let index = 0; index < source.files.length; index++) {
      const record = await encryptFile(source.files[index], index + 1, handle, position, keys.fileKey, vaultId);
      records.push(record); position += record.length;
    }
    const manifest = { version: VERSION, createdAt: new Date().toISOString(), files: records,
      directories: source.dirs.map(item => ({ path: item.path, mtimeMs: item.mtimeMs })) };
    const encryptedManifest = encryptManifest(manifest, keys.manifestKey, vaultId);
    if (encryptedManifest.length > MAX_MANIFEST) fail('vault has too many paths for one manifest');
    await writeAll(handle, encryptedManifest, position);
    const footer = Buffer.concat([FOOTER_MAGIC, u64(position), u64(encryptedManifest.length)]);
    await writeAll(handle, footer, position + encryptedManifest.length);
    await handle.sync(); await handle.close();
    // A hard-link publish is same-filesystem and fails if output appeared during
    // creation; unlike rename(), it can never replace an existing backup.
    try { await fsp.link(temporary, output); }
    catch (error) {
      if (error && error.code === 'EEXIST') fail('output already exists; refusing overwrite');
      fail('could not publish vault safely on this filesystem');
    }
    await fsp.unlink(temporary);
    if (process.platform !== 'win32') await fsp.chmod(output, 0o600);
    console.log(JSON.stringify({ ok: true, action: 'create', vault: output, files: records.length,
      directories: source.dirs.length, plaintext_deleted: false, secret_values_exposed: false }, null, 2));
  } catch (error) {
    await handle.close().catch(() => {}); await fsp.rm(temporary, { force: true }).catch(() => {}); throw error;
  } finally { keys.fileKey.fill(0); keys.manifestKey.fill(0); }
}

function validateManifest(manifest, manifestOffset) {
  const paths = new Set();
  for (const directory of manifest.directories) {
    const relative = safeRelative(directory.path);
    if (paths.has(relative)) fail('duplicate path in manifest'); paths.add(relative);
  }
  let previousEnd = HEADER_SIZE;
  for (const file of manifest.files) {
    const relative = safeRelative(file.path);
    if (paths.has(relative)) fail('duplicate path in manifest'); paths.add(relative);
    if (!Number.isSafeInteger(file.id) || file.id < 1 || !Number.isSafeInteger(file.size) || file.size < 0 ||
        !Number.isSafeInteger(file.offset) || !Number.isSafeInteger(file.length) || file.length !== file.size ||
        file.offset !== previousEnd || file.offset + file.length > manifestOffset ||
        !/^[a-f0-9]{64}$/.test(String(file.sha256))) fail('file record is invalid');
    unb64(file.nonce, 12, 'nonce'); unb64(file.tag, 16, 'authentication tag');
    previousEnd = file.offset + file.length;
  }
  if (previousEnd !== manifestOffset) fail('vault record layout is invalid');
}

async function decryptRecord(loaded, record, destination = null) {
  let target = null, temp = null, created = null;
  if (destination) {
    target = path.join(destination, ...safeRelative(record.path).split('/'));
    const root = path.resolve(destination) + path.sep;
    if (!path.resolve(target).startsWith(root)) fail('manifest path escaped destination');
    temp = `${target}.partial-${process.pid}-${crypto.randomBytes(8).toString('hex')}`;
  }
  const decipher = crypto.createDecipheriv('aes-256-gcm', loaded.keys.fileKey, unb64(record.nonce, 12, 'nonce'), { authTagLength: 16 });
  decipher.setAAD(fileAad(loaded.vaultId, record.id, record.size));
  decipher.setAuthTag(unb64(record.tag, 16, 'authentication tag'));
  const hash = crypto.createHash('sha256');
  const hasher = new Transform({ transform(chunk, _encoding, callback) { hash.update(chunk); callback(null, chunk); } });
  const stream = record.length === 0
    ? Readable.from([])
    : fs.createReadStream(loaded.resolved, { start: record.offset, end: record.offset + record.length - 1 });
  const sink = destination
    ? fs.createWriteStream(temp, { flags: 'wx', mode: 0o600 })
    : new Transform({ transform(_chunk, _encoding, callback) { callback(); } });
  if (destination) sink.once('open', fd => {
    // If exclusive creation fails, never delete the pre-existing path. This
    // identity check limits cleanup but cannot defeat a same-user path swap.
    try { created = fs.fstatSync(fd); } catch { /* leave ambiguous temp intact */ }
  });
  try {
    await pipeline(stream, decipher, hasher, sink);
    if (!timingSafeEqualText(hash.digest('hex'), record.sha256)) fail('restored file hash mismatch');
    if (destination) {
      // A hard link is an exclusive, same-filesystem publish for this file.
      // If unsupported or occupied, leave the destination for local review.
      await fsp.link(temp, target);
      await fsp.unlink(temp);
      temp = null;
      if (Number.isFinite(record.mtimeMs)) await fsp.utimes(target, new Date(), new Date(record.mtimeMs)).catch(() => {});
    }
  } catch (error) {
    if (temp && created && created.ino) {
      try {
        const current = await fsp.lstat(temp);
        if (current.isFile() && !current.isSymbolicLink() && current.nlink === 1 &&
            current.dev === created.dev && current.ino === created.ino) await fsp.unlink(temp);
      } catch { /* retain anything whose identity or cleanup is uncertain */ }
    }
    fail('wrong passphrase, corruption, or restore authentication failed');
  }
}

function restoreDirectories(manifest) {
  const paths = new Set();
  const includeParents = (relative, includeLeaf) => {
    const parts = safeRelative(relative).split('/');
    const count = includeLeaf ? parts.length : parts.length - 1;
    for (let i = 1; i <= count; i++) paths.add(parts.slice(0, i).join('/'));
  };
  for (const directory of manifest.directories) includeParents(directory.path, true);
  for (const record of manifest.files) includeParents(record.path, false);
  return [...paths].sort((a, b) => a.split('/').length - b.split('/').length || a.localeCompare(b, 'en'));
}

async function verifyVault(args, extract) {
  if (!args.vault) fail(`${extract ? 'extract' : 'verify'} requires --vault`);
  if (extract && !args.destination) fail('extract requires --destination');
  const passphrase = await getPassphrase(args, false);
  let loaded;
  try { loaded = await loadVault(args.vault, passphrase); }
  finally { passphrase.fill(0); }
  let destinationReserved = false;
  try {
    validateManifest(loaded.manifest, loaded.manifestOffset);
    let destination;
    if (extract) {
      destination = path.resolve(args.destination);
      const existing = await fsp.lstat(destination).catch(error => {
        if (error && error.code === 'ENOENT') return null;
        throw error;
      });
      if (existing) fail('destination already exists; refusing merge or overwrite');
      // Authenticate everything before reserving an output directory. A second
      // pass writes the restore; changes between passes can still fail partway.
      for (const record of loaded.manifest.files) await decryptRecord(loaded, record);
      try { await fsp.mkdir(destination, { recursive: false, mode: 0o700 }); }
      catch (error) {
        if (error && error.code === 'EEXIST') fail('destination already exists; refusing merge or overwrite');
        throw error;
      }
      destinationReserved = true;
      for (const relative of restoreDirectories(loaded.manifest))
        await fsp.mkdir(path.join(destination, ...relative.split('/')), { recursive: false, mode: 0o700 });
      for (const record of loaded.manifest.files) await decryptRecord(loaded, record, destination);
    } else {
      // Authentication and hashing stream directly to a discard sink. VERIFY never
      // materializes plaintext in the OS temporary directory.
      for (const record of loaded.manifest.files) await decryptRecord(loaded, record);
    }
    console.log(JSON.stringify({ ok: true, action: extract ? 'extract' : 'verify', files: loaded.manifest.files.length,
      directories: loaded.manifest.directories.length, destination: extract ? destination : undefined,
      secret_values_exposed: false }, null, 2));
  } catch (error) {
    if (destinationReserved) fail('restore incomplete or uncertain; destination and any remaining temporary files retained for local review');
    throw error;
  } finally {
    try { await loaded.handle.close(); }
    finally { loaded.keys.fileKey.fill(0); loaded.keys.manifestKey.fill(0); }
  }
}

async function inspectVault(args) {
  if (!args.vault) fail('inspect requires --vault');
  const resolved = path.resolve(args.vault);
  const stat = await fsp.lstat(resolved).catch(() => null);
  if (!stat || !stat.isFile() || stat.isSymbolicLink()) fail('vault file is missing or unsafe');
  const handle = await fsp.open(resolved, 'r');
  try { parseHeader(await readExact(handle, HEADER_SIZE, 0)); }
  finally { await handle.close(); }
  console.log(JSON.stringify({ ok: true, action: 'inspect', format: 'Personal Vault', version: VERSION,
    encrypted_bytes: stat.size, filenames_locked: true, secret_values_exposed: false }, null, 2));
}

function parseArgs(argv) {
  const command = argv[0]; const args = {};
  for (let i = 1; i < argv.length; i++) {
    const item = argv[i];
    if (!item.startsWith('--')) fail(`unexpected argument: ${item}`);
    const key = item.slice(2);
    if (key === 'help' || key === 'passphrase-stdin') args[key] = true;
    else { if (i + 1 >= argv.length || argv[i + 1].startsWith('--')) fail(`missing value for --${key}`); args[key] = argv[++i]; }
  }
  return { command, args };
}

function usage() {
  console.log(`Personal Vault v1\n\n` +
    `Create:  node vault.js create --source <file-or-folder> --output <backup.pvault>\n` +
    `Verify:  node vault.js verify --vault <backup.pvault>\n` +
    `Restore: node vault.js extract --vault <backup.pvault> --destination <new-folder>\n` +
    `Inspect: node vault.js inspect --vault <backup.pvault>\n\n` +
    `Passphrases are prompted without echo. Never reuse a passphrase posted in chat.`);
}

async function main() {
  const { command, args } = parseArgs(process.argv.slice(2));
  if (!command || args.help) { usage(); return; }
  if (command === 'create') await createVault(args);
  else if (command === 'verify') await verifyVault(args, false);
  else if (command === 'extract') await verifyVault(args, true);
  else if (command === 'inspect') await inspectVault(args);
  else fail('unknown command');
}

main().catch(error => {
  const message = error instanceof VaultError ? error.message : 'unexpected local vault failure';
  console.error(JSON.stringify({ ok: false, error: message, secret_values_exposed: false }));
  process.exitCode = 2;
});
