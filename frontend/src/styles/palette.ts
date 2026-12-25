export type ThemeMode = "dark" | "light";
export type ColorPalette = "blue" | "mono";

export interface SurfacePalette {
  bgChrome: string;
  bgCanvas: string;
  bgElevated: string;
  bgSurface: string;
  bgPopover: string;
  bgHover: string;
  bgActive: string;
  bgInput: string;
  bgInputHover: string;
  bgInputFocus: string;
  bgDisabled: string;
  borderHairline: string;
  borderSubtle: string;
  borderStrong: string;
  textPrimary: string;
  textSecondary: string;
  textMuted: string;
  toneSuccess: string;
  toneWarning: string;
  toneDanger: string;
  shadowPopover: string;
  shadowModal: string;
  shadowMessage: string;
}

export interface AccentPalette {
  accent: string;
  accentHover: string;
  accentPressed: string;
  accentSoft: string;
  accentSoftHover: string;
  accentBorder: string;
  accentFocusRing: string;
  accentText: string;
  checkMark: string;
  ctaBg: string;
  ctaHover: string;
  ctaPressed: string;
  ctaText: string;
}

export const SURFACE_PALETTES: Record<ThemeMode, Record<ColorPalette, SurfacePalette>> = {
  dark: {
    /* Neutral Studio Charcoal (NO heavy navy/blue surface wash) + Brand Gradient Accents */
    blue: {
      bgChrome: "#101116",
      bgCanvas: "#101116",
      bgElevated: "#16181F",
      bgSurface: "#1D2029",
      bgPopover: "#232732",
      bgHover: "rgba(255, 255, 255, 0.055)",
      bgActive: "#1D2029",
      bgInput: "#14161D",
      bgInputHover: "#181B23",
      bgInputFocus: "#1B1E28",
      bgDisabled: "rgba(255, 255, 255, 0.04)",
      borderHairline: "rgba(255, 255, 255, 0.07)",
      borderSubtle: "rgba(255, 255, 255, 0.11)",
      borderStrong: "rgba(255, 255, 255, 0.20)",
      textPrimary: "#F4F6FA",
      textSecondary: "#9BA3B4",
      textMuted: "#687082",
      toneSuccess: "#3ECF8E",
      toneWarning: "#E5A93C",
      toneDanger: "#EF5B67",
      shadowPopover: "0 18px 44px rgba(0, 0, 0, 0.58), 0 0 0 1px rgba(255, 255, 255, 0.09)",
      shadowModal: "0 28px 72px rgba(0, 0, 0, 0.74), 0 0 0 1px rgba(255, 255, 255, 0.09)",
      shadowMessage: "0 12px 32px rgba(0, 0, 0, 0.56)",
    },
    /* Deeper Obsidian Monochrome (Noticeably deeper pure black, zero color) */
    mono: {
      bgChrome: "#09090B",
      bgCanvas: "#09090B",
      bgElevated: "#101013",
      bgSurface: "#17171B",
      bgPopover: "#1E1E23",
      bgHover: "rgba(255, 255, 255, 0.05)",
      bgActive: "#1B1B20",
      bgInput: "#101013",
      bgInputHover: "#141418",
      bgInputFocus: "#17171B",
      bgDisabled: "rgba(255, 255, 255, 0.04)",
      borderHairline: "rgba(255, 255, 255, 0.07)",
      borderSubtle: "rgba(255, 255, 255, 0.12)",
      borderStrong: "rgba(255, 255, 255, 0.22)",
      textPrimary: "#FAFAFA",
      textSecondary: "#A1A1AA",
      textMuted: "#71717A",
      toneSuccess: "#3ECF8E",
      toneWarning: "#E5A93C",
      toneDanger: "#EF5B67",
      shadowPopover: "0 18px 42px rgba(0, 0, 0, 0.68), 0 0 0 1px rgba(255, 255, 255, 0.09)",
      shadowModal: "0 28px 72px rgba(0, 0, 0, 0.82), 0 0 0 1px rgba(255, 255, 255, 0.09)",
      shadowMessage: "0 12px 32px rgba(0, 0, 0, 0.62)",
    },
  },
  light: {
    blue: {
      bgChrome: "#FFFFFF",
      bgCanvas: "#FFFFFF",
      bgElevated: "#F7F8FA",
      bgSurface: "#EFF1F5",
      bgPopover: "#FFFFFF",
      bgHover: "rgba(13, 15, 18, 0.045)",
      bgActive: "#EFF1F5",
      bgInput: "#FFFFFF",
      bgInputHover: "#FAFBFD",
      bgInputFocus: "#FFFFFF",
      bgDisabled: "rgba(13, 15, 18, 0.04)",
      borderHairline: "#E5E7EB",
      borderSubtle: "#E5E7EB",
      borderStrong: "#D1D5DB",
      textPrimary: "#0D0F12",
      textSecondary: "#525866",
      textMuted: "#868C98",
      toneSuccess: "#15803D",
      toneWarning: "#B45309",
      toneDanger: "#B91C1C",
      shadowPopover: "0 12px 32px rgba(13, 15, 18, 0.12), 0 0 0 1px #E5E7EB",
      shadowModal: "0 20px 52px rgba(13, 15, 18, 0.16), 0 0 0 1px #E5E7EB",
      shadowMessage: "0 10px 28px rgba(13, 15, 18, 0.11)",
    },
    mono: {
      bgChrome: "#FFFFFF",
      bgCanvas: "#FFFFFF",
      bgElevated: "#F7F7F8",
      bgSurface: "#EEEEF0",
      bgPopover: "#FFFFFF",
      bgHover: "rgba(24, 24, 27, 0.045)",
      bgActive: "#E4E4E7",
      bgInput: "#FFFFFF",
      bgInputHover: "#FAFAFA",
      bgInputFocus: "#FFFFFF",
      bgDisabled: "rgba(24, 24, 27, 0.04)",
      borderHairline: "#E4E4E7",
      borderSubtle: "#E4E4E7",
      borderStrong: "#D4D4D8",
      textPrimary: "#18181B",
      textSecondary: "#52525B",
      textMuted: "#84848E",
      toneSuccess: "#15803D",
      toneWarning: "#B45309",
      toneDanger: "#B91C1C",
      shadowPopover: "0 12px 32px rgba(0, 0, 0, 0.11), 0 0 0 1px #E4E4E7",
      shadowModal: "0 20px 52px rgba(0, 0, 0, 0.15), 0 0 0 1px #E4E4E7",
      shadowMessage: "0 10px 28px rgba(0, 0, 0, 0.10)",
    },
  },
};

