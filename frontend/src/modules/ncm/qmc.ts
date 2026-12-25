const DEFAULT_MASK = new Uint8Array([
  0xde, 0x51, 0xfa, 0xc3, 0x4a, 0xd6, 0xca, 0x90, 0x7e, 0x67, 0x5e, 0xf7, 0xd5, 0x52, 0x84, 0xd8,
  0x47, 0x95, 0xbb, 0xa1, 0xaa, 0xc6, 0x66, 0x23, 0x92, 0x62, 0xf3, 0x74, 0xa1, 0x9f, 0xf4, 0xa0,
  0x1d, 0x3f, 0x5b, 0xf0, 0x13, 0x0e, 0x09, 0x3d, 0xf9, 0xbc, 0x00, 0x11,
]);

const OGG_HEADER_1 = new Uint8Array([
  0x4f, 0x67, 0x67, 0x53, 0, 2, 0, 0, 0, 0, 0, 0, 0, 0, 0xff, 0xff, 0xff, 0xff, 0, 0, 0, 0, 0xff, 0xff, 0xff, 0xff, 1, 0x1e, 1, 0x76, 0x6f, 0x72,
  0x62, 0x69, 0x73, 0, 0, 0, 0, 2, 0x44, 0xac, 0, 0, 0, 0, 0, 0, 0, 0xee, 2, 0, 0, 0, 0, 0, 0xb8, 1, 0x4f, 0x67, 0x67, 0x53, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0xff,
  0xff, 0xff, 0xff, 1, 0, 0, 0, 0xff, 0xff, 0xff, 0xff,
]);

const OGG_HEADER_2 = new Uint8Array([
  3, 0x76, 0x6f, 0x72, 0x62, 0x69, 0x73, 0x2c, 0, 0, 0, 0x58, 0x69, 0x70, 0x68, 0x2e, 0x4f, 0x72, 0x67, 0x20, 0x6c, 0x69, 0x62, 0x56, 0x6f, 0x72, 0x62, 0x69, 0x73,
  0x20, 0x49, 0x20, 0x32, 0x30, 0x31, 0x35, 0x30, 0x31, 0x30, 0x35, 0x20, 0x28, 0xe2, 0x9b, 0x84, 0xe2, 0x9b, 0x84, 0xe2, 0x9b, 0x84, 0xe2, 0x9b, 0x84, 0x29,
  0xff, 0, 0, 0, 0xff, 0, 0, 0, 0x54, 0x49, 0x54, 0x4c, 0x45, 0x3d,
]);

const OGG_CONF_1 = new Uint8Array([
  9, 9, 9, 9, 9, 9, 9, 9, 9, 9, 9, 9, 9, 9, 0, 0, 0, 0, 9, 9, 9, 9, 0, 0, 0, 0, 9, 9, 9, 9, 9, 9, 9, 9, 9, 9, 9, 9, 9, 6, 3, 3, 3, 3, 6, 6, 6, 6, 3, 3, 3, 3, 6, 6, 6, 6,
  6, 9, 9, 9, 9, 9, 9, 9, 9, 9, 9, 9, 9, 9, 9, 9, 0, 0, 0, 0, 9, 9, 9, 9, 0, 0, 0, 0,
]);

const OGG_CONF_2 = new Uint8Array([
  ...new Array<number>(55).fill(3), 0, 1, 3, 3, 0, 1, ...new Array<number>(8).fill(3),
]);

function expandMask(mask: Uint8Array): Uint8Array {
  if (mask.length === 128) return mask;
  if (mask.length !== 44) throw new Error("QMC 密钥长度异常。");
  const output = new Uint8Array(128);
  const values = new Map<number, number[]>();
  for (let i = 0; i < 128; i += 1) {
    const index = (i * i + 27) % 256;
    values.set(index, [...(values.get(index) ?? []), i]);
  }
  let cursor = 0;
  for (const [, group] of [...values.entries()].sort((a, b) => a[0] - b[0])) {
    for (const index of group) output[index] = mask[cursor];
    cursor += 1;
  }
  return output;
}

function decryptWithMask(data: Uint8Array, mask: Uint8Array): Uint8Array {
  const output = new Uint8Array(data.length);
  for (let i = 0; i < data.length; i += 1) {
    const keyIndex = i + (i >= 0x8000 ? Math.floor((i - 0x8000) / 0x7fff) + 1 : 0);
    output[i] = data[i] ^ mask[keyIndex % 128];
  }
  return output;
}

function startsWith(data: Uint8Array, signature: Uint8Array): boolean {
  return data.length >= signature.length && signature.every((byte, index) => data[index] === byte);
}

function detectMflacMask(data: Uint8Array): Uint8Array | undefined {
  const searchLength = Math.min(0x8000, data.length - 127);
  for (let offset = 0; offset < searchLength; offset += 128) {
    const mask = data.slice(offset, offset + 128);
    if (startsWith(decryptWithMask(data.slice(0, 4), mask), new Uint8Array([0x66, 0x4c, 0x61, 0x43]))) {
      return mask;
    }
  }
  return undefined;
}

function detectMggMask(data: Uint8Array): Uint8Array | undefined {
  if (data.length < 0x100) return undefined;
  const pageSize = data[0x54] ^ data[0x0c] ^ OGG_HEADER_1[0x0c];
  const expected = new Uint8Array([
    ...OGG_HEADER_1,
    pageSize,
    0xff,
    ...new Array<number>(Math.max(0, pageSize - 2)).fill(0xff),
    0xff,
    ...OGG_HEADER_2,
  ]);
  const confidence = new Uint8Array([
    ...OGG_CONF_1,
    6,
    0,
    ...new Array<number>(Math.max(0, pageSize - 2)).fill(4),
    0,
    ...OGG_CONF_2,
  ]);
  const groups = new Map<number, Map<number, number>>();
  const maskKeys = [...new Set(Array.from({ length: 128 }, (_, i) => (i * i + 27) % 256))].sort((a, b) => a - b);
  const maskIndex = new Map<number, number>();
  maskKeys.forEach((realIndex, index) => maskIndex.set(realIndex, index));

  for (let i = 0; i < 44; i += 1) groups.set(i, new Map());
  for (let i = 0; i < expected.length && i < data.length; i += 1) {
    const weight = confidence[i];
    if (!weight) continue;
    const group = groups.get(maskIndex.get(((i % 128) * (i % 128) + 27) % 256) ?? -1);
    if (!group) continue;
    const value = data[i] ^ expected[i];
    group.set(value, (group.get(value) ?? 0) + weight);
  }

  const mask = new Uint8Array(44);
  for (let i = 0; i < 44; i += 1) {
    const entries = [...(groups.get(i)?.entries() ?? [])].sort((a, b) => b[1] - a[1]);
    if (!entries.length) return undefined;
    mask[i] = entries[0][0];
  }
  const expanded = expandMask(mask);
  return startsWith(decryptWithMask(data.slice(0, 4), expanded), new Uint8Array([0x4f, 0x67, 0x67, 0x53]))
    ? expanded
    : undefined;
}

export function decodeQmcBytes(data: Uint8Array, extension: string): Uint8Array {
  let mask = expandMask(DEFAULT_MASK);
  if (extension.startsWith("mflac")) {
    const detected = detectMflacMask(data);
    if (!detected) throw new Error("无法识别此 MFLAC 文件的密钥。");
    mask = detected;
  } else if (extension.startsWith("mgg")) {
    const detected = detectMggMask(data);
    if (!detected) throw new Error("无法识别此 MGG 文件的密钥。");
    mask = detected;
  }
  return decryptWithMask(data, mask);
}
