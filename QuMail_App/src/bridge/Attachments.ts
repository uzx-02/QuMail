import * as Crypto from 'expo-crypto';
import type { Attachment } from '../types';
import { base64ToUint8Array as decode, uint8ArrayToBase64 as encode } from './CryptoBridge';

const utf8 = (value: string) => new TextEncoder().encode(value);
const text = (data: Uint8Array) => new TextDecoder().decode(data);
const hex = (data: Uint8Array) => Array.from(data, b => b.toString(16).padStart(2, '0')).join('');
const digest = async (bytes: Uint8Array) =>
  hex(new Uint8Array(await Crypto.digest(Crypto.CryptoDigestAlgorithm.SHA256, new Uint8Array(bytes))));
const identifier = async () => hex(await Crypto.getRandomBytesAsync(16));
const fold = (data: string) => data.match(/.{1,76}/g)?.join('\r\n') || '';
const aad = (id: string, name: string) => utf8('QuMail-PQ-Attachment-v1/' + id + '/' + name);
const chunkSize = 512 * 1024;
const maxBytes = 10 * 1024 * 1024;

export function validateFiles(files: Attachment[]) {
  if (files.length > 20 || files.reduce((n, file) => n + file.size, 0) > maxBytes)
    throw new Error('Select up to 20 files totaling 10 MiB or less.');
  for (const file of files) {
    if (typeof file.name !== "string" || !file.name || file.name === "." || file.name === ".." || /[\\/\x00-\x1f]/.test(file.name) || !Number.isSafeInteger(file.size) || file.size <= 0)
      throw new Error('Invalid filename or empty attachment.');
  }
}

export async function prepareFiles(files: Attachment[], webKey?: Uint8Array) {
  validateFiles(files);
  const manifest = [];
  const parts = [];
  const uploads = [];
  for (const file of files) {
    const id = await identifier();
    const bytes = decode(file.data || '');
    if (bytes.length !== file.size) throw new Error('Incomplete file read.');
    const rawKey = webKey || await Crypto.getRandomBytesAsync(32);
    const key = await Crypto.AESEncryptionKey.import(rawKey);
    if (webKey) {
      const name = await Crypto.aesEncryptAsync(utf8(file.name), key);
      uploads.push({ bytes, key, spec: {
        attachment_id: id, plaintext_size: bytes.length, chunk_count: Math.ceil(bytes.length / chunkSize),
        encrypted_filename: encode(await name.ciphertext({ includeTag: true })),
        filename_iv_b64: await name.iv('base64'),
      } });
    } else {
      const encrypted = await Crypto.aesEncryptAsync(bytes, key, { additionalData: aad(id, file.name) });
      manifest.push({ id, name: file.name, size: bytes.length, key: hex(rawKey), nonce: hex(await encrypted.iv()),
        sha256: await digest(bytes), media_type: 'application/octet-stream' });
      parts.push(['Content-Type: application/octet-stream', 'Content-Transfer-Encoding: base64',
        'Content-Disposition: attachment; filename="' + id + '.enc"', 'X-QuMail-Attachment-ID: ' + id,
        '', fold(encode(await encrypted.ciphertext({ includeTag: true })))].join('\r\n'));
    }
  }
  return { manifest: fold(encode(utf8(JSON.stringify(manifest)))), parts, uploads };
}

