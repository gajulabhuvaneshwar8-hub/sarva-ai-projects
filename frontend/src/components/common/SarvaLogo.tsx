interface SarvaLogoProps {
  showTagline?: boolean;
  compact?: boolean;
}

const CHAKRA_OUTER_PATH =
  "M14.23 6.87L16.46 2.81L17.77 6.87L19.03 7.21L22.99 4.81L22.10 8.98L23.02 9.90L27.65 9.80L24.79 12.97L25.13 14.23L29.19 16.46L25.13 17.77L24.79 19.03L27.19 22.99L23.02 22.10L22.10 23.02L22.20 27.65L19.03 24.79L17.77 25.13L15.54 29.19L14.23 25.13L12.97 24.79L9.01 27.19L9.90 23.02L8.98 22.10L4.35 22.20L7.21 19.03L6.87 17.77L2.81 15.54L6.87 14.23L7.21 12.97L4.81 9.01L8.98 9.90L9.90 8.98L9.80 4.35L12.97 7.21Z" +
  " M16 8.2a7.8 7.8 0 1 0 0 15.6a7.8 7.8 0 1 0 0-15.6Z";

const CHAKRA_SPOKES_PATH =
  "M16.00 11.80L16.00 8.20M16.00 20.20L16.00 23.80" +
  "M18.10 12.36L19.90 9.24M13.90 19.64L12.10 22.76" +
  "M19.64 13.90L22.76 12.10M12.36 18.10L9.24 19.90" +
  "M20.20 16.00L23.80 16.00M11.80 16.00L8.20 16.00" +
  "M19.64 18.10L22.76 19.90M12.36 13.90L9.24 12.10" +
  "M18.10 19.64L19.90 22.76M13.90 12.36L12.10 9.24";

export function SarvaLogo({ showTagline = false, compact = false }: SarvaLogoProps) {
  return (
    <div className="flex items-center gap-2.5">
      <div
        className={`flex shrink-0 items-center justify-center rounded-xl border border-zinc-900/10 bg-[#111111] text-white shadow-sm dark:border-zinc-200/20 dark:bg-white dark:text-[#09090B] ${
          compact ? "h-8 w-8" : "h-9 w-9"
        }`}
        aria-hidden="true"
      >
        <svg viewBox="0 0 32 32" className="h-[22px] w-[22px] animate-chakra-slow" fill="none">
          {/* Outer 12-tooth Sudarshana Chakra discus silhouette */}
          <path d={CHAKRA_OUTER_PATH} fill="currentColor" fillRule="evenodd" />
          {/* 12 symmetrical geometric radiating spokes */}
          <path d={CHAKRA_SPOKES_PATH} stroke="currentColor" strokeWidth="1.05" strokeLinecap="round" />
          {/* Inner spoke ring & central hub core */}
          <circle cx="16" cy="16" r="4.1" stroke="currentColor" strokeWidth="1.1" />
          <circle cx="16" cy="16" r="2.2" fill="currentColor" />
        </svg>
      </div>
      <div className="min-w-0 leading-tight">
        <span className="block truncate text-base font-bold tracking-tight text-ink-primary">
          Sarva<span className="text-zinc-500 dark:text-zinc-400">AI</span>
        </span>
        {showTagline && (
          <span className="block truncate text-[11px] font-medium text-ink-secondary">
            Every Question. Every Language.
          </span>
        )}
      </div>
    </div>
  );
}
