export const THEMES = ['system', 'light', 'dark'] as const
export type Theme = (typeof THEMES)[number]

export function savedTheme(): Theme {
  const saved = localStorage.getItem('theme')
  return THEMES.find((theme) => theme === saved) ?? 'system'
}

/** The colours in index.css follow `color-scheme`, so this is all a theme has to change. */
export function applyTheme(theme: Theme) {
  localStorage.setItem('theme', theme)
  document.documentElement.style.colorScheme = theme === 'system' ? 'light dark' : theme
}
