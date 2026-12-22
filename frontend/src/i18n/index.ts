import { computed, ref } from "vue";

export type AppLocale = "zh-CN" | "en-US";

const STORAGE_KEY = "dreamx.locale.v1";

function detectInitialLocale(): AppLocale {
  if (typeof window === "undefined") return "zh-CN";
  const saved = window.localStorage.getItem(STORAGE_KEY);
  if (saved === "zh-CN" || saved === "en-US") return saved;
  return "zh-CN";
}

const currentLocale = ref<AppLocale>(detectInitialLocale());

export function setAppLocale(next: AppLocale): void {
  currentLocale.value = next;
  if (typeof window !== "undefined") {
    window.localStorage.setItem(STORAGE_KEY, next);
    document.documentElement.lang = next;
  }
}

export function toggleAppLocale(): void {
  setAppLocale(currentLocale.value === "zh-CN" ? "en-US" : "zh-CN");
}

export function useI18n() {
  const locale = currentLocale;
  const isEn = computed(() => currentLocale.value === "en-US");

  /** Pick between Chinese and English copy concisely without duplicating huge dictionaries. */
  function bi(zh: string, en: string): string {
    return currentLocale.value === "en-US" ? en : zh;
  }

  return {
    locale,
    isEn,
    bi,
    setLocale: setAppLocale,
    toggleLocale: toggleAppLocale,
  };
}
