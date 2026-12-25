import { decodeQmcBytes } from "./qmc";

const CORE_KEY = new TextEncoder().encode("hzHRAmso5kInbaxW");
const META_KEY = new TextEncoder().encode("#14ljk_!\\]&0U<'(");
const META_PREFIX = "163 key(Don't modify):";

export const SUPPORTED_AUDIO_ACCEPT =
  ".ncm,.qmc0,.qmc1,.qmc2,.qmc3,.qmcflac,.qmcogg,.mflac,.mflac0,.mgg,.mgg1";

export interface NcmMetadata {
  musicName?: string;
  format?: string;
  artist?: unknown;
  album?: string;
  bitrate?: number;
  duration?: number;
  [key: string]: unknown;
}

export interface NcmDecodeResult {
  audioData: Uint8Array;
  coverData?: Uint8Array;
  coverMimeType?: string;
  format: string;
  mimeType: string;
  fileName: string;
  metadata: NcmMetadata | null;
}

export type NcmNamingMode = "source" | "metadata";

class ByteReader {
  private offset = 0;

  constructor(private readonly bytes: Uint8Array) {}

  readBytes(length: number): Uint8Array {
    const end = this.offset + length;

    if (length < 0 || end > this.bytes.length) {
      throw new Error("文件内容不完整，无法继续解析。");
    }

    const chunk = this.bytes.slice(this.offset, end);
    this.offset = end;
    return chunk;
  }

  readUInt32LE(): number {
    if (this.offset + 4 > this.bytes.length) {
      throw new Error("文件内容不完整，无法读取长度字段。");
    }

    const value =
      this.bytes[this.offset] |
      (this.bytes[this.offset + 1] << 8) |
      (this.bytes[this.offset + 2] << 16) |
      (this.bytes[this.offset + 3] << 24);

    this.offset += 4;
    return value >>> 0;
  }

  skip(length: number): void {
    this.readBytes(length);
  }

  get remaining(): number {
    return this.bytes.length - this.offset;
  }
}

function xorBuffer(source: Uint8Array, mask: number): Uint8Array {
  const output = new Uint8Array(source.length);

  for (let index = 0; index < source.length; index += 1) {
    output[index] = source[index] ^ mask;
  }

  return output;
}

function bytesToLatin1(bytes: Uint8Array): string {
  let output = "";

  for (let index = 0; index < bytes.length; index += 1) {
    output += String.fromCharCode(bytes[index]);
  }

  return output;
}

function decodeUtf8(bytes: Uint8Array): string {
  return new TextDecoder().decode(bytes);
}

function stripPkcs7Padding(bytes: Uint8Array): Uint8Array {
  if (!bytes.length) {
    return bytes;
  }

  const pad = bytes[bytes.length - 1];

  if (pad < 1 || pad > 16 || pad > bytes.length) {
    return bytes;
  }

  for (let index = bytes.length - pad; index < bytes.length; index += 1) {
    if (bytes[index] !== pad) {
      return bytes;
    }
  }

  return bytes.slice(0, bytes.length - pad);
}

