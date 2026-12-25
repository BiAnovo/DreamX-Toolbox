import { createCipheriv } from "node:crypto";
import { describe, expect, it } from "vitest";

import {
  buildOutputFileName,
  decodeAudioBytes,
  decodeNcmBytes,
  detectCoverMime,
  extractArtistText,
  formatBytes,
  isSupportedAudioFileName,
} from "../src/modules/ncm/ncm";
import { decodeQmcBytes } from "../src/modules/ncm/qmc";

const CORE_KEY = Buffer.from("hzHRAmso5kInbaxW", "utf8");
const META_KEY = Buffer.from("#14ljk_!\\]&0U<'(", "utf8");

function buildKeyBox(keyData: Uint8Array): Uint8Array {
  const box = new Uint8Array(256);
  for (let i = 0; i < 256; i += 1) box[i] = i;
  let last = 0;
  let offset = 0;
  for (let i = 0; i < 256; i += 1) {
    const swap = box[i];
    const c = (swap + last + keyData[offset]) & 0xff;
    offset = (offset + 1) % keyData.length;
    box[i] = box[c];
    box[c] = swap;
    last = c;
  }
  return box;
}

function encryptAesEcb(plain: Buffer, key: Buffer): Buffer {
  const cipher = createCipheriv("aes-128-ecb", key, null);
  return Buffer.concat([cipher.update(plain), cipher.final()]);
}

function xorBytes(buf: Buffer, mask: number): Buffer {
  const out = Buffer.alloc(buf.length);
  for (let i = 0; i < buf.length; i += 1) {
    out[i] = buf[i] ^ mask;
  }
  return out;
}

function uint32LE(value: number): Buffer {
  const buf = Buffer.alloc(4);
  buf.writeUInt32LE(value, 0);
  return buf;
}

function buildSyntheticNcm(options: {
  audioPayload: Buffer;
  metadata?: Record<string, unknown> | null;
  coverBytes?: Buffer;
}): Uint8Array {
  const rc4Key = Buffer.from("dreamx-test-rc4-key-2026", "utf8");
  const plainKey = Buffer.concat([Buffer.from("neteasecloudmusic", "utf8"), rc4Key]);
  const encryptedKey = xorBytes(encryptAesEcb(plainKey, CORE_KEY), 0x64);

  let metaSection = uint32LE(0);
  if (options.metadata) {
    const metaJson = Buffer.from(`music:${JSON.stringify(options.metadata)}`, "utf8");
    const encryptedMeta = encryptAesEcb(metaJson, META_KEY);
    const metaBase64 = Buffer.from(`163 key(Don't modify):${encryptedMeta.toString("base64")}`, "utf8");
    const xoredMeta = xorBytes(metaBase64, 0x63);
    metaSection = Buffer.concat([uint32LE(xoredMeta.length), xoredMeta]);
  }

  const cover = options.coverBytes ?? Buffer.alloc(0);
  const keyBox = buildKeyBox(rc4Key);
  const encryptedAudio = Buffer.alloc(options.audioPayload.length);
  for (let i = 0; i < options.audioPayload.length; i += 1) {
    const j = (i + 1) & 0xff;
    const keyIndex = (keyBox[j] + keyBox[(keyBox[j] + j) & 0xff]) & 0xff;
    encryptedAudio[i] = options.audioPayload[i] ^ keyBox[keyIndex];
  }

  const full = Buffer.concat([
    Buffer.from("CTENFDAM", "utf8"),
    Buffer.from([0x00, 0x00]),
    uint32LE(encryptedKey.length),
    encryptedKey,
    metaSection,
    Buffer.alloc(4), // crc
    Buffer.alloc(5), // gap
    uint32LE(cover.length),
    cover,
    encryptedAudio,
  ]);

  return new Uint8Array(full);
}

