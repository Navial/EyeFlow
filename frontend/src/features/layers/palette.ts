import type { ResolvedTheme } from '../../state/theme'

/**
 * Palette catégorielle de référence (8 teintes dans un ordre fixe, validée pour l'écart entre teintes voisines,
 * y compris en vision des couleurs altérée). Au-delà de 8 couches, les plus petites sont réunies dans « Autres » :
 * on ne fabrique jamais une 9e teinte.
 */
export const CATEGORICAL: Record<ResolvedTheme, string[]> = {
  light: ['#2a78d6', '#eb6834', '#1baf7a', '#eda100', '#e87ba4', '#008300', '#6250d6', '#e34948'],
  dark: ['#3987e5', '#d95926', '#199e70', '#c98500', '#d55181', '#008300', '#9085e9', '#e66767'],
}

export const OTHERS_COLOR: Record<ResolvedTheme, string> = { light: '#8a95a1', dark: '#7a8591' }

/** Couleurs du graphique : mêmes valeurs que les variables CSS de styles.css (ECharts dessine en canvas). */
export const CHART_INK: Record<ResolvedTheme, { ink: string; ink2: string; muted: string; line: string; surface: string; accent: string }> = {
  light: { ink: '#16212b', ink2: '#4a5866', muted: '#7c8996', line: '#dde3e9', surface: '#ffffff', accent: '#1d4e89' },
  dark: { ink: '#e6ebf0', ink2: '#a9b5c0', muted: '#7b8794', line: '#2a343e', surface: '#171e25', accent: '#6aa8f0' },
}
