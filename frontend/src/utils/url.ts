/**
 * Validate that an external URL uses an explicit HTTP or HTTPS scheme.
 * Rejects javascript:, data:, vbscript:, relative, and malformed URLs.
 */
export function isSafeUrl(url: string | null | undefined): boolean {
  if (!url) return false;
  const trimmed = url.trim();
  if (!trimmed) return false;
  try {
    const parsed = new URL(trimmed);
    return parsed.protocol === "https:" || parsed.protocol === "http:";
  } catch {
    return false;
  }
}
