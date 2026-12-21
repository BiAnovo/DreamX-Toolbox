const invalidWindowsCharacters = /[<>:"/\\|?*]/;
const invalidWindowsCharactersGlobal = /[<>:"/\\|?*]/g;
const reservedWindowsName = /^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)/i;

function isControlCharacter(character: string): boolean {
  return (character.codePointAt(0) ?? 0) <= 0x1f;
}

function containsControlCharacter(value: string): boolean {
  return Array.from(value).some(isControlCharacter);
}

export function sanitizeBasename(value: string): string {
  let result = Array.from(value.trim(), (character) => (isControlCharacter(character) ? "_" : character))
    .join("")
    .replace(invalidWindowsCharactersGlobal, "_")
    .replace(/[. ]+$/g, "");
  if (!result) result = "timeline";
  if (reservedWindowsName.test(result)) result = `_${result}`;
  return result.slice(0, 240);
}

export function validateBasename(value: string): string | null {
  const normalized = value.trim();
  if (!normalized) return "交付名称不能为空";
  if (normalized.length > 240) return "交付名称不能超过 240 个字符";
  if (invalidWindowsCharacters.test(normalized) || containsControlCharacter(normalized)) {
    return "交付名称包含 Windows 文件名不支持的字符";
  }
  if (reservedWindowsName.test(normalized)) return "交付名称是 Windows 保留名称";
  if (/[. ]$/.test(normalized)) return "交付名称不能以句点或空格结尾";
  return null;
}
