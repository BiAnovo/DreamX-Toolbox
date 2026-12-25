import { computed, ref } from "vue";

import type { ColorPalette, ThemeMode } from "@/styles/palette";

export type { ColorPalette, ThemeMode };

const THEME_STORAGE_KEY = "dreamx.toolbox.theme";
const PALETTE_STORAGE_KEY = "dreamx.toolbox.palette";

function loadInitialTheme(): ThemeMode {
  if (typeof window === "undefined") return "dark";
  try {
    const saved = window.localStorage.getItem(THEME_STORAGE_KEY);
    if (saved === "light" || saved === "dark") return saved;
  } catch {
    // Ignore storage errors.
  }
  return "dark";
}

function loadInitialPalette(): ColorPalette {
  if (typeof window === "undefined") return "blue";
  try {
    const saved = window.localStorage.getItem(PALETTE_STORAGE_KEY);
    if (saved === "blue" || saved === "mono") return saved;
  } catch {
    // Ignore storage errors.
  }
  return "blue";
}

const themeMode = ref<ThemeMode>(loadInitialTheme());
const colorPalette = ref<ColorPalette>(loadInitialPalette());

function applyDocumentTheme(mode: ThemeMode): void {
  if (typeof document === "undefined") return;
  document.documentElement.dataset.theme = mode;
  document.documentElement.style.colorScheme = mode;
}

function applyDocumentPalette(palette: ColorPalette): void {
  if (typeof document === "undefined") return;
  document.documentElement.dataset.palette = palette;
}

applyDocumentTheme(themeMode.value);
applyDocumentPalette(colorPalette.value);

function runRippleTransition(applyChange: () => void, event?: MouseEvent): void {
  const doc = document as Document & {
    startViewTransition?: (callback: () => void) => { ready: Promise<void> };
  };
  const reducedMotion = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

  if (!doc.startViewTransition || reducedMotion) {
    applyChange();
    return;
  }

  let x = window.innerWidth - 40;
  let y = 21;
  if (event) {
    const target = event.currentTarget instanceof HTMLElement ? event.currentTarget : null;
    if (target) {
      const rect = target.getBoundingClientRect();
      x = rect.left + rect.width / 2;
      y = rect.top + rect.height / 2;
    } else if (event.clientX || event.clientY) {
      x = event.clientX;
      y = event.clientY;
    }
  }

  const endRadius = Math.hypot(
    Math.max(x, window.innerWidth - x),
    Math.max(y, window.innerHeight - y),
  );

  const transition = doc.startViewTransition(() => {
    applyChange();
  });

  void transition.ready.then(() => {
    document.documentElement.animate(
      {
        clipPath: [
          `circle(0px at ${x}px ${y}px)`,
          `circle(${endRadius}px at ${x}px ${y}px)`,
        ],
      },
      {
        duration: 420,
        easing: "cubic-bezier(0.22, 1, 0.36, 1)",
        pseudoElement: "::view-transition-new(root)",
      },
    );
  });
}

export function useTheme() {
  const isDark = computed(() => themeMode.value === "dark");
  const isMono = computed(() => colorPalette.value === "mono");

  function setTheme(mode: ThemeMode): void {
    themeMode.value = mode;
    applyDocumentTheme(mode);
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, mode);
    } catch {
      // Ignore storage errors.
    }
  }

  function setPalette(palette: ColorPalette): void {
    colorPalette.value = palette;
    applyDocumentPalette(palette);
    try {
      window.localStorage.setItem(PALETTE_STORAGE_KEY, palette);
    } catch {
      // Ignore storage errors.
    }
  }

  function toggleTheme(event?: MouseEvent): void {
    const nextMode: ThemeMode = themeMode.value === "dark" ? "light" : "dark";
    runRippleTransition(() => setTheme(nextMode), event);
  }

  function togglePalette(event?: MouseEvent): void {
    const nextPalette: ColorPalette = colorPalette.value === "blue" ? "mono" : "blue";
    runRippleTransition(() => setPalette(nextPalette), event);
  }

  return {
    themeMode,
    colorPalette,
    isDark,
    isMono,
    setTheme,
    setPalette,
    toggleTheme,
    togglePalette,
  };
}
