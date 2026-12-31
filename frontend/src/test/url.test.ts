import { describe, expect, it } from "vitest";
import { isSafeUrl } from "../utils/url";

describe("isSafeUrl", () => {
  it("allows explicit http and https URLs including padded whitespace", () => {
    expect(isSafeUrl("https://icar.org.in/advisory")).toBe(true);
    expect(isSafeUrl("http://localhost:8000/api/v1/health")).toBe(true);
    expect(isSafeUrl("  https://example.org/path?q=1#top  ")).toBe(true);
  });

  it("rejects dangerous schemes, relative paths, empty, and malformed URLs", () => {
    expect(isSafeUrl("javascript:alert(1)")).toBe(false);
    expect(isSafeUrl("JAVASCRIPT:alert(1)")).toBe(false);
    expect(isSafeUrl("data:text/html,<script>alert(1)</script>")).toBe(false);
    expect(isSafeUrl("vbscript:msgbox(1)")).toBe(false);
    expect(isSafeUrl("/relative/path")).toBe(false);
    expect(isSafeUrl("example.org")).toBe(false);
    expect(isSafeUrl("")).toBe(false);
    expect(isSafeUrl("   ")).toBe(false);
    expect(isSafeUrl(null)).toBe(false);
    expect(isSafeUrl(undefined)).toBe(false);
    expect(isSafeUrl("not a url")).toBe(false);
  });
});
