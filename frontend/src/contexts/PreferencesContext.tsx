import {
  createContext,
  useCallback,
  useContext,
  useState,
  type ReactNode,
} from "react";
import type { LanguagePreference } from "../types/app";

const LANG_STORAGE_KEY = "sarvaai-language";

interface PreferencesContextValue {
  language: LanguagePreference;
  setLanguage: (lang: LanguagePreference) => void;
  contextPanelOpen: boolean;
  setContextPanelOpen: (open: boolean) => void;
  toggleContextPanel: () => void;
}

const PreferencesContext = createContext<PreferencesContextValue | null>(null);

function readStoredLanguage(): LanguagePreference {
  try {
    const val = localStorage.getItem(LANG_STORAGE_KEY);
    if (val === "both" || val === "en" || val === "te") return val;
  } catch {
    // Ignore storage errors
  }
  return "both";
}

export function PreferencesProvider({ children }: { children: ReactNode }) {
  const [language, setLanguageState] = useState<LanguagePreference>(readStoredLanguage);
  const [contextPanelOpen, setContextPanelOpen] = useState(false);

  const setLanguage = useCallback((lang: LanguagePreference) => {
    setLanguageState(lang);
    try {
      localStorage.setItem(LANG_STORAGE_KEY, lang);
    } catch {
      // Ignore storage errors
    }
  }, []);

  const toggleContextPanel = useCallback(() => {
    setContextPanelOpen((prev) => !prev);
  }, []);

  return (
    <PreferencesContext.Provider
      value={{
        language,
        setLanguage,
        contextPanelOpen,
        setContextPanelOpen,
        toggleContextPanel,
      }}
    >
      {children}
    </PreferencesContext.Provider>
  );
}

export function usePreferences(): PreferencesContextValue {
  const ctx = useContext(PreferencesContext);
  if (!ctx) throw new Error("usePreferences must be used inside PreferencesProvider");
  return ctx;
}