const S_BOX = new Uint8Array([
  0x63, 0x7c, 0x77, 0x7b, 0xf2, 0x6b, 0x6f, 0xc5, 0x30, 0x01, 0x67, 0x2b, 0xfe, 0xd7, 0xab, 0x76,
  0xca, 0x82, 0xc9, 0x7d, 0xfa, 0x59, 0x47, 0xf0, 0xad, 0xd4, 0xa2, 0xaf, 0x9c, 0xa4, 0x72, 0xc0,
  0xb7, 0xfd, 0x93, 0x26, 0x36, 0x3f, 0xf7, 0xcc, 0x34, 0xa5, 0xe5, 0xf1, 0x71, 0xd8, 0x31, 0x15,
  0x04, 0xc7, 0x23, 0xc3, 0x18, 0x96, 0x05, 0x9a, 0x07, 0x12, 0x80, 0xe2, 0xeb, 0x27, 0xb2, 0x75,
  0x09, 0x83, 0x2c, 0x1a, 0x1b, 0x6e, 0x5a, 0xa0, 0x52, 0x3b, 0xd6, 0xb3, 0x29, 0xe3, 0x2f, 0x84,
  0x53, 0xd1, 0x00, 0xed, 0x20, 0xfc, 0xb1, 0x5b, 0x6a, 0xcb, 0xbe, 0x39, 0x4a, 0x4c, 0x58, 0xcf,
  0xd0, 0xef, 0xaa, 0xfb, 0x43, 0x4d, 0x33, 0x85, 0x45, 0xf9, 0x02, 0x7f, 0x50, 0x3c, 0x9f, 0xa8,
  0x51, 0xa3, 0x40, 0x8f, 0x92, 0x9d, 0x38, 0xf5, 0xbc, 0xb6, 0xda, 0x21, 0x10, 0xff, 0xf3, 0xd2,
  0xcd, 0x0c, 0x13, 0xec, 0x5f, 0x97, 0x44, 0x17, 0xc4, 0xa7, 0x7e, 0x3d, 0x64, 0x5d, 0x19, 0x73,
  0x60, 0x81, 0x4f, 0xdc, 0x22, 0x2a, 0x90, 0x88, 0x46, 0xee, 0xb8, 0x14, 0xde, 0x5e, 0x0b, 0xdb,
  0xe0, 0x32, 0x3a, 0x0a, 0x49, 0x06, 0x24, 0x5c, 0xc2, 0xd3, 0xac, 0x62, 0x91, 0x95, 0xe4, 0x79,
  0xe7, 0xc8, 0x37, 0x6d, 0x8d, 0xd5, 0x4e, 0xa9, 0x6c, 0x56, 0xf4, 0xea, 0x65, 0x7a, 0xae, 0x08,
  0xba, 0x78, 0x25, 0x2e, 0x1c, 0xa6, 0xb4, 0xc6, 0xe8, 0xdd, 0x74, 0x1f, 0x4b, 0xbd, 0x8b, 0x8a,
  0x70, 0x3e, 0xb5, 0x66, 0x48, 0x03, 0xf6, 0x0e, 0x61, 0x35, 0x57, 0xb9, 0x86, 0xc1, 0x1d, 0x9e,
  0xe1, 0xf8, 0x98, 0x11, 0x69, 0xd9, 0x8e, 0x94, 0x9b, 0x1e, 0x87, 0xe9, 0xce, 0x55, 0x28, 0xdf,
  0x8c, 0xa1, 0x89, 0x0d, 0xbf, 0xe6, 0x42, 0x68, 0x41, 0x99, 0x2d, 0x0f, 0xb0, 0x54, 0xbb, 0x16,
]);