export async function uploadChunks(link: string, uploads: Awaited<ReturnType<typeof prepareFiles>>['uploads'],
  send: (path: string, options: RequestInit) => Promise<Response>) {
  for (const { bytes, key, spec } of uploads) {
    for (let index = 0; index < spec.chunk_count; index++) {
      const chunk = bytes.subarray(index * chunkSize, (index + 1) * chunkSize);
      const additionalData = utf8([link, spec.attachment_id, index].join(':'));
      const box = await Crypto.aesEncryptAsync(new Uint8Array(chunk), key, { additionalData });
      const iv = (await box.iv('base64')).replace(/\+/g, '-').replace(/\//g, '_');
      const path = '/api/v1/weblinks/' + link + '/attachments/' + spec.attachment_id + '/chunks/' + index;
      const response = await send(path + '?iv=' + iv, { method: 'PUT',
        headers: { 'Content-Type': 'application/octet-stream' },
        body: new Uint8Array(await box.ciphertext({ includeTag: true })).buffer });
      if (!response.ok) throw new Error('Attachment upload failed. Message was not sent.');
    }
  }
}

function splitPart(input: string) {
  const i = input.indexOf('\n\n');
  if (i < 0) throw new Error('Invalid protected MIME');
  const headers = input.slice(0, i).replace(/\n[ \t]+/g, ' ');
  const body = input.slice(i + 2);
  const data = () => /^Content-Transfer-Encoding:\s*base64/im.test(headers)
    ? decode(body.replace(/\s/g, '')) : utf8(body.trim());
  return { headers, body, data };
}

export async function readProtected(input: string, parts: any[], load: (id: string) => Promise<string>) {
  const root = splitPart(input.replace(/\r\n/g, '\n'));
  const attachments: Attachment[] = [];
  if (!/^Content-Type:\s*multipart\//im.test(root.headers)) return { body: text(root.data()), attachments };
  const boundary = /^Content-Type:.*?\bboundary="?([^";\s]+)/im.exec(root.headers)?.[1];
  if (!boundary) throw new Error('Missing protected MIME boundary');
  const sections = ('\n' + root.body).split('\n--' + boundary);
  if (!sections.pop()?.startsWith('--')) throw new Error('Incomplete protected MIME');
  const [plain, ...files] = sections.slice(1).map(part => splitPart(part.replace(/^\n/, '')));
  if (!plain || !/^Content-Type:\s*text\/plain/im.test(plain.headers)) throw new Error('Missing message body');
  for (const part of files) {
    const name = /filename="?([^";\n]+)/i.exec(part.headers)?.[1];
    if (!name) throw new Error('Missing filename');
    if (!/^qumail_(attachments_)?manifest\.json$/i.test(name)) {
      const data = part.data();
      attachments.push({ name, size: data.length, data: encode(data) });
      continue;
    }
    const manifest = JSON.parse(text(part.data()));
    if (!Array.isArray(manifest) || !manifest.length) throw new Error('Invalid attachment manifest');
    const entries = manifest.map(item => ({ ...item, id: item.id ?? item.attachment_id, name: item.name ?? item.filename }));
    validateFiles(entries);
    for (const meta of entries) {
      if (!/^[a-f0-9]{32}$/.test(meta.id) || !/^[a-f0-9]{64}$/.test(meta.key) ||
          !/^[a-f0-9]{24}$/.test(meta.nonce)) throw new Error('Invalid protected attachment metadata');
      const file = parts.find(p => p.headers?.some((h: any) =>
        h.name.toLowerCase() === 'x-qumail-attachment-id' && h.value.trim() === meta.id))
        || parts.find(p => p.filename === meta.id + '.enc' || p.filename === meta.name + '.enc');
      const encoded = file?.body?.data || (file?.body?.attachmentId && await load(file.body.attachmentId));
      if (!encoded) throw new Error('Missing encrypted attachment');
      if (encoded.length > 4 * Math.ceil((meta.size + 16) / 3)) throw new Error('Oversized attachment');
      const binary = encoded.replace(/-/g, '+').replace(/_/g, '/');
      const cipher = decode(binary.padEnd(Math.ceil(binary.length / 4) * 4, '='));
      const iv = Uint8Array.from(meta.nonce.match(/../g), (b: string) => parseInt(b, 16));
      const key = await Crypto.AESEncryptionKey.import(meta.key, 'hex');
      const bytes = await Crypto.aesDecryptAsync(Crypto.AESSealedData.fromParts(iv, cipher, 16), key,
        { additionalData: aad(meta.id, meta.name) });
      if (bytes.length !== meta.size || await digest(bytes) !== meta.sha256) throw new Error('Attachment integrity failed');
      attachments.push({ name: meta.name, size: meta.size, data: encode(bytes) });
    }
  }
  validateFiles(attachments);
  return { body: text(plain.data()), attachments };
}
