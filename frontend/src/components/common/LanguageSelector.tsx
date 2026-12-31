import type { LanguagePreference } from "../../types/app";

interface LanguageSelectorProps {
  value: LanguagePreference;
  onChange: (value: LanguagePreference) => void;
  size?: "sm" | "md";
}

const OPTIONS: Array<{ value: LanguagePreference; label: string; langAttr?: string }> = [
  { value: "both", label: "Both" },
  { value: "en", label: "English" },
  { value: "te", label: "తెలుగు", langAttr: "te" },
];

export function LanguageSelector({ value, onChange, size = "sm" }: LanguageSelectorProps) {
  return (
    <div
      role="group"
      aria-label="Response language preference"
      className="inline-flex items-center rounded-lg border border-surface-border bg-surface-subtle p-0.5"
    >
      {OPTIONS.map((opt) => {
        const active = value === opt.value;
        return (
          <button
            key={opt.value}
            type="button"
            aria-pressed={active}
            onClick={() => onChange(opt.value)}
            lang={opt.langAttr}
            className={`rounded-md font-medium transition-colors whitespace-nowrap ${
              size === "sm" ? "px-2.5 py-1 text-xs min-h-[28px]" : "px-3.5 py-2 text-sm min-h-[38px]"
            } ${
              active
                ? "bg-surface-card text-brand-primary shadow-sm"
                : "text-ink-secondary hover:text-ink-primary"
            }`}
          >
            {opt.label}
          </button>
        );
      })}
    </div>
  );
}
