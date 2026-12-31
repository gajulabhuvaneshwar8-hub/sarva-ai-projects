import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { AlertCircle, CheckCircle2, Loader2, Mail } from "lucide-react";
import { useAuth } from "../contexts/AuthContext";
import { useDocumentTitle } from "../hooks/useDocumentTitle";
import { SarvaLogo } from "../components/common/SarvaLogo";
import { StatusBanner } from "../components/common/StateViews";

export default function ForgotPassword() {
  useDocumentTitle("Reset Password");
  const { requestPasswordReset, isConfigured } = useAuth();
  const [email, setEmail] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [sent, setSent] = useState(false);

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    if (!email.trim()) {
      setError("Enter your account email address.");
      return;
    }

    setSubmitting(true);
    const result = await requestPasswordReset(email);
    setSubmitting(false);

    if (result.error) {
      setError(result.error);
      return;
    }
    setSent(true);
  };

  return (
    <div className="mx-auto flex min-h-[calc(100dvh-6rem)] max-w-md flex-col justify-center py-8">
      <div className="rounded-2xl border border-surface-border bg-surface-card p-6 shadow-sm sm:p-8">
        <div className="mb-6 flex flex-col items-center text-center">
          <SarvaLogo />
          <h1 className="mt-4 text-2xl font-bold tracking-tight text-ink-primary">
            Forgot password
          </h1>
          <p className="mt-1 text-sm text-ink-secondary">
            We&apos;ll send a Supabase password recovery link to your email.
          </p>
        </div>

        {!isConfigured && (
          <div className="mb-5">
            <StatusBanner
              tone="warning"
              title="Supabase Auth not configured"
              description="Configure VITE_SUPABASE_URL and VITE_SUPABASE_ANON_KEY in frontend/.env to send real password reset emails."
            />
          </div>
        )}

        {error && (
          <div
            role="alert"
            className="mb-5 flex items-start gap-2.5 rounded-xl border border-red-200 bg-red-50/70 p-3.5 text-xs text-red-800 dark:border-red-900/60 dark:bg-red-950/30 dark:text-red-200"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
            <span>{error}</span>
          </div>
        )}

        {sent ? (
          <div
            role="status"
            className="space-y-4 rounded-xl border border-emerald-200 bg-emerald-50/70 p-4 text-sm text-emerald-900 dark:border-emerald-900/60 dark:bg-emerald-950/30 dark:text-emerald-200"
          >
            <div className="flex items-start gap-2.5">
              <CheckCircle2 className="mt-0.5 h-5 w-5 shrink-0" aria-hidden="true" />
              <p className="text-xs leading-relaxed">
                If an account exists for <strong>{email}</strong>, Supabase has sent a password
                reset link.
              </p>
            </div>
            <Link to="/login" className="inline-block text-xs font-semibold text-brand-primary hover:underline">
              Back to sign in
            </Link>
          </div>
        ) : (
          <form onSubmit={handleSubmit} className="space-y-4" noValidate>
            <div>
              <label htmlFor="reset-email" className="block text-xs font-medium text-ink-secondary">
                Email address
              </label>
              <input
                id="reset-email"
                type="email"
                autoComplete="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@example.com"
                className="mt-1.5 h-10 w-full rounded-lg border border-surface-border bg-surface-bg px-3 text-sm text-ink-primary placeholder:text-ink-secondary"
              />
            </div>

            <button
              type="submit"
              disabled={submitting || !isConfigured}
              className="flex h-10 w-full items-center justify-center gap-2 rounded-xl bg-brand-primary text-sm font-semibold text-white hover:bg-brand-hover disabled:cursor-not-allowed disabled:opacity-50"
            >
              {submitting ? (
                <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
              ) : (
                <Mail className="h-4 w-4" aria-hidden="true" />
              )}
              {submitting ? "Sending…" : "Send reset link"}
            </button>
          </form>
        )}

        <p className="mt-6 text-center text-xs text-ink-secondary">
          Remembered your password?{" "}
          <Link to="/login" className="font-semibold text-brand-primary hover:underline">
            Sign in
          </Link>
        </p>
      </div>
    </div>
  );
}