const INV_S_BOX = new Uint8Array([
  0x52, 0x09, 0x6a, 0xd5, 0x30, 0x36, 0xa5, 0x38, 0xbf, 0x40, 0xa3, 0x9e, 0x81, 0xf3, 0xd7, 0xfb,
  0x7c, 0xe3, 0x39, 0x82, 0x9b, 0x2f, 0xff, 0x87, 0x34, 0x8e, 0x43, 0x44, 0xc4, 0xde, 0xe9, 0xcb,
  0x54, 0x7b, 0x94, 0x32, 0xa6, 0xc2, 0x23, 0x3d, 0xee, 0x4c, 0x95, 0x0b, 0x42, 0xfa, 0xc3, 0x4e,
  0x08, 0x2e, 0xa1, 0x66, 0x28, 0xd9, 0x24, 0xb2, 0x76, 0x5b, 0xa2, 0x49, 0x6d, 0x8b, 0xd1, 0x25,
  0x72, 0xf8, 0xf6, 0x64, 0x86, 0x68, 0x98, 0x16, 0xd4, 0xa4, 0x5c, 0xcc, 0x5d, 0x65, 0xb6, 0x92,
  0x6c, 0x70, 0x48, 0x50, 0xfd, 0xed, 0xb9, 0xda, 0x5e, 0x15, 0x46, 0x57, 0xa7, 0x8d, 0x9d, 0x84,
  0x90, 0xd8, 0xab, 0x00, 0x8c, 0xbc, 0xd3, 0x0a, 0xf7, 0xe4, 0x58, 0x05, 0xb8, 0xb3, 0x45, 0x06,
  0xd0, 0x2c, 0x1e, 0x8f, 0xca, 0x3f, 0x0f, 0x02, 0xc1, 0xaf, 0xbd, 0x03, 0x01, 0x13, 0x8a, 0x6b,
  0x3a, 0x91, 0x11, 0x41, 0x4f, 0x67, 0xdc, 0xea, 0x97, 0xf2, 0xcf, 0xce, 0xf0, 0xb4, 0xe6, 0x73,
  0x96, 0xac, 0x74, 0x22, 0xe7, 0xad, 0x35, 0x85, 0xe2, 0xf9, 0x37, 0xe8, 0x1c, 0x75, 0xdf, 0x6e,
  0x47, 0xf1, 0x1a, 0x71, 0x1d, 0x29, 0xc5, 0x89, 0x6f, 0xb7, 0x62, 0x0e, 0xaa, 0x18, 0xbe, 0x1b,
  0xfc, 0x56, 0x3e, 0x4b, 0xc6, 0xd2, 0x79, 0x20, 0x9a, 0xdb, 0xc0, 0xfe, 0x78, 0xcd, 0x5a, 0xf4,
  0x1f, 0xdd, 0xa8, 0x33, 0x88, 0x07, 0xc7, 0x31, 0xb1, 0x12, 0x10, 0x59, 0x27, 0x80, 0xec, 0x5f,
  0x60, 0x51, 0x7f, 0xa9, 0x19, 0xb5, 0x4a, 0x0d, 0x2d, 0xe5, 0x7a, 0x9f, 0x93, 0xc9, 0x9c, 0xef,
  0xa0, 0xe0, 0x3b, 0x4d, 0xae, 0x2a, 0xf5, 0xb0, 0xc8, 0xeb, 0xbb, 0x3c, 0x83, 0x53, 0x99, 0x61,
  0x17, 0x2b, 0x04, 0x7e, 0xba, 0x77, 0xd6, 0x26, 0xe1, 0x69, 0x14, 0x63, 0x55, 0x21, 0x0c, 0x7d,
]);

const RCON = new Uint8Array([0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1b, 0x36]);

function xtime(value: number): number {
  return ((value << 1) ^ ((value & 0x80) !== 0 ? 0x1b : 0)) & 0xff;
}

function multiply(value: number, factor: number): number {
  let result = 0;
  let current = value;
  let mask = factor;

  while (mask > 0) {
    if ((mask & 1) !== 0) {
      result ^= current;
    }

    current = xtime(current);
    mask >>= 1;
  }

  return result;
}

function addRoundKey(state: Uint8Array, roundKey: Uint8Array): void {
  for (let index = 0; index < 16; index += 1) {
    state[index] ^= roundKey[index];
  }
}

function invSubBytes(state: Uint8Array): void {
  for (let index = 0; index < 16; index += 1) {
    state[index] = INV_S_BOX[state[index]];
  }
}

function invShiftRows(state: Uint8Array): void {
  const copy = state.slice();

  state[1] = copy[13];
  state[5] = copy[1];
  state[9] = copy[5];
  state[13] = copy[9];

  state[2] = copy[10];
  state[6] = copy[14];
  state[10] = copy[2];
  state[14] = copy[6];

  state[3] = copy[7];
  state[7] = copy[11];
  state[11] = copy[15];
  state[15] = copy[3];
}

function invMixColumns(state: Uint8Array): void {
  for (let column = 0; column < 4; column += 1) {
    const index = column * 4;
    const s0 = state[index];
    const s1 = state[index + 1];
    const s2 = state[index + 2];
    const s3 = state[index + 3];

    state[index] = multiply(s0, 14) ^ multiply(s1, 11) ^ multiply(s2, 13) ^ multiply(s3, 9);
    state[index + 1] = multiply(s0, 9) ^ multiply(s1, 14) ^ multiply(s2, 11) ^ multiply(s3, 13);
    state[index + 2] = multiply(s0, 13) ^ multiply(s1, 9) ^ multiply(s2, 14) ^ multiply(s3, 11);
    state[index + 3] = multiply(s0, 11) ^ multiply(s1, 13) ^ multiply(s2, 9) ^ multiply(s3, 14);
  }
}

