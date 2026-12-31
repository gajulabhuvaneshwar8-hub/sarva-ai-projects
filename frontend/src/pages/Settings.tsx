import { useEffect, useState, type FormEvent } from "react";
import { CheckCircle2, Globe2, Loader2, LogOut, Monitor, Moon, RefreshCw, Save, Server, Settings as SettingsIcon, Shield, Sun } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../contexts/AuthContext";
import { useTheme } from "../contexts/ThemeContext";
import { usePreferences } from "../contexts/PreferencesContext";
import { useToast } from "../contexts/ToastContext";
import { useDocumentTitle } from "../hooks/useDocumentTitle";
import { fetchReadiness, updateCurrentProfile } from "../services/api";
import type { ReadinessResponse } from "../types/api";
import type { ThemeMode } from "../types/app";
import { ModuleHeader } from "../components/common/ModuleHeader";
import { LanguageSelector } from "../components/common/LanguageSelector";
import { ErrorState, LoadingSkeleton } from "../components/common/StateViews";

export default function Settings() {
  useDocumentTitle("Settings");
  const navigate = useNavigate();
  const { user, profile, accessToken, profileError, signOut, refreshProfile } = useAuth();
  const { themeMode, setThemeMode, systemPrefersDark } = useTheme();
  const { language, setLanguage } = usePreferences();
  const { pushToast } = useToast();

  const [fullName, setFullName] = useState(profile?.full_name ?? "");
  const [savingProfile, setSavingProfile] = useState(false);

  const [readiness, setReadiness] = useState<ReadinessResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setFullName(profile?.full_name ?? (user?.user_metadata?.full_name as string | undefined) ?? "");
  }, [profile, user]);

  const handleSaveProfile = async (event: FormEvent) => {
    event.preventDefault();
    if (!accessToken || !fullName.trim()) return;
    setSavingProfile(true);
    try {
      await updateCurrentProfile(accessToken, {
        full_name: fullName.trim(),
        preferred_language: language,
        theme_mode: themeMode,
      });
      await refreshProfile();
      pushToast({ title: "Profile saved", variant: "success" });
    } catch (err) {
      pushToast({
        title: "Failed to save profile",
        description: err instanceof Error ? err.message : "Backend request failed.",
        variant: "error",
      });
    } finally {
      setSavingProfile(false);
    }
  };

  const handleSignOut = async () => {
    const result = await signOut();
    if (result.error) {
      pushToast({ title: "Sign out failed", description: result.error, variant: "error" });
    } else {
      navigate("/login");
    }
  };

  const loadReadiness = async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchReadiness();
      setReadiness(data);
    } catch (err) {
      setReadiness(null);
      setError(
        err instanceof Error
          ? err.message
          : "Could not reach /api/v1/health/ready. Ensure the FastAPI backend is running."
      );
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadReadiness();
  }, []);

  const themeOptions: Array<{ mode: ThemeMode; label: string; description: string; icon: typeof Sun }> = [
    { mode: "light", label: "Light", description: "Clean daylight workspace (default)", icon: Sun },
    { mode: "dark", label: "Dark", description: "Low-glare evening workspace", icon: Moon },
    {
      mode: "system",
      label: "System",
      description: `Follow OS setting (currently ${systemPrefersDark ? "dark" : "light"})`,
      icon: Monitor,
    },
  ];

  return (
    <div className="space-y-6 pb-8">
      <ModuleHeader
        icon={SettingsIcon}
        title="Settings"
        teluguTitle="సెట్టింగ్స్"
        subtitle="Manage your profile, theme appearance, default bilingual response format, and live backend readiness."
      />

      {/* Account & Profile */}
      <section className="rounded-2xl border border-surface-border bg-surface-card p-6 shadow-sm space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="flex items-center gap-2 text-base font-semibold text-ink-primary">
              <Shield className="h-4 w-4 text-brand-primary" aria-hidden="true" />
              Account &amp; Profile
            </h2>
            <p className="mt-0.5 text-xs text-ink-secondary">
              {user ? `Signed in as ${user.email}` : "Not signed in"}
            </p>
          </div>
          {user && (
            <button
              type="button"
              onClick={() => void handleSignOut()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-surface-border bg-surface-bg px-3 py-1.5 text-xs font-medium text-ink-primary hover:border-red-300 hover:text-red-600"
            >
              <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
              Sign out
            </button>
          )}
        </div>

        {profileError && (
          <ErrorState
            title="Profile sync unavailable"
            message={profileError}
            onRetry={() => void refreshProfile()}
          />
        )}

        {user && (
          <form onSubmit={handleSaveProfile} className="flex flex-col gap-3 sm:flex-row sm:items-end">
            <div className="flex-1">
              <label htmlFor="profile-full-name" className="block text-xs font-medium text-ink-secondary">
                Display name
              </label>
              <input
                id="profile-full-name"
                type="text"
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                placeholder="Your full name"
                className="mt-1.5 h-10 w-full rounded-lg border border-surface-border bg-surface-bg px-3 text-sm text-ink-primary"
              />
            </div>
            <button
              type="submit"
              disabled={savingProfile || !fullName.trim()}
              className="inline-flex h-10 items-center justify-center gap-1.5 rounded-xl bg-brand-primary px-4 text-xs font-semibold text-white hover:bg-brand-hover disabled:opacity-50"
            >
              {savingProfile ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
              ) : (
                <Save className="h-3.5 w-3.5" aria-hidden="true" />
              )}
              Save to profile
            </button>
          </form>
        )}
      </section>

      {/* Appearance */}
      <section className="rounded-2xl border border-surface-border bg-surface-card p-6 shadow-sm space-y-4">
        <div>
          <h2 className="text-base font-semibold text-ink-primary">Appearance</h2>
          <p className="text-xs text-ink-secondary">
            Choose light mode, dark mode, or follow your operating system preference.
          </p>
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3" role="radiogroup" aria-label="Theme mode">
          {themeOptions.map((opt) => {
            const Icon = opt.icon;
            const active = themeMode === opt.mode;
            return (
              <button
                key={opt.mode}
                type="button"
                role="radio"
                aria-checked={active}
                onClick={() => setThemeMode(opt.mode)}
                className={`flex items-start gap-3 rounded-xl border p-4 text-left transition-colors ${
                  active
                    ? "border-brand-primary bg-brand-soft"
                    : "border-surface-border bg-surface-bg hover:border-brand-primary/40"
                }`}
              >
                <Icon
                  className={`mt-0.5 h-4 w-4 shrink-0 ${
                    active ? "text-brand-primary" : "text-ink-secondary"
                  }`}
                  aria-hidden="true"
                />
                <div>
                  <p className="text-sm font-semibold text-ink-primary">{opt.label}</p>
                  <p className="mt-0.5 text-xs text-ink-secondary">{opt.description}</p>
                </div>
              </button>
            );
          })}
        </div>
      </section>

      {/* Language Preference */}
      <section className="rounded-2xl border border-surface-border bg-surface-card p-6 shadow-sm space-y-4">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h2 className="flex items-center gap-2 text-base font-semibold text-ink-primary">
              <Globe2 className="h-4 w-4 text-brand-primary" aria-hidden="true" />
              Default Answer Language
            </h2>
            <p className="mt-0.5 text-xs text-ink-secondary">
              Controls whether answers show Simple English, Simple Telugu, or both side-by-side.
            </p>
          </div>
          <LanguageSelector value={language} onChange={setLanguage} size="md" />
        </div>
      </section>

      {/* Live Backend Readiness */}
      <section className="rounded-2xl border border-surface-border bg-surface-card p-6 shadow-sm space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="flex items-center gap-2 text-base font-semibold text-ink-primary">
              <Server className="h-4 w-4 text-brand-primary" aria-hidden="true" />
              Backend Readiness &amp; Provider Status
            </h2>
            <p className="mt-0.5 text-xs text-ink-secondary">
              Live check against <code>GET /api/v1/health/ready</code>. Secret values are never
              exposed to the browser.
            </p>
          </div>
          <button
            type="button"
            onClick={() => void loadReadiness()}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-lg border border-surface-border bg-surface-bg px-3 py-1.5 text-xs font-medium text-ink-primary hover:bg-surface-subtle disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} aria-hidden="true" />
            Refresh
          </button>
        </div>

        {loading ? (
          <LoadingSkeleton lines={2} />
        ) : error ? (
          <ErrorState
            title="Backend API unreachable"
            message={error}
            onRetry={() => void loadReadiness()}
          />
        ) : readiness ? (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <CheckCircle2
                className={`h-4 w-4 ${
                  readiness.status === "ready" ? "text-emerald-600" : "text-amber-600"
                }`}
                aria-hidden="true"
              />
              <span>
                Status: <strong>{readiness.status}</strong> (v{readiness.version},{" "}
                {readiness.environment}) · Database: <strong>{readiness.database}</strong>
              </span>
            </div>

            {readiness.missing_credentials.length > 0 && (
              <div>
                <p className="text-xs font-medium text-ink-secondary">
                  Unconfigured environment variables in <code>backend/.env</code>:
                </p>
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {readiness.missing_credentials.map((key) => (
                    <span
                      key={key}
                      className="rounded-md border border-surface-border bg-surface-bg px-2 py-0.5 font-mono text-xs text-ink-secondary"
                    >
                      {key}
                    </span>
                  ))}
                </div>
              </div>
            )}
          </div>
        ) : null}
      </section>
    </div>
  );
}
