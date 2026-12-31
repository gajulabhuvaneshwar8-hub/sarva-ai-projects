import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  ArrowRightLeft,
  Check,
  CheckCircle2,
  Code2,
  Copy,
  Loader2,
  MessageSquare,
  Play,
  ShieldCheck,
  Square,
  Terminal,
  AlertTriangle,
} from "lucide-react";
import { useAuth } from "../contexts/AuthContext";
import { usePreferences } from "../contexts/PreferencesContext";
import { useDocumentTitle } from "../hooks/useDocumentTitle";
import {
  convertCodeApi,
  executeCodeApi,
  fetchCodeStatus,
  validateCodeApi,
} from "../services/api";
import type {
  CodeConvertResponse,
  CodeExecuteResponse,
  CodeStatusResponse,
  CodeValidateResponse,
} from "../types/api";
import { ModuleHeader } from "../components/common/ModuleHeader";
import { ErrorState, StatusBanner } from "../components/common/StateViews";

const LANGUAGES = ["python", "java", "c", "javascript", "sql", "html/css"];

const STATUS_BADGE: Record<string, string> = {
  completed: "bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-950/40 dark:text-emerald-300 dark:border-emerald-800",
  timeout: "bg-amber-50 text-amber-800 border-amber-200 dark:bg-amber-950/40 dark:text-amber-300 dark:border-amber-800",
  memory_limit: "bg-amber-50 text-amber-800 border-amber-200 dark:bg-amber-950/40 dark:text-amber-300 dark:border-amber-800",
  syntax_error: "bg-red-50 text-red-700 border-red-200 dark:bg-red-950/40 dark:text-red-300 dark:border-red-800",
  runtime_error: "bg-red-50 text-red-700 border-red-200 dark:bg-red-950/40 dark:text-red-300 dark:border-red-800",
};

