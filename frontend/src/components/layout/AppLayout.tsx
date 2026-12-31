import { useState, type ReactNode } from "react";
import { useLocation } from "react-router-dom";
import { SIDEBAR_NAV_ITEMS } from "../../data/navigation";
import { Sidebar } from "./Sidebar";
import { TopBar } from "./TopBar";
import { ContextPanel } from "./ContextPanel";
import { LanguageSelector } from "../common/LanguageSelector";
import { usePreferences } from "../../contexts/PreferencesContext";

export function AppLayout({ children }: { children: ReactNode }) {
  const [mobileOpen, setMobileOpen] = useState(false);
  const location = useLocation();
  const { language, setLanguage } = usePreferences();

  const activeNav = SIDEBAR_NAV_ITEMS.find((item) =>
    item.path === "/" ? location.pathname === "/" : location.pathname.startsWith(item.path)
  );
  const authLabels: Record<string, string> = {
    "/login": "Sign In",
    "/register": "Create Account",
    "/forgot-password": "Forgot Password",
    "/reset-password": "Reset Password",
  };
  const pageLabel =
    authLabels[location.pathname] ??
    (location.pathname.startsWith("/chat") ? "Chat" : (activeNav?.label ?? "SarvaAI"));

  return (
    <div className="relative flex min-h-dvh bg-transparent text-ink-primary">
      <div className="sarva-grid-bg" aria-hidden="true" />

      <a href="#main-content" className="skip-link visually-hidden">
        Skip to main content
      </a>

      <Sidebar mobileOpen={mobileOpen} onCloseMobile={() => setMobileOpen(false)} />

      <div className="relative z-10 flex min-w-0 flex-1 flex-col">
        <TopBar
          mobileOpen={mobileOpen}
          onOpenMobile={() => setMobileOpen(true)}
          pageLabel={pageLabel}
        />

        {/* Mobile language switcher bar */}
        <div className="flex items-center justify-between border-b border-zinc-200 bg-white/90 px-4 py-2 backdrop-blur-md dark:border-zinc-800/80 dark:bg-zinc-950/90 sm:hidden">
          <span className="text-xs font-medium text-ink-secondary">Language</span>
          <LanguageSelector value={language} onChange={setLanguage} size="sm" />
        </div>

        <main id="main-content" tabIndex={-1} className="flex-1 px-4 py-6 sm:px-6 lg:px-8 focus:outline-none">
          <div className="mx-auto w-full max-w-5xl">{children}</div>
        </main>
      </div>

      <ContextPanel />
    </div>
  );
}