function expandKey(keyBytes: Uint8Array): Uint8Array {
  if (keyBytes.length !== 16) {
    throw new Error("仅支持 AES-128 密钥长度。");
  }

  const expanded = new Uint8Array(176);
  expanded.set(keyBytes);
  let bytesGenerated = 16;
  let rconIndex = 0;
  const temp = new Uint8Array(4);

  while (bytesGenerated < expanded.length) {
    temp.set(expanded.slice(bytesGenerated - 4, bytesGenerated));

    if (bytesGenerated % 16 === 0) {
      const rotated = temp[0];
      temp[0] = temp[1];
      temp[1] = temp[2];
      temp[2] = temp[3];
      temp[3] = rotated;

      for (let index = 0; index < 4; index += 1) {
        temp[index] = S_BOX[temp[index]];
      }

      temp[0] ^= RCON[rconIndex];
      rconIndex += 1;
    }

    for (let index = 0; index < 4; index += 1) {
      expanded[bytesGenerated] = expanded[bytesGenerated - 16] ^ temp[index];
      bytesGenerated += 1;
    }
  }

  return expanded;
}

function decryptAesBlock(block: Uint8Array, expandedKey: Uint8Array): Uint8Array {
  const state = block.slice();

  addRoundKey(state, expandedKey.slice(160, 176));

  for (let round = 9; round >= 1; round -= 1) {
    invShiftRows(state);
    invSubBytes(state);
    addRoundKey(state, expandedKey.slice(round * 16, round * 16 + 16));
    invMixColumns(state);
  }

  invShiftRows(state);
  invSubBytes(state);
  addRoundKey(state, expandedKey.slice(0, 16));

  return state;
}

function decryptAesEcb(cipherBytes: Uint8Array, keyBytes: Uint8Array): Uint8Array {
  if (cipherBytes.length === 0 || cipherBytes.length % 16 !== 0) {
    throw new Error("加密数据长度异常，无法按 AES 分组处理。");
  }

  const expandedKey = expandKey(keyBytes);
  const plainBytes = new Uint8Array(cipherBytes.length);

  for (let offset = 0; offset < cipherBytes.length; offset += 16) {
    const block = cipherBytes.slice(offset, offset + 16);
    plainBytes.set(decryptAesBlock(block, expandedKey), offset);
  }

  return stripPkcs7Padding(plainBytes);
}

function buildKeyBox(keyData: Uint8Array): Uint8Array {
  const keyBox = new Uint8Array(256);
  let lastByte = 0;
  let keyOffset = 0;

  for (let index = 0; index < 256; index += 1) {
    keyBox[index] = index;
  }

  for (let index = 0; index < 256; index += 1) {
    const swap = keyBox[index];
    const c = (swap + lastByte + keyData[keyOffset]) & 0xff;

    keyOffset = (keyOffset + 1) % keyData.length;
    keyBox[index] = keyBox[c];
    keyBox[c] = swap;
    lastByte = c;
  }

  return keyBox;
}

function decryptAudio(audioBytes: Uint8Array, keyBox: Uint8Array): Uint8Array {
  const output = new Uint8Array(audioBytes.length);

  for (let index = 0; index < audioBytes.length; index += 1) {
    const j = (index + 1) & 0xff;
    const keyIndex = (keyBox[j] + keyBox[(keyBox[j] + j) & 0xff]) & 0xff;
    output[index] = audioBytes[index] ^ keyBox[keyIndex];
  }

  return output;
}