export default function Coding() {
  useDocumentTitle("Coding Assistant");
  const navigate = useNavigate();
  const { accessToken } = useAuth();
  const { language } = usePreferences();

  const [selectedLang, setSelectedLang] = useState("python");
  const [targetLang, setTargetLang] = useState("javascript");
  const [noteLang, setNoteLang] = useState<"en" | "te">(language === "te" ? "te" : "en");
  const [code, setCode] = useState('print("Hello from SarvaAI sandbox")');
  const [status, setStatus] = useState<CodeStatusResponse | null>(null);
  const [validation, setValidation] = useState<CodeValidateResponse | null>(null);
  const [execution, setExecution] = useState<CodeExecuteResponse | null>(null);
  const [conversion, setConversion] = useState<CodeConvertResponse | null>(null);
  const [validating, setValidating] = useState(false);
  const [running, setRunning] = useState(false);
  const [converting, setConverting] = useState(false);
  const [copiedConverted, setCopiedConverted] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    fetchCodeStatus()
      .then(setStatus)
      .catch(() => setStatus(null));
  }, []);

  const isExecutable = status?.supported_languages.includes(selectedLang) ?? selectedLang === "python";
  const sandboxReady = Boolean(status?.configured && isExecutable);

  const handleValidate = async () => {
    if (!accessToken || !code.trim()) return;
    setValidating(true);
    setError(null);
    setValidation(null);
    try {
      const res = await validateCodeApi(accessToken, { language: selectedLang, code });
      setValidation(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Syntax validation request failed.");
    } finally {
      setValidating(false);
    }
  };

  const handleRun = async () => {
    if (!accessToken || !code.trim() || !sandboxReady) return;
    setRunning(true);
    setError(null);
    setExecution(null);
    const controller = new AbortController();
    abortRef.current = controller;
    try {
      const res = await executeCodeApi(
        accessToken,
        { language: selectedLang, code },
        controller.signal
      );
      setExecution(res);
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        setError("Execution request cancelled.");
      } else {
        setError(err instanceof Error ? err.message : "Sandbox execution request failed.");
      }
    } finally {
      abortRef.current = null;
      setRunning(false);
    }
  };

  const handleStop = () => {
    abortRef.current?.abort();
  };

  const handleExplainInChat = () => {
    if (!code.trim()) return;
    const prompt = `Explain and review this ${selectedLang} code:\n\`\`\`${selectedLang}\n${code}\n\`\`\``;
    navigate("/chat", { state: { initialPrompt: prompt } });
  };

  const handleConvert = async () => {
    if (!accessToken || !code.trim() || selectedLang === targetLang) return;
    setConverting(true);
    setError(null);
    setConversion(null);
    try {
      const res = await convertCodeApi(accessToken, {
        source_language: selectedLang,
        target_language: targetLang,
        code,
        language_preference: noteLang,
      });
      setConversion(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Code conversion request failed.");
    } finally {
      setConverting(false);
    }
  };

  const handleCopyConverted = () => {
    if (!conversion || !navigator.clipboard) return;
    void navigator.clipboard.writeText(conversion.converted_code);
    setCopiedConverted(true);
    window.setTimeout(() => setCopiedConverted(false), 1800);
  };

  const handleUseInEditor = () => {
    if (!conversion) return;
    const nextSource = conversion.target_language;
    const fallbackTarget = LANGUAGES.find((l) => l !== nextSource) ?? "python";
    setCode(conversion.converted_code);
    setSelectedLang(nextSource);
    if (targetLang === nextSource) {
      setTargetLang(fallbackTarget);
    }
    setValidation(null);
    setExecution(null);
  };

  const sameLanguage = selectedLang === targetLang;

  return (
    <div className="space-y-6 pb-8">
      <ModuleHeader
        icon={Code2}
        title="Coding Assistant"
        teluguTitle="కోడింగ్ సహాయకుడు"
        badge={status?.configured ? "Sandbox Connected" : "Sandbox Offline"}
        subtitle="Validate syntax, explain code in Chat, or run Python safely inside an isolated container sandbox."
      />

      {status && !status.configured && (
        <StatusBanner
          tone="warning"
          title="Isolated sandbox service unavailable"
          description={
            status.missing_env_vars.length > 0
              ? `Configure ${status.missing_env_vars.join(", ")} in backend/.env and start docker-compose.sandbox.yml to enable code execution. SarvaAI never executes user code inside the FastAPI server or on the host.`
              : "Isolated code execution is not currently configured on the server. SarvaAI never executes user code inside the FastAPI server or on the host."
          }
        />
      )}

      <section className="space-y-4 rounded-2xl border border-surface-border bg-surface-card p-6 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap gap-1.5" role="group" aria-label="Programming language">
            {LANGUAGES.map((lang) => (
              <button
                key={lang}
                type="button"
                aria-pressed={selectedLang === lang}
                onClick={() => {
                  setSelectedLang(lang);
                  setValidation(null);
                }}
                className={`rounded-lg border px-3 py-1.5 text-xs font-medium capitalize transition-colors ${
                  selectedLang === lang
                    ? "border-brand-primary bg-brand-soft text-brand-primary"
                    : "border-surface-border bg-surface-bg text-ink-secondary hover:text-ink-primary"
                }`}
              >
                {lang}
              </button>
            ))}
          </div>

          <span className="inline-flex items-center gap-1.5 text-xs font-medium text-emerald-700 dark:text-emerald-400">
            <ShieldCheck className="h-4 w-4" aria-hidden="true" />
            {status
              ? `Limits: ${status.limits.timeout_seconds}s · ${status.limits.max_memory_mb}MB · No network`
              : "Isolated execution policy"}
          </span>
        </div>

        <div>
          <label htmlFor="code-editor" className="visually-hidden">
            Code editor
          </label>
          <textarea
            id="code-editor"
            rows={10}
            spellCheck={false}
            value={code}
            onChange={(e) => setCode(e.target.value)}
            placeholder={`Write or paste ${selectedLang} code here…`}
            className="w-full rounded-xl border border-surface-border bg-slate-950 p-4 font-mono text-xs leading-relaxed text-slate-100 placeholder:text-slate-500"
          />
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {running ? (
            <button
              type="button"
              onClick={handleStop}
              className="inline-flex h-9 items-center gap-1.5 rounded-lg bg-red-600 px-4 text-xs font-semibold text-white hover:bg-red-700"
            >
              <Square className="h-3.5 w-3.5 fill-current" aria-hidden="true" />
              Stop
            </button>
          ) : (
            <button
              type="button"
              onClick={() => void handleRun()}
              disabled={!sandboxReady || !code.trim()}
              className="inline-flex h-9 items-center gap-1.5 rounded-lg bg-brand-primary px-4 text-xs font-semibold text-white hover:bg-brand-hover disabled:opacity-50 disabled:cursor-not-allowed"
            >
              <Play className="h-3.5 w-3.5" aria-hidden="true" />
              Run in Sandbox
            </button>
          )}

          <button
            type="button"
            onClick={() => void handleValidate()}
            disabled={validating || !isExecutable || !code.trim()}
            className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-surface-border bg-surface-bg px-4 text-xs font-semibold text-ink-primary hover:bg-surface-subtle disabled:opacity-50 disabled:cursor-not-allowed"
          >
            {validating && <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />}
            Check Syntax
          </button>

          <button
            type="button"
            onClick={handleExplainInChat}
            disabled={!code.trim()}
            className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-surface-border bg-surface-bg px-4 text-xs font-semibold text-ink-primary hover:bg-surface-subtle disabled:opacity-50"
          >
            <MessageSquare className="h-3.5 w-3.5" aria-hidden="true" />
            Explain / Debug in Chat
          </button>

          <div className="flex flex-wrap items-center gap-2 border-l border-surface-border pl-2">
            <label htmlFor="target-lang-select" className="text-xs font-medium text-ink-secondary">
              To:
            </label>
            <select
              id="target-lang-select"
              value={targetLang}
              onChange={(e) => setTargetLang(e.target.value)}
              className="h-9 rounded-lg border border-surface-border bg-surface-bg px-2.5 text-xs font-medium capitalize text-ink-primary"
            >
              {LANGUAGES.map((lang) => (
                <option key={lang} value={lang}>
                  {lang}
                </option>
              ))}
            </select>

            <div className="inline-flex overflow-hidden rounded-lg border border-surface-border bg-surface-bg text-[11px] font-semibold" role="group" aria-label="Conversion notes language">
              <button
                type="button"
                aria-pressed={noteLang === "en"}
                onClick={() => setNoteLang("en")}
                className={`px-2 py-1.5 transition-colors ${
                  noteLang === "en"
                    ? "bg-brand-soft text-brand-primary"
                    : "text-ink-secondary hover:text-ink-primary"
                }`}
              >
                EN
              </button>
              <button
                type="button"
                aria-pressed={noteLang === "te"}
                onClick={() => setNoteLang("te")}
                className={`px-2 py-1.5 transition-colors ${
                  noteLang === "te"
                    ? "bg-brand-soft text-brand-primary"
                    : "text-ink-secondary hover:text-ink-primary"
                }`}
              >
                TE
              </button>
            </div>

            <button
              type="button"
              onClick={() => void handleConvert()}
              disabled={converting || !code.trim() || sameLanguage}
              className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-brand-primary bg-brand-soft px-4 text-xs font-semibold text-brand-primary hover:bg-brand-primary hover:text-white disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
            >
              {converting ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
              ) : (
                <ArrowRightLeft className="h-3.5 w-3.5" aria-hidden="true" />
              )}
              {converting ? "Converting…" : "Convert Code"}
            </button>
          </div>

          {sameLanguage && (
            <span className="text-xs text-amber-700 dark:text-amber-400">
              Choose a different target language to convert.
            </span>
          )}

          {!isExecutable && (
            <span className="text-xs text-ink-secondary">
              Sandbox execution currently supports Python only.
            </span>
          )}
        </div>
      </section>

      {error && <ErrorState title="Code operation failed" message={error} />}

      {validation && (
        <div
          role={validation.valid ? "status" : "alert"}
          className={`flex items-start gap-2.5 rounded-xl border p-4 text-xs ${
            validation.valid
              ? "border-emerald-200 bg-emerald-50/70 text-emerald-900 dark:border-emerald-900/60 dark:bg-emerald-950/30 dark:text-emerald-200"
              : "border-red-200 bg-red-50/70 text-red-900 dark:border-red-900/60 dark:bg-red-950/30 dark:text-red-200"
          }`}
        >
          {validation.valid ? (
            <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          ) : (
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          )}
          <div>
            {validation.valid ? (
              <p className="font-semibold">Python syntax is valid (static AST check only).</p>
            ) : (
              <p className="font-semibold">
                {validation.error_message}
                {validation.error_line !== null && ` (line ${validation.error_line})`}
              </p>
            )}
          </div>
        </div>
      )}

      {running && (
        <div
          role="status"
          className="flex items-center gap-2 rounded-xl border border-surface-border bg-surface-card p-4 text-sm text-ink-secondary"
        >
          <Loader2 className="h-4 w-4 animate-spin text-brand-primary" aria-hidden="true" />
          Executing inside isolated sandbox container…
        </div>
      )}

      {execution && (
        <section className="space-y-4 rounded-2xl border border-surface-border bg-surface-card p-5 shadow-sm">
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
            <div className="flex items-center gap-2">
              <Terminal className="h-4 w-4 text-brand-primary" aria-hidden="true" />
              <span
                className={`inline-flex items-center rounded-full border px-2.5 py-0.5 font-semibold capitalize ${
                  STATUS_BADGE[execution.status] ?? "bg-surface-subtle text-ink-secondary border-surface-border"
                }`}
              >
                {execution.status.replace("_", " ")}
              </span>
              {execution.truncated && (
                <span className="rounded-full bg-amber-100 px-2 py-0.5 font-medium text-amber-800 dark:bg-amber-950 dark:text-amber-300">
                  Output truncated
                </span>
              )}
            </div>
            <span className="font-mono text-ink-secondary">
              exit={execution.exit_code ?? "N/A"} · {execution.execution_time_ms}ms · id=
              {execution.execution_id.slice(0, 8)}
            </span>
          </div>

          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <div>
              <h2 className="mb-1.5 text-xs font-semibold uppercase tracking-wider text-ink-secondary">
                Output (stdout)
              </h2>
              <pre className="min-h-[100px] max-h-80 overflow-auto rounded-xl bg-slate-950 p-3.5 font-mono text-xs text-slate-100">
                {execution.stdout || "(no stdout output)"}
              </pre>
            </div>
            <div>
              <h2 className="mb-1.5 text-xs font-semibold uppercase tracking-wider text-ink-secondary">
                Errors (stderr)
              </h2>
              <pre className="min-h-[100px] max-h-80 overflow-auto rounded-xl bg-slate-950 p-3.5 font-mono text-xs text-red-300">
                {execution.stderr || "(no stderr output)"}
              </pre>
            </div>
          </div>
        </section>
      )}

      {converting && (
        <div
          role="status"
          className="flex items-center gap-2 rounded-xl border border-surface-border bg-surface-card p-4 text-sm text-ink-secondary"
        >
          <Loader2 className="h-4 w-4 animate-spin text-brand-primary" aria-hidden="true" />
          Converting {selectedLang} to {targetLang}…
        </div>
      )}

      {conversion && !converting && (
        <section className="space-y-4 rounded-2xl border border-surface-border bg-surface-card p-5 shadow-sm">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-xs">
              <ArrowRightLeft className="h-4 w-4 text-brand-primary" aria-hidden="true" />
              <h2 className="font-semibold text-ink-primary capitalize">
                {conversion.source_language} → {conversion.target_language}
              </h2>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={handleUseInEditor}
                className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-brand-primary px-3 text-xs font-semibold text-white hover:bg-brand-hover transition-colors"
              >
                <Code2 className="h-3.5 w-3.5" aria-hidden="true" />
                Use in Editor
              </button>
              <button
                type="button"
                onClick={handleCopyConverted}
                className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-surface-border bg-surface-bg px-3 text-xs font-medium text-ink-secondary hover:text-ink-primary transition-colors"
              >
                {copiedConverted ? (
                  <>
                    <Check className="h-3.5 w-3.5 text-emerald-600" aria-hidden="true" />
                    Copied
                  </>
                ) : (
                  <>
                    <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                    Copy
                  </>
                )}
              </button>
            </div>
          </div>

          <pre className="min-h-[100px] max-h-96 overflow-auto rounded-xl bg-slate-950 p-4 font-mono text-xs leading-relaxed text-slate-100">
            {conversion.converted_code}
          </pre>

          {conversion.warnings.length > 0 && (
            <div
              role="alert"
              className="flex items-start gap-2.5 rounded-xl border border-amber-200 bg-amber-50/70 p-3.5 text-xs text-amber-900 dark:border-amber-900/60 dark:bg-amber-950/30 dark:text-amber-200"
            >
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
              <ul className="list-disc space-y-1 pl-4">
                {conversion.warnings.map((w, idx) => (
                  <li key={idx}>{w}</li>
                ))}
              </ul>
            </div>
          )}

          {conversion.notes.length > 0 && (
            <div
              lang={noteLang === "te" ? "te" : "en"}
              className="rounded-xl border border-surface-border bg-surface-bg p-4 text-xs text-ink-secondary"
            >
              <h3
                lang="en"
                className="mb-1.5 text-xs font-semibold uppercase tracking-wider text-ink-secondary"
              >
                Key Differences &amp; Notes
              </h3>
              <ul className="list-disc space-y-1 pl-4 text-ink-primary">
                {conversion.notes.map((n, idx) => (
                  <li key={idx}>{n}</li>
                ))}
              </ul>
            </div>
          )}
        </section>
      )}
    </div>
  );
}
