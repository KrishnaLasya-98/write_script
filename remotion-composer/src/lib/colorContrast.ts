/**
 * Shared color contrast helpers for Remotion overlays.
 * Used by SectionTitle / StatReveal — not a scene type.
 */

export function hexToRgb(hex: string): { r: number; g: number; b: number } {
  const clean = (hex || "").replace("#", "").trim();
  if (clean.length === 3) {
    const [a, b, c] = clean.split("");
    const full = `${a}${a}${b}${b}${c}${c}`;
    const n = parseInt(full, 16);
    return { r: (n >> 16) & 255, g: (n >> 8) & 255, b: n & 255 };
  }
  if (clean.length >= 6) {
    const n = parseInt(clean.slice(0, 6), 16);
    if (!Number.isNaN(n)) {
      return { r: (n >> 16) & 255, g: (n >> 8) & 255, b: n & 255 };
    }
  }
  // Fallback: treat unknown as mid-gray
  return { r: 128, g: 128, b: 128 };
}

/** Relative luminance threshold — matches Explainer treatment. */
export function isLightColor(hex: string): boolean {
  const { r, g, b } = hexToRgb(hex);
  return (r * 299 + g * 587 + b * 114) / 1000 > 128;
}

/**
 * Pick a readable foreground for a surface.
 * If `preferred` already contrasts with `background`, keep it; otherwise flip.
 */
export function readableTextOn(
  background: string,
  preferred?: string
): string {
  const bgLight = isLightColor(background);
  const dark = "#111827";
  const light = "#F8FAFC";
  if (!preferred) {
    return bgLight ? dark : light;
  }
  const prefLight = isLightColor(preferred);
  if (prefLight === bgLight) {
    return bgLight ? dark : light;
  }
  return preferred;
}

export function titleTextShadow(background: string): string {
  return isLightColor(background)
    ? "0 1px 2px rgba(255,255,255,0.85)"
    : "0 2px 8px rgba(0,0,0,0.6)";
}