function detectFormat(audioBytes: Uint8Array, metadata: NcmMetadata | null): string {
  const metaFormat = String(metadata?.format ?? "")
    .trim()
    .toLowerCase();

  if (metaFormat) {
    return metaFormat;
  }

  if (
    audioBytes.length >= 4 &&
    audioBytes[0] === 0x66 &&
    audioBytes[1] === 0x4c &&
    audioBytes[2] === 0x61 &&
    audioBytes[3] === 0x43
  ) {
    return "flac";
  }

  if (
    audioBytes.length >= 3 &&
    audioBytes[0] === 0x49 &&
    audioBytes[1] === 0x44 &&
    audioBytes[2] === 0x33
  ) {
    return "mp3";
  }

  if (
    audioBytes.length >= 2 &&
    audioBytes[0] === 0xff &&
    (audioBytes[1] & 0xe0) === 0xe0
  ) {
    return "mp3";
  }

  if (
    audioBytes.length >= 4 &&
    audioBytes[0] === 0x4f &&
    audioBytes[1] === 0x67 &&
    audioBytes[2] === 0x67 &&
    audioBytes[3] === 0x53
  ) {
    return "ogg";
  }

  if (
    audioBytes.length >= 12 &&
    audioBytes[0] === 0x52 &&
    audioBytes[1] === 0x49 &&
    audioBytes[2] === 0x46 &&
    audioBytes[3] === 0x46 &&
    audioBytes[8] === 0x57 &&
    audioBytes[9] === 0x41 &&
    audioBytes[10] === 0x56 &&
    audioBytes[11] === 0x45
  ) {
    return "wav";
  }

  if (
    audioBytes.length >= 8 &&
    audioBytes[4] === 0x66 &&
    audioBytes[5] === 0x74 &&
    audioBytes[6] === 0x79 &&
    audioBytes[7] === 0x70
  ) {
    return "m4a";
  }

  return "bin";
}

function getMimeType(format: string): string {
  switch (format) {
    case "flac":
      return "audio/flac";
    case "mp3":
      return "audio/mpeg";
    case "ogg":
      return "audio/ogg";
    case "wav":
      return "audio/wav";
    case "m4a":
      return "audio/mp4";
    default:
      return "application/octet-stream";
  }
}

export function detectCoverMime(coverData?: Uint8Array): string | undefined {
  if (!coverData || coverData.length < 4) {
    return undefined;
  }

  if (coverData[0] === 0x89 && coverData[1] === 0x50 && coverData[2] === 0x4e && coverData[3] === 0x47) {
    return "image/png";
  }

  if (coverData[0] === 0xff && coverData[1] === 0xd8 && coverData[2] === 0xff) {
    return "image/jpeg";
  }

  if (
    coverData.length >= 12 &&
    coverData[0] === 0x52 &&
    coverData[1] === 0x49 &&
    coverData[2] === 0x46 &&
    coverData[3] === 0x46 &&
    coverData[8] === 0x57 &&
    coverData[9] === 0x45 &&
    coverData[10] === 0x42 &&
    coverData[11] === 0x50
  ) {
    return "image/webp";
  }

  return "image/jpeg";
}

export function extractArtistText(metadata: NcmMetadata | null): string {
  const artist = metadata?.artist;

  if (typeof artist === "string") {
    return artist.trim();
  }

  if (Array.isArray(artist)) {
    const names = artist
      .map((entry) => {
        if (typeof entry === "string") return entry.trim();
        if (Array.isArray(entry) && typeof entry[0] === "string") return entry[0].trim();
        return "";
      })
      .filter(Boolean);

    return names.join(" / ");
  }

  return "";
}