export const ACCENT_PALETTES: Record<ThemeMode, Record<ColorPalette, AccentPalette>> = {
  dark: {
    /* Crisp Ice-Blue (#60A5FA) for small readable text/focus + DreamX Gradient for icons/CTA */
    blue: {
      accent: "#60A5FA",
      accentHover: "#93C5FD",
      accentPressed: "#3B82F6",
      accentSoft: "rgba(96, 165, 250, 0.13)",
      accentSoftHover: "rgba(96, 165, 250, 0.21)",
      accentBorder: "rgba(96, 165, 250, 0.38)",
      accentFocusRing: "rgba(96, 165, 250, 0.22)",
      accentText: "#93C5FD",
      checkMark: "#0D0E12",
      ctaBg: "#4F46E5",
      ctaHover: "#6366F1",
      ctaPressed: "#4338CA",
      ctaText: "#FFFFFF",
    },
    mono: {
      accent: "#E4E4E7",
      accentHover: "#FFFFFF",
      accentPressed: "#D4D4D8",
      accentSoft: "rgba(255, 255, 255, 0.10)",
      accentSoftHover: "rgba(255, 255, 255, 0.16)",
      accentBorder: "rgba(255, 255, 255, 0.30)",
      accentFocusRing: "rgba(255, 255, 255, 0.16)",
      accentText: "#FAFAFA",
      checkMark: "#09090B",
      ctaBg: "#F4F4F5",
      ctaHover: "#FFFFFF",
      ctaPressed: "#E4E4E7",
      ctaText: "#09090B",
    },
  },
  light: {
    blue: {
      accent: "#4F46E5",
      accentHover: "#4338CA",
      accentPressed: "#3730A3",
      accentSoft: "#EEF2FF",
      accentSoftHover: "#E0E7FF",
      accentBorder: "rgba(79, 70, 229, 0.34)",
      accentFocusRing: "rgba(79, 70, 229, 0.18)",
      accentText: "#4F46E5",
      checkMark: "#FFFFFF",
      ctaBg: "#4F46E5",
      ctaHover: "#4338CA",
      ctaPressed: "#3730A3",
      ctaText: "#FFFFFF",
    },
    mono: {
      accent: "#18181B",
      accentHover: "#09090B",
      accentPressed: "#27272A",
      accentSoft: "rgba(24, 24, 27, 0.08)",
      accentSoftHover: "rgba(24, 24, 27, 0.13)",
      accentBorder: "rgba(24, 24, 27, 0.28)",
      accentFocusRing: "rgba(24, 24, 27, 0.15)",
      accentText: "#18181B",
      checkMark: "#FFFFFF",
      ctaBg: "#18181B",
      ctaHover: "#27272A",
      ctaPressed: "#09090B",
      ctaText: "#FFFFFF",
    },
  },
};
