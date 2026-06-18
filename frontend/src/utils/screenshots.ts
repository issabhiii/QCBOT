/** Build URL for a screenshot path stored relative to /screenshots/. */
export function screenshotUrl(path?: string | null): string | null {
  if (!path) return null;
  if (path.startsWith('http://') || path.startsWith('https://')) return path;
  const normalized = path.replace(/\\/g, '/').replace(/^\/+/, '');
  return `/screenshots/${normalized}`;
}