describe("NCM decoder", () => {
  it("decrypts a valid FLAC NCM file with metadata and PNG cover", () => {
    const flacPayload = Buffer.from([0x66, 0x4c, 0x61, 0x43, 0x00, 0x01, 0x02, 0x03, 0xde, 0xad, 0xbe, 0xef]);
    const pngCover = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
    const ncmBytes = buildSyntheticNcm({
      audioPayload: flacPayload,
      metadata: {
        musicName: "夜曲",
        artist: [["周杰伦", 6452]],
        album: "十一月的萧邦",
        format: "flac",
      },
      coverBytes: pngCover,
    });

    const result = decodeNcmBytes(ncmBytes, "01_nocturne.ncm");
    expect(result.format).toBe("flac");
    expect(result.mimeType).toBe("audio/flac");
    expect(result.fileName).toBe("01_nocturne.flac");
    expect(Buffer.from(result.audioData)).toEqual(flacPayload);
    expect(result.coverMimeType).toBe("image/png");
    expect(result.metadata?.musicName).toBe("夜曲");
    expect(extractArtistText(result.metadata)).toBe("周杰伦");
    expect(buildOutputFileName("01_nocturne.ncm", result.format, result.metadata, "metadata")).toBe(
      "周杰伦 - 夜曲.flac",
    );
  });

  it("auto-detects MP3 header when metadata is absent", () => {
    const mp3Payload = Buffer.from([0x49, 0x44, 0x33, 0x03, 0x00, 0x00, 0x00, 0x00, 0x10]);
    const ncmBytes = buildSyntheticNcm({
      audioPayload: mp3Payload,
      metadata: null,
    });

    const result = decodeNcmBytes(ncmBytes, "sample-track.ncm");
    expect(result.format).toBe("mp3");
    expect(result.mimeType).toBe("audio/mpeg");
    expect(result.fileName).toBe("sample-track.mp3");
    expect(Buffer.from(result.audioData)).toEqual(mp3Payload);
  });

  it("rejects non-NCM files cleanly", () => {
    const invalid = new TextEncoder().encode("NOT_A_VALID_NCM_FILE");
    expect(() => decodeNcmBytes(invalid, "bad.ncm")).toThrow("这不是有效的 NCM 文件");
  });

  it("formats helper outputs safely", () => {
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(2048)).toBe("2.0 KB");
    expect(formatBytes(3 * 1024 * 1024)).toBe("3.00 MB");
    expect(detectCoverMime(new Uint8Array([0xff, 0xd8, 0xff, 0xe0]))).toBe("image/jpeg");
    expect(
      buildOutputFileName("raw.ncm", "mp3", { musicName: "A/B:C?", artist: [["Art*ist", 1]] }, "metadata"),
    ).toBe("Art_ist - A_B_C_.mp3");
  });

  it("recognizes supported NCM and QMC family extensions", () => {
    for (const name of ["a.ncm", "b.qmc0", "c.qmc3", "d.qmcflac", "e.qmcogg", "f.mflac", "g.mflac0", "h.mgg", "i.mgg1"]) {
      expect(isSupportedAudioFileName(name)).toBe(true);
    }
    for (const name of ["song.mp3", "song.flac", "readme.txt", "noext"]) {
      expect(isSupportedAudioFileName(name)).toBe(false);
    }
  });

  it("decrypts QMC0 (MP3) and MFLAC0 (FLAC) via unified decodeAudioBytes", () => {
    // QMC XOR is self-inverse with default mask
    const mp3Plain = new Uint8Array([0x49, 0x44, 0x33, 0x03, 0x00, 0x00, 0x00, 0x00, 0x11, 0x22]);
    const qmcEncrypted = decodeQmcBytes(mp3Plain, "qmc0");
    const qmcResult = decodeAudioBytes(qmcEncrypted, "track.qmc0");
    expect(qmcResult.format).toBe("mp3");
    expect(qmcResult.fileName).toBe("track.mp3");
    expect(Buffer.from(qmcResult.audioData)).toEqual(Buffer.from(mp3Plain));

    // MFLAC0 with an embedded 128-byte zero-filled block (so mask appears verbatim at offset 128)
    const customMask = new Uint8Array(128);
    for (let i = 0; i < 128; i += 1) customMask[i] = (i * 7 + 13) & 0xff;
    const flacPlain = new Uint8Array(256);
    flacPlain.set([0x66, 0x4c, 0x61, 0x43, 0x00, 0x00, 0x00, 0x22], 0);
    // bytes 128..255 stay 0x00 so XOR with customMask embeds customMask at offset 128
    const mflacEncrypted = new Uint8Array(flacPlain.length);
    for (let i = 0; i < flacPlain.length; i += 1) {
      mflacEncrypted[i] = flacPlain[i] ^ customMask[i % 128];
    }
    const mflacResult = decodeAudioBytes(mflacEncrypted, "lossless.mflac0");
    expect(mflacResult.format).toBe("flac");
    expect(mflacResult.fileName).toBe("lossless.flac");
    expect(Buffer.from(mflacResult.audioData)).toEqual(Buffer.from(flacPlain));
  });
});