export function sanitizeFileName(name: string): string {
  return name.replace(/[<>:"/\\|?*\u0000-\u001f]/g, "_").trim();
}

function getBaseName(fileName: string): string {
  return fileName.replace(/\.[^.]+$/, "");
}

export function buildOutputFileName(
  sourceFileName: string,
  format: string,
  metadata: NcmMetadata | null,
  mode: NcmNamingMode = "source",
): string {
  if (mode === "metadata" && metadata?.musicName) {
    const title = String(metadata.musicName).trim();
    const artist = extractArtistText(metadata);
    const stem = artist ? `${artist} - ${title}` : title;
    const cleaned = sanitizeFileName(stem);
    if (cleaned) {
      return `${cleaned}.${format}`;
    }
  }

  return sanitizeFileName(`${getBaseName(sourceFileName)}.${format}`);
}

export function formatBytes(size: number): string {
  if (size < 1024) {
    return `${size} B`;
  }

  if (size < 1024 * 1024) {
    return `${(size / 1024).toFixed(1)} KB`;
  }

  return `${(size / (1024 * 1024)).toFixed(2)} MB`;
}

function parseMetadata(reader: ByteReader): NcmMetadata | null {
  const metaLength = reader.readUInt32LE();

  if (!metaLength) {
    return null;
  }

  const metaBytes = xorBuffer(reader.readBytes(metaLength), 0x63);
  const encodedText = bytesToLatin1(metaBytes);
  const base64Payload = encodedText.startsWith(META_PREFIX)
    ? encodedText.slice(META_PREFIX.length)
    : encodedText;
  const encryptedMeta = Uint8Array.from(atob(base64Payload), (char) => char.charCodeAt(0));
  const plainMeta = decryptAesEcb(encryptedMeta, META_KEY);
  const metaText = decodeUtf8(plainMeta);
  const jsonText = metaText.startsWith("music:")
    ? metaText.slice("music:".length)
    : metaText;

  try {
    return JSON.parse(jsonText) as NcmMetadata;
  } catch {
    return null;
  }
}

export function decodeNcmBytes(bytes: Uint8Array, sourceFileName: string): NcmDecodeResult {
  const reader = new ByteReader(bytes);
  const header = decodeUtf8(reader.readBytes(8));

  if (header !== "CTENFDAM") {
    throw new Error("这不是有效的 NCM 文件。");
  }

  reader.skip(2);

  const keyLength = reader.readUInt32LE();
  const encryptedKey = xorBuffer(reader.readBytes(keyLength), 0x64);
  const plainKey = decryptAesEcb(encryptedKey, CORE_KEY);
  const keyData = plainKey.slice(17);

  if (!keyData.length) {
    throw new Error("无法提取音频密钥。");
  }

  const metadata = parseMetadata(reader);

  reader.skip(4);
  reader.skip(5);

  const coverSize = reader.readUInt32LE();
  const coverData = coverSize ? reader.readBytes(coverSize) : undefined;
  const coverMimeType = detectCoverMime(coverData);
  const audioBytes = reader.readBytes(reader.remaining);
  const keyBox = buildKeyBox(keyData);
  const audioData = decryptAudio(audioBytes, keyBox);
  const format = detectFormat(audioData, metadata);
  const fileName = buildOutputFileName(sourceFileName, format, metadata, "source");

  return {
    audioData,
    coverData,
    coverMimeType,
    format,
    fileName,
    mimeType: getMimeType(format),
    metadata,
  };
}

export async function decodeNcmFile(file: File): Promise<NcmDecodeResult> {
  const bytes = new Uint8Array(await file.arrayBuffer());
  return decodeNcmBytes(bytes, file.name);
}

export function isSupportedAudioFileName(name: string): boolean {
  const dotIdx = name.lastIndexOf(".");
  if (dotIdx <= 0) return false;
  const extension = name.slice(dotIdx + 1).toLowerCase();
  return (
    extension === "ncm" ||
    /^qmc(?:\d+|flac|ogg)$/.test(extension) ||
    /^mflac\d*$/.test(extension) ||
    /^mgg\d*$/.test(extension)
  );
}

export function decodeAudioBytes(bytes: Uint8Array, sourceFileName: string): NcmDecodeResult {
  const dotIdx = sourceFileName.lastIndexOf(".");
  const extension = dotIdx > 0 ? sourceFileName.slice(dotIdx + 1).toLowerCase() : "";

  if (extension === "ncm") {
    return decodeNcmBytes(bytes, sourceFileName);
  }

  if (!isSupportedAudioFileName(sourceFileName)) {
    throw new Error("暂不支持此音频格式。");
  }

  const audioData = decodeQmcBytes(bytes, extension);
  const format = detectFormat(audioData, null);
  if (format === "bin") {
    throw new Error("已解析文件，但未识别出 FLAC、MP3、OGG、WAV 或 M4A 音频头。");
  }

  return {
    audioData,
    format,
    fileName: buildOutputFileName(sourceFileName, format, null, "source"),
    mimeType: getMimeType(format),
    metadata: null,
  };
}

export async function decodeAudioFile(file: File): Promise<NcmDecodeResult> {
  const bytes = new Uint8Array(await file.arrayBuffer());
  return decodeAudioBytes(bytes, file.name);
}
