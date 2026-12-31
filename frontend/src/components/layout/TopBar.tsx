import { Menu, PanelRight } from "lucide-react";
import { usePreferences } from "../../contexts/PreferencesContext";
import { LanguageSelector } from "../common/LanguageSelector";
import { ThemeToggle } from "../common/ThemeToggle";
import { SarvaLogo } from "../common/SarvaLogo";

interface TopBarProps {
  mobileOpen: boolean;
  onOpenMobile: () => void;
  pageLabel: string;
}

export function TopBar({ mobileOpen, onOpenMobile, pageLabel }: TopBarProps) {
  const { language, setLanguage, contextPanelOpen, toggleContextPanel } = usePreferences();

  return (
    <header className="flex h-16 shrink-0 items-center justify-between gap-3 border-b border-zinc-200 bg-white/90 px-4 backdrop-blur-md dark:border-zinc-800/80 dark:bg-zinc-950/90 sm:px-6">
      <div className="flex min-w-0 items-center gap-3">
        <button
          type="button"
          onClick={onOpenMobile}
          aria-label="Open navigation menu"
          aria-controls="mobile-nav-drawer"
          aria-expanded={mobileOpen}
          className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border border-surface-border bg-surface-card text-ink-primary hover:bg-surface-subtle lg:hidden"
        >
          <Menu className="h-5 w-5" aria-hidden="true" />
        </button>

        <div className="lg:hidden">
          <SarvaLogo compact />
        </div>

        <span className="hidden truncate text-sm font-semibold text-ink-primary lg:block">
          {pageLabel}
        </span>
      </div>

      <div className="flex items-center gap-2 sm:gap-3">
        <div className="hidden sm:block">
          <LanguageSelector value={language} onChange={setLanguage} size="sm" />
        </div>
        <ThemeToggle />
        <button
          type="button"
          onClick={toggleContextPanel}
          aria-label={contextPanelOpen ? "Hide context panel" : "Show context panel"}
          aria-pressed={contextPanelOpen}
          className={`hidden xl:inline-flex h-9 w-9 items-center justify-center rounded-lg border transition-colors ${
            contextPanelOpen
              ? "border-brand-primary/40 bg-brand-soft text-brand-primary"
              : "border-surface-border bg-surface-card text-ink-secondary hover:bg-surface-subtle hover:text-ink-primary"
          }`}
        >
          <PanelRight className="h-4 w-4" aria-hidden="true" />
        </button>
      </div>
    </header>
  );
}
