import { useCallback, useEffect, useRef, useState, type DragEvent, type FormEvent } from "react";
import {
  AlertTriangle,
  BookOpen,
  CheckCircle2,
  Eye,
  FileText,
  Loader2,
  MessageSquareText,
  RefreshCw,
  Search,
  Send,
  ShieldAlert,
  Trash2,
  UploadCloud,
  X,
} from "lucide-react";
import { useAuth } from "../contexts/AuthContext";
import { usePreferences } from "../contexts/PreferencesContext";
import { useToast } from "../contexts/ToastContext";
import { useDocumentTitle } from "../hooks/useDocumentTitle";
import {
  askDocumentsApi,
  deleteDocumentApi,
  fetchDocumentDetailApi,
  fetchDocumentsApi,
  fetchDocumentsStatus,
  reprocessDocumentApi,
  uploadDocumentApi,
} from "../services/api";
import type {
  DocumentChatResponse,
  DocumentDetailResponse,
  DocumentItemResponse,
  DocumentStatusConfigResponse,
} from "../types/api";
import { formatFileSize } from "../utils/files";
import { ModuleHeader } from "../components/common/ModuleHeader";
import { LanguageSelector } from "../components/common/LanguageSelector";
import { StructuredMarkdown } from "../components/common/StructuredMarkdown";
import {
  EmptyState,
  ErrorState,
  LoadingSkeleton,
  StatusBanner,
} from "../components/common/StateViews";

const DOC_EXTENSIONS = [".pdf", ".docx", ".txt", ".pptx", ".csv", ".xlsx"];

function statusBadgeClass(status: DocumentItemResponse["status"]): string {
  switch (status) {
    case "ready":
      return "bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-950/40 dark:text-emerald-300 dark:border-emerald-900/60";
    case "processing":
      return "bg-blue-50 text-brand-primary border-blue-200 dark:bg-blue-950/40 dark:text-blue-300 dark:border-blue-900/60";
    case "failed":
      return "bg-red-50 text-red-700 border-red-200 dark:bg-red-950/40 dark:text-red-300 dark:border-red-900/60";
    default:
      return "bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-950/40 dark:text-amber-300 dark:border-amber-900/60";
  }
}

export default function Documents() {
  useDocumentTitle("Documents");
  const fileInputRef = useRef<HTMLInputElement>(null);
  const { accessToken } = useAuth();
  const { language, setLanguage } = usePreferences();
  const { pushToast } = useToast();

  const [config, setConfig] = useState<DocumentStatusConfigResponse | null>(null);
  const [documents, setDocuments] = useState<DocumentItemResponse[]>([]);
  const [loadingDocs, setLoadingDocs] = useState(false);
  const [docsError, setDocsError] = useState<string | null>(null);
  const [search, setSearch] = useState("");

  // Upload state
  const [isDragging, setIsDragging] = useState(false);
  const [uploadingName, setUploadingName] = useState<string | null>(null);
  const [uploadProgress, setUploadProgress] = useState<number>(0);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [reprocessingId, setReprocessingId] = useState<string | null>(null);

  // Delete confirmation
  const [confirmDeleteDoc, setConfirmDeleteDoc] = useState<DocumentItemResponse | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  // Selection & Preview
  const [selectedDocId, setSelectedDocId] = useState<string>("all");
  const [previewDoc, setPreviewDoc] = useState<DocumentDetailResponse | null>(null);
  const [loadingPreview, setLoadingPreview] = useState(false);

  // RAG Q&A
  const [question, setQuestion] = useState("");
  const [asking, setAsking] = useState(false);
  const [chatError, setChatError] = useState<string | null>(null);
  const [chatHistory, setChatHistory] = useState<DocumentChatResponse[]>([]);

  const loadDocuments = useCallback(async () => {
    if (!accessToken) return;
    setLoadingDocs(true);
    setDocsError(null);
    try {
      const list = await fetchDocumentsApi(accessToken);
      setDocuments(list);
    } catch (err) {
      setDocsError(err instanceof Error ? err.message : "Could not load your documents.");
    } finally {
      setLoadingDocs(false);
    }
  }, [accessToken]);

  useEffect(() => {
    fetchDocumentsStatus()
      .then(setConfig)
      .catch(() => setConfig(null));
  }, []);

  useEffect(() => {
    void loadDocuments();
  }, [loadDocuments]);

  const supportedExts = config?.supported_extensions?.length
    ? config.supported_extensions
    : DOC_EXTENSIONS;
  const maxMb = config?.max_upload_size_mb ?? 20;

  const handleUploadFiles = async (fileList: FileList | null) => {
    if (!fileList || fileList.length === 0) return;
    if (!accessToken) {
      setUploadError("Please sign in to upload documents.");
      return;
    }

    setUploadError(null);
    const files = Array.from(fileList);

    for (const file of files) {
      const ext = file.name.includes(".")
        ? `.${file.name.split(".").pop()!.toLowerCase()}`
        : "";
      if (!supportedExts.includes(ext)) {
        const msg = `Unsupported format "${ext || "unknown"}" for ${file.name}. Allowed: ${supportedExts.join(", ")}.`;
        setUploadError(msg);
        pushToast({ title: "Unsupported file", description: msg, variant: "error" });
        continue;
      }
      if (file.size > maxMb * 1024 * 1024) {
        const msg = `${file.name} exceeds the ${maxMb} MB upload limit.`;
        setUploadError(msg);
        pushToast({ title: "File too large", description: msg, variant: "error" });
        continue;
      }

      setUploadingName(file.name);
      setUploadProgress(0);
      try {
        const created = await uploadDocumentApi(accessToken, file, (pct) => {
          setUploadProgress(pct);
        });
        setDocuments((prev) => [created, ...prev.filter((d) => d.id !== created.id)]);
        if (created.status === "ready") {
          pushToast({
            title: "Document indexed",
            description: `${created.filename} (${created.chunk_count} chunks ready).`,
            variant: "success",
          });
        } else {
          pushToast({
            title: `Upload saved · ${created.status_label}`,
            description: created.error_message || "Document could not be indexed yet.",
            variant: "info",
          });
        }
      } catch (err) {
        const msg = err instanceof Error ? err.message : `Failed to upload ${file.name}.`;
        setUploadError(msg);
        pushToast({ title: "Upload failed", description: msg, variant: "error" });
      } finally {
        setUploadingName(null);
        setUploadProgress(0);
      }
    }
  };

  const handleDrop = (event: DragEvent<HTMLElement>) => {
    event.preventDefault();
    setIsDragging(false);
    void handleUploadFiles(event.dataTransfer.files);
  };

  const handleOpenPreview = async (docId: string) => {
    if (!accessToken) return;
    setLoadingPreview(true);
    try {
      const detail = await fetchDocumentDetailApi(accessToken, docId);
      setPreviewDoc(detail);
    } catch (err) {
      pushToast({
        title: "Preview unavailable",
        description: err instanceof Error ? err.message : "Could not load document preview.",
        variant: "error",
      });
    } finally {
      setLoadingPreview(false);
    }
  };

  const handleReprocess = async (doc: DocumentItemResponse) => {
    if (!accessToken) return;
    setReprocessingId(doc.id);
    try {
      const updated = await reprocessDocumentApi(accessToken, doc.id);
      setDocuments((prev) => prev.map((d) => (d.id === updated.id ? updated : d)));
      if (updated.status === "ready") {
        pushToast({
          title: "Document ready",
          description: `${updated.filename} re-indexed (${updated.chunk_count} chunks).`,
          variant: "success",
        });
      } else {
        pushToast({
          title: "Reprocessing failed",
          description: updated.error_message || "Check document format and backend configuration.",
          variant: "error",
        });
      }
    } catch (err) {
      pushToast({
        title: "Retry failed",
        description: err instanceof Error ? err.message : "Could not reprocess document.",
        variant: "error",
      });
    } finally {
      setReprocessingId(null);
    }
  };

  const handleConfirmDelete = async () => {
    if (!accessToken || !confirmDeleteDoc) return;
    const target = confirmDeleteDoc;
    setDeletingId(target.id);
    try {
      await deleteDocumentApi(accessToken, target.id);
      setDocuments((prev) => prev.filter((d) => d.id !== target.id));
      if (selectedDocId === target.id) setSelectedDocId("all");
      if (previewDoc?.id === target.id) setPreviewDoc(null);
      setConfirmDeleteDoc(null);
      pushToast({
        title: "Document deleted",
        description: `${target.filename} and its vector chunks were removed.`,
        variant: "success",
      });
    } catch (err) {
      pushToast({
        title: "Delete failed",
        description: err instanceof Error ? err.message : "Could not delete document.",
        variant: "error",
      });
    } finally {
      setDeletingId(null);
    }
  };

  const handleAsk = async (event: FormEvent) => {
    event.preventDefault();
    const trimmed = question.trim();
    if (trimmed.length < 2) {
      setChatError("Please enter a question about your documents.");
      return;
    }
    if (!accessToken) {
      setChatError("Please sign in to ask questions about your documents.");
      return;
    }

    setChatError(null);
    setAsking(true);
    try {
      const response = await askDocumentsApi(accessToken, {
        question: trimmed,
        document_ids: selectedDocId === "all" ? null : [selectedDocId],
        language_preference: language,
      });
      setChatHistory((prev) => [response, ...prev]);
      setQuestion("");
    } catch (err) {
      setChatError(err instanceof Error ? err.message : "Document Q&A request failed.");
    } finally {
      setAsking(false);
    }
  };

  const readyDocs = documents.filter((d) => d.status === "ready" && d.chunk_count > 0);
  const filteredDocs = documents.filter((d) =>
    d.filename.toLowerCase().includes(search.trim().toLowerCase())
  );
  const ragConfigured = Boolean(config?.ai_configured && config?.embeddings_configured);
  const shortId = (id: string) => id.slice(0, 6);

  return (
    <div className="space-y-6 pb-10">
      <ModuleHeader
        icon={FileText}
        title="Document Intelligence & RAG"
        teluguTitle="పత్రాల విశ్లేషణ & RAG"
        badge={ragConfigured ? `Live · ${config?.embedding_model}` : "Setup required"}
        subtitle="Upload PDF, DOCX, TXT, PPTX, CSV, or XLSX files and ask grounded English, Telugu, or bilingual questions with page citations."
      />

      {config && !ragConfigured && (
        <StatusBanner
          tone="warning"
          title="AI / Embedding API key not configured"
          description={
            config.missing_env_vars.length > 0
              ? `Set ${config.missing_env_vars.join(", ")} in backend/.env to generate ${config.embedding_dimensions}-dimension embeddings (${config.embedding_model}) and answer questions. SarvaAI never fabricates extracted text, vectors, or citations.`
              : "Document embedding or AI answer generation is not currently configured on the server. SarvaAI never fabricates extracted text, vectors, or citations."
          }
        />
      )}

      {/* Drag-and-Drop Upload Zone */}
      <section
        onDragOver={(e) => {
          e.preventDefault();
          setIsDragging(true);
        }}
        onDragLeave={() => setIsDragging(false)}
        onDrop={handleDrop}
        className={`rounded-2xl border-2 border-dashed p-7 text-center transition-colors ${
          isDragging
            ? "border-brand-primary bg-brand-soft/60"
            : "border-surface-border bg-surface-card"
        }`}
      >
        <input
          ref={fileInputRef}
          type="file"
          multiple
          accept={supportedExts.join(",")}
          className="sr-only"
          onChange={(e) => {
            void handleUploadFiles(e.target.files);
            e.target.value = "";
          }}
        />
        <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-xl bg-brand-soft text-brand-primary">
          {uploadingName ? (
            <Loader2 className="h-6 w-6 animate-spin" aria-hidden="true" />
          ) : (
            <UploadCloud className="h-6 w-6" aria-hidden="true" />
          )}
        </div>
        <h2 className="mt-3 text-sm font-semibold text-ink-primary">
          {uploadingName
            ? `Uploading & indexing ${uploadingName}…`
            : "Drag and drop documents here, or browse"}
        </h2>
        <p className="mt-1 text-xs text-ink-secondary">
          Supported: {supportedExts.map((e) => e.replace(".", "").toUpperCase()).join(", ")} · Max{" "}
          {maxMb} MB per file · Stored privately per user
        </p>

        {uploadingName && (
          <div className="mx-auto mt-4 max-w-sm space-y-1.5">
            <div className="h-2 w-full overflow-hidden rounded-full bg-surface-subtle">
              <div
                className="h-full rounded-full bg-brand-primary transition-all duration-150"
                style={{ width: `${uploadProgress}%` }}
              />
            </div>
            <p className="text-[11px] text-ink-secondary">
              {uploadProgress < 100
                ? `Uploading (${uploadProgress}%)`
                : "Extracting text, chunking & generating embeddings…"}
            </p>
          </div>
        )}

        <button
          type="button"
          disabled={Boolean(uploadingName)}
          onClick={() => fileInputRef.current?.click()}
          className="mt-4 inline-flex items-center gap-2 rounded-xl bg-brand-primary px-4 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-brand-hover disabled:opacity-50"
        >
          <UploadCloud className="h-4 w-4" aria-hidden="true" />
          Choose files
        </button>

        {uploadError && (
          <p role="alert" className="mt-3 text-xs font-medium text-red-600 dark:text-red-400">
            {uploadError}
          </p>
        )}
      </section>

      {/* Main Two-Column Workspace */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Left: Uploaded Documents List */}
        <section className="space-y-4 lg:col-span-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-base font-semibold text-ink-primary">
              Your Documents ({documents.length})
            </h2>
            <button
              type="button"
              onClick={() => void loadDocuments()}
              disabled={loadingDocs}
              aria-label="Refresh document list"
              className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-surface-border bg-surface-card px-2.5 text-xs font-medium text-ink-secondary hover:text-ink-primary"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${loadingDocs ? "animate-spin" : ""}`}
                aria-hidden="true"
              />
              Refresh
            </button>
          </div>

          {documents.length > 0 && (
            <div className="relative">
              <label htmlFor="doc-search" className="visually-hidden">
                Search documents
              </label>
              <Search
                className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-secondary"
                aria-hidden="true"
              />
              <input
                id="doc-search"
                type="search"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Filter by filename…"
                className="h-9 w-full rounded-lg border border-surface-border bg-surface-card pl-9 pr-3 text-sm text-ink-primary placeholder:text-ink-secondary"
              />
            </div>
          )}

          {docsError && <ErrorState title="Failed to load documents" message={docsError} />}

          {loadingDocs && documents.length === 0 ? (
            <LoadingSkeleton lines={4} />
          ) : filteredDocs.length === 0 ? (
            <EmptyState
              icon={FileText}
              title={documents.length === 0 ? "No documents uploaded yet" : "No matching documents"}
              description={
                documents.length === 0
                  ? "Upload a PDF, DOCX, TXT, PPTX, CSV, or XLSX above to build your private searchable knowledge base."
                  : "Try a different search keyword."
              }
            />
          ) : (
            <ul className="space-y-2.5">
              {filteredDocs.map((doc) => {
                const isSelected = selectedDocId === doc.id;
                return (
                  <li
                    key={doc.id}
                    className={`rounded-2xl border bg-surface-card p-4 shadow-sm transition-colors ${
                      isSelected ? "border-brand-primary ring-1 ring-brand-primary/20" : "border-surface-border"
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <button
                        type="button"
                        onClick={() => {
                          if (doc.status === "ready") {
                            setSelectedDocId(isSelected ? "all" : doc.id);
                          } else {
                            void handleOpenPreview(doc.id);
                          }
                        }}
                        className="min-w-0 flex-1 text-left"
                      >
                        <div className="flex items-center gap-2">
                          <FileText
                            className="h-4 w-4 shrink-0 text-brand-primary"
                            aria-hidden="true"
                          />
                          <span className="truncate text-sm font-semibold text-ink-primary">
                            {doc.filename}
                          </span>
                        </div>
                        <p className="mt-1 text-xs text-ink-secondary">
                          {doc.extension.replace(".", "").toUpperCase()} ·{" "}
                          {formatFileSize(doc.size_bytes)}
                          {doc.page_count !== null ? ` · ${doc.page_count} pg` : ""}
                          {` · ${doc.chunk_count} chunk${doc.chunk_count === 1 ? "" : "s"}`}
                          {` · #${shortId(doc.id)}`}
                        </p>
                      </button>

                      <span
                        className={`shrink-0 rounded-full border px-2 py-0.5 text-[11px] font-semibold ${statusBadgeClass(
                          doc.status
                        )}`}
                      >
                        {doc.status_label}
                      </span>
                    </div>

                    {doc.error_message && (
                      <p className="mt-2 rounded-lg border border-red-200 bg-red-50/70 px-2.5 py-1.5 text-[11px] leading-relaxed text-red-700 dark:border-red-900/50 dark:bg-red-950/30 dark:text-red-300">
                        {doc.error_message}
                      </p>
                    )}

                    <div className="mt-3 flex flex-wrap items-center gap-1.5 border-t border-surface-border pt-2.5">
                      {doc.status === "ready" && doc.chunk_count > 0 && (
                        <button
                          type="button"
                          onClick={() => setSelectedDocId(doc.id)}
                          className={`inline-flex h-7 items-center gap-1 rounded-lg px-2.5 text-[11px] font-medium ${
                            isSelected
                              ? "bg-brand-primary text-white"
                              : "bg-brand-soft text-brand-primary hover:bg-blue-100 dark:hover:bg-blue-950/60"
                          }`}
                        >
                          <MessageSquareText className="h-3 w-3" aria-hidden="true" />
                          {isSelected ? "Selected" : "Ask"}
                        </button>
                      )}

                      <button
                        type="button"
                        onClick={() => void handleOpenPreview(doc.id)}
                        className="inline-flex h-7 items-center gap-1 rounded-lg border border-surface-border bg-surface-bg px-2.5 text-[11px] font-medium text-ink-secondary hover:text-ink-primary"
                      >
                        <Eye className="h-3 w-3" aria-hidden="true" />
                        Details
                      </button>

                      {(doc.status === "failed" ||
                        doc.status === "pending" ||
                        doc.chunk_count === 0) && (
                        <button
                          type="button"
                          disabled={reprocessingId === doc.id}
                          onClick={() => void handleReprocess(doc)}
                          className="inline-flex h-7 items-center gap-1 rounded-lg border border-surface-border bg-surface-bg px-2.5 text-[11px] font-medium text-ink-secondary hover:text-ink-primary disabled:opacity-50"
                        >
                          {reprocessingId === doc.id ? (
                            <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />
                          ) : (
                            <RefreshCw className="h-3 w-3" aria-hidden="true" />
                          )}
                          {doc.chunk_count === 0 && doc.status !== "failed" ? "Index" : "Retry"}
                        </button>
                      )}

                      <button
                        type="button"
                        onClick={() => setConfirmDeleteDoc(doc)}
                        aria-label={`Delete ${doc.filename}`}
                        className="ml-auto inline-flex h-7 items-center gap-1 rounded-lg px-2 text-[11px] font-medium text-ink-secondary hover:bg-red-50 hover:text-red-600 dark:hover:bg-red-950/40"
                      >
                        <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                        Delete
                      </button>
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
        </section>

        {/* Right: RAG Question & Answer Panel */}
        <section className="space-y-5 lg:col-span-7">
          <form
            onSubmit={handleAsk}
            className="rounded-2xl border border-surface-border bg-surface-card p-5 shadow-sm space-y-4"
          >
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-base font-semibold text-ink-primary">
                  Ask Your Documents
                </h2>
                <p className="text-xs text-ink-secondary">
                  Answers strictly cite matching chunks with document name and page number.
                </p>
              </div>
              <LanguageSelector value={language} onChange={setLanguage} size="sm" />
            </div>

            <div>
              <label htmlFor="rag-scope" className="block text-xs font-medium text-ink-secondary">
                Search Scope
              </label>
              <select
                id="rag-scope"
                value={selectedDocId}
                onChange={(e) => setSelectedDocId(e.target.value)}
                className="mt-1.5 h-10 w-full rounded-xl border border-surface-border bg-surface-bg px-3 text-sm text-ink-primary"
              >
                <option value="all">
                  All ready documents ({readyDocs.length})
                </option>
                {readyDocs.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.filename} ({d.chunk_count} chunk{d.chunk_count === 1 ? "" : "s"} · #{shortId(d.id)})
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label htmlFor="rag-question" className="block text-xs font-medium text-ink-secondary">
                Your Question
              </label>
              <textarea
                id="rag-question"
                rows={3}
                value={question}
                onChange={(e) => {
                  setQuestion(e.target.value);
                  if (chatError) setChatError(null);
                }}
                placeholder="Example: What are the key eligibility requirements listed in page 2?"
                className="mt-1.5 w-full resize-y rounded-xl border border-surface-border bg-surface-bg p-3 text-sm text-ink-primary placeholder:text-ink-secondary focus:border-brand-primary focus:outline-none focus:ring-2 focus:ring-brand-primary/20"
              />
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2">
              <button
                type="submit"
                disabled={asking || readyDocs.length === 0 || (config !== null && !ragConfigured)}
                className="inline-flex h-10 items-center gap-2 rounded-xl bg-brand-primary px-5 text-sm font-semibold text-white shadow-sm hover:bg-brand-hover disabled:cursor-not-allowed disabled:opacity-50"
              >
                {asking ? (
                  <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                ) : (
                  <Send className="h-4 w-4" aria-hidden="true" />
                )}
                {asking ? "Searching & Answering…" : "Ask Documents"}
              </button>

              {readyDocs.length === 0 && (
                <span className="text-xs text-ink-secondary">
                  Upload and index at least one document to ask questions.
                </span>
              )}
            </div>
          </form>

          {chatError && <ErrorState title="Document query failed" message={chatError} />}

          {asking && <LoadingSkeleton lines={5} />}

          {chatHistory.length === 0 && !asking ? (
            <EmptyState
              icon={BookOpen}
              title="Ready to search your knowledge base"
              description="Select one document or search across all ready documents. Answers include clickable citations referencing the exact document and page/slide number."
            />
          ) : (
            <div className="space-y-4">
              {chatHistory.map((item, idx) => {
                const showEn = Boolean(item.sections.english) && (language === "both" || language === "en" || !item.sections.telugu);
                const showTe = Boolean(item.sections.telugu) && (language === "both" || language === "te" || !item.sections.english);
                return (
                  <article
                    key={`${idx}-${item.question.slice(0, 12)}`}
                    className="rounded-2xl border border-surface-border bg-surface-card p-5 shadow-sm space-y-4"
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2 border-b border-surface-border pb-3">
                      <p className="text-sm font-semibold text-ink-primary">{item.question}</p>
                      <span
                        className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-medium ${
                          item.found_in_documents
                            ? "border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900/60 dark:bg-emerald-950/40 dark:text-emerald-300"
                            : "border-amber-200 bg-amber-50 text-amber-700 dark:border-amber-900/60 dark:bg-amber-950/40 dark:text-amber-300"
                        }`}
                      >
                        {item.found_in_documents ? (
                          <>
                            <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                            Grounded ({item.citations.length} source{item.citations.length === 1 ? "" : "s"})
                          </>
                        ) : (
                          <>
                            <AlertTriangle className="h-3 w-3" aria-hidden="true" />
                            Not found in documents
                          </>
                        )}
                      </span>
                    </div>

                    {item.prompt_injection_flagged && (
                      <div
                        role="alert"
                        className="flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50/70 p-3 text-xs text-amber-900 dark:border-amber-900/60 dark:bg-amber-950/30 dark:text-amber-200"
                      >
                        <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                        <span>
                          A retrieved excerpt contained instruction-like text. It was isolated as untrusted data and ignored for safety.
                        </span>
                      </div>
                    )}

                    {item.statistical_error && (
                      <div
                        role="alert"
                        className="flex items-start gap-2 rounded-xl border border-red-200 bg-red-50/70 p-3 text-xs text-red-900 dark:border-red-900/60 dark:bg-red-950/30 dark:text-red-200"
                      >
                        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                        <span>{item.statistical_error}</span>
                      </div>
                    )}

                    {item.multiple_documents_note && (
                      <div
                        role="status"
                        className="flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50/70 p-3 text-xs text-amber-900 dark:border-amber-900/60 dark:bg-amber-950/30 dark:text-amber-200"
                      >
                        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                        <span>{item.multiple_documents_note}</span>
                      </div>
                    )}

                    {item.computed_stats && item.computed_stats.length > 0 && (
                      <section className="space-y-2 rounded-xl border border-blue-200 bg-brand-soft/60 p-3.5 text-xs dark:border-blue-900/50">
                        <p className="font-semibold uppercase tracking-wider text-brand-primary">
                          Verified Computed Values (from retrieved rows)
                        </p>
                        {item.computed_stats.map((stat) => (
                          <div key={stat.column} className="space-y-1.5">
                            <p className="font-semibold text-ink-primary">{stat.column}</p>
                            <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
                              <div className="rounded-lg border border-surface-border bg-surface-card p-2">
                                <span className="block text-[10px] text-ink-secondary">Count</span>
                                <span className="font-semibold text-ink-primary">{stat.count}</span>
                              </div>
                              <div className="rounded-lg border border-surface-border bg-surface-card p-2">
                                <span className="block text-[10px] text-ink-secondary">
                                  Min (Row {stat.min_row_number})
                                </span>
                                <span className="font-semibold text-ink-primary">
                                  {stat.min_value}
                                </span>
                              </div>
                              <div className="rounded-lg border border-surface-border bg-surface-card p-2">
                                <span className="block text-[10px] text-ink-secondary">
                                  Max (Row {stat.max_row_number})
                                </span>
                                <span className="font-semibold text-ink-primary">
                                  {stat.max_value}
                                </span>
                              </div>
                              <div className="rounded-lg border border-surface-border bg-surface-card p-2">
                                <span className="block text-[10px] text-ink-secondary">Average</span>
                                <span className="font-semibold text-ink-primary">
                                  {Number(stat.average.toFixed(2))}
                                </span>
                              </div>
                              <div className="rounded-lg border border-surface-border bg-surface-card p-2">
                                <span className="block text-[10px] text-ink-secondary">Median</span>
                                <span className="font-semibold text-ink-primary">
                                  {stat.median !== null && stat.median !== undefined
                                    ? Number(stat.median.toFixed(2))
                                    : "N/A"}
                                </span>
                              </div>
                              <div className="rounded-lg border border-surface-border bg-surface-card p-2">
                                <span className="block text-[10px] text-ink-secondary">Std Dev</span>
                                <span className="font-semibold text-ink-primary">
                                  {stat.std_dev !== null && stat.std_dev !== undefined
                                    ? Number(stat.std_dev.toFixed(2))
                                    : "N/A"}
                                </span>
                              </div>
                              <div className="rounded-lg border border-surface-border bg-surface-card p-2">
                                <span className="block text-[10px] text-ink-secondary">Sum</span>
                                <span className="font-semibold text-ink-primary">
                                  {Number(stat.total_sum.toFixed(2))}
                                </span>
                              </div>
                            </div>
                            <p className="text-[11px] text-ink-secondary">{stat.scope_note}</p>
                          </div>
                        ))}
                      </section>
                    )}

                    {!item.statistical_error &&
                      item.statistical_insights &&
                      item.statistical_insights.length > 0 && (
                      <section className="space-y-3 rounded-xl border border-emerald-200 bg-emerald-50/50 p-4 text-xs dark:border-emerald-900/50 dark:bg-emerald-950/20">
                        <p className="font-semibold uppercase tracking-wider text-emerald-700 dark:text-emerald-300">
                          Statistical Insights (Correlation &amp; Linear Regression)
                        </p>
                        {item.statistical_insights.map((rel) => (
                          <div key={`${rel.x_column}-${rel.y_column}`} className="space-y-2.5">
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <span className="font-semibold text-ink-primary">
                                X: {rel.x_column} → Y: {rel.y_column}
                                {rel.source_documents.length > 0 && (
                                  <span className="ml-2 font-normal text-ink-secondary">
                                    ({rel.source_documents[0]}
                                    {rel.sheet_name ? ` · Sheet: ${rel.sheet_name}` : ""})
                                  </span>
                                )}
                              </span>
                              <span className="rounded-full border border-emerald-200 bg-surface-card px-2 py-0.5 text-[11px] font-medium text-emerald-700 dark:border-emerald-800 dark:text-emerald-300">
                                {rel.strength_label}
                              </span>
                            </div>

                            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                              <div className="rounded-lg border border-surface-border bg-surface-card p-2.5">
                                <span className="block text-[10px] text-ink-secondary">
                                  Pearson Correlation (r)
                                </span>
                                <span className="font-bold text-ink-primary">
                                  {rel.pearson_r !== null ? rel.pearson_r.toFixed(4) : "Undefined"}
                                </span>
                              </div>
                              <div className="rounded-lg border border-surface-border bg-surface-card p-2.5">
                                <span className="block text-[10px] text-ink-secondary">
                                  R-squared (R²)
                                </span>
                                <span className="font-bold text-ink-primary">
                                  {rel.r_squared !== null ? rel.r_squared.toFixed(4) : "N/A"}
                                </span>
                              </div>
                              <div className="rounded-lg border border-surface-border bg-surface-card p-2.5">
                                <span className="block text-[10px] text-ink-secondary">
                                  Paired Observations (n)
                                </span>
                                <span className="font-bold text-ink-primary">
                                  {rel.n_observations}
                                  {rel.unique_source_rows
                                    ? ` / ${rel.unique_source_rows} unique`
                                    : ""}
                                  {rel.skipped_rows > 0 ? ` (${rel.skipped_rows} skipped)` : ""}
                                </span>
                              </div>
                              <div className="rounded-lg border border-surface-border bg-surface-card p-2.5 sm:col-span-1">
                                <span className="block text-[10px] text-ink-secondary">
                                  Regression Equation
                                </span>
                                <span className="font-mono text-[11px] font-semibold text-ink-primary break-words">
                                  {rel.regression_equation ?? "N/A"}
                                </span>
                              </div>
                            </div>

                            {(language === "both" || language === "en") && (
                              <div className="space-y-1 text-ink-primary">
                                <p className="leading-relaxed">{rel.interpretation_en}</p>
                                <p className="text-[11px] italic text-ink-secondary">
                                  {rel.causation_note_en}
                                </p>
                              </div>
                            )}

                            {(language === "both" || language === "te") && (
                              <div lang="te" className="space-y-1 border-t border-emerald-200/70 pt-2 text-ink-primary dark:border-emerald-900/40">
                                <p className="leading-relaxed">{rel.interpretation_te}</p>
                                <p className="text-[11px] italic text-ink-secondary">
                                  {rel.causation_note_te}
                                </p>
                              </div>
                            )}

                            <p className="text-[11px] text-ink-secondary">
                              {rel.scope_note ||
                                `${rel.source_documents.join(", ")}${rel.row_references.length > 0 ? ` · ${rel.row_references.join(", ")}` : ""}`}
                            </p>
                          </div>
                        ))}
                      </section>
                    )}

                    {showEn && item.sections.english && (
                      <section className="space-y-1.5">
                        <h3 className="text-xs font-semibold uppercase tracking-wider text-ink-secondary">
                          Section 1 · Simple English
                        </h3>
                        <StructuredMarkdown content={item.sections.english} />
                      </section>
                    )}

                    {showTe && item.sections.telugu && (
                      <section
                        lang="te"
                        className={`space-y-1.5 ${showEn ? "border-t border-surface-border pt-4" : ""}`}
                      >
                        <h3
                          lang="en"
                          className="text-xs font-semibold uppercase tracking-wider text-ink-secondary"
                        >
                          Section 2 · Simple Telugu
                        </h3>
                        <StructuredMarkdown content={item.sections.telugu} />
                      </section>
                    )}

                    {item.sections.additional && (
                      <section className="rounded-xl border border-surface-border bg-surface-bg p-3.5 space-y-1">
                        <h3 className="text-xs font-semibold uppercase tracking-wider text-ink-secondary">
                          Section 3 · Additional Information
                        </h3>
                        <StructuredMarkdown content={item.sections.additional} compact />
                      </section>
                    )}

                    {item.citations.length > 0 && (
                      <section className="space-y-2 border-t border-surface-border pt-3">
                        <h3 className="text-xs font-semibold uppercase tracking-wider text-ink-secondary">
                          Source Citations
                        </h3>
                        <ul className="space-y-2">
                          {item.citations.map((cite) => (
                            <li key={`${cite.document_id}-${cite.chunk_index}`}>
                              <button
                                type="button"
                                onClick={() => void handleOpenPreview(cite.document_id)}
                                className="w-full rounded-xl border border-surface-border bg-surface-bg p-3 text-left transition-colors hover:border-brand-primary"
                              >
                                <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                                  <span className="font-semibold text-brand-primary">
                                    [{cite.index}] {cite.document_name}
                                    {cite.sheet_name ? ` · Sheet: ${cite.sheet_name}` : ""}
                                    {cite.page_number !== null ? ` · Page ${cite.page_number}` : ""}
                                    {cite.row_references && cite.row_references.length > 0
                                      ? ` · ${cite.row_references.join(", ")}`
                                      : ""}
                                  </span>
                                  <span className="text-[11px] text-ink-secondary">
                                    Relevance {(cite.similarity * 100).toFixed(0)}%
                                  </span>
                                </div>
                                <p className="mt-1 text-xs leading-relaxed text-ink-secondary">
                                  {cite.snippet}
                                </p>
                              </button>
                            </li>
                          ))}
                        </ul>
                      </section>
                    )}

                    {item.model && (
                      <p className="text-[11px] text-ink-secondary">
                        Model: {item.provider} / {item.model} · {(item.latency_ms / 1000).toFixed(1)}s
                      </p>
                    )}
                  </article>
                );
              })}
            </div>
          )}
        </section>
      </div>

      {/* Document Details & Chunk Preview Modal */}
      {(previewDoc || loadingPreview) && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Document details"
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/50 p-4"
        >
          <div className="max-h-[85vh] w-full max-w-2xl overflow-y-auto rounded-2xl border border-surface-border bg-surface-card p-6 shadow-xl space-y-4">
            <div className="flex items-start justify-between gap-3">
              <div>
                <h2 className="text-base font-bold text-ink-primary">
                  {previewDoc ? previewDoc.filename : "Loading details…"}
                </h2>
                {previewDoc && (
                  <p className="mt-0.5 text-xs text-ink-secondary">
                    {previewDoc.extension.replace(".", "").toUpperCase()} ·{" "}
                    {formatFileSize(previewDoc.size_bytes)} · Status: {previewDoc.status_label}
                    {previewDoc.page_count !== null ? ` · ${previewDoc.page_count} pages/slides` : ""}
                    {` · ${previewDoc.chunk_count} indexed chunks`}
                  </p>
                )}
              </div>
              <button
                type="button"
                aria-label="Close preview"
                onClick={() => setPreviewDoc(null)}
                className="rounded-lg p-1.5 text-ink-secondary hover:bg-surface-subtle hover:text-ink-primary"
              >
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>

            {loadingPreview && !previewDoc ? (
              <LoadingSkeleton lines={4} />
            ) : previewDoc ? (
              previewDoc.preview_chunks.length === 0 ? (
                <p className="rounded-xl border border-surface-border bg-surface-bg p-4 text-xs text-ink-secondary">
                  {previewDoc.error_message ||
                    "No indexed text chunks are available for this document yet."}
                </p>
              ) : (
                <div className="space-y-3">
                  <p className="text-xs font-semibold uppercase tracking-wider text-ink-secondary">
                    Indexed Chunk Preview (first {previewDoc.preview_chunks.length})
                  </p>
                  {previewDoc.preview_chunks.map((chunk) => (
                    <div
                      key={chunk.chunk_index}
                      className="rounded-xl border border-surface-border bg-surface-bg p-3.5 text-xs"
                    >
                      <p className="mb-1 font-semibold text-brand-primary">
                        Chunk #{chunk.chunk_index + 1}
                        {chunk.page_number !== null ? ` · Page ${chunk.page_number}` : ""}
                        {chunk.token_count !== null ? ` · ~${chunk.token_count} tokens` : ""}
                      </p>
                      <p className="whitespace-pre-wrap leading-relaxed text-ink-secondary">
                        {chunk.content}
                      </p>
                    </div>
                  ))}
                </div>
              )
            ) : null}
          </div>
        </div>
      )}

      {/* Delete Confirmation Modal */}
      {confirmDeleteDoc && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Confirm document deletion"
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/50 p-4"
        >
          <div className="w-full max-w-md rounded-2xl border border-surface-border bg-surface-card p-6 shadow-xl space-y-4">
            <h2 className="text-base font-bold text-ink-primary">Delete document?</h2>
            <p className="text-sm text-ink-secondary">
              Are you sure you want to delete{" "}
              <span className="font-semibold text-ink-primary">{confirmDeleteDoc.filename}</span>?
              This permanently removes the private file and all associated vector chunks.
            </p>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                disabled={Boolean(deletingId)}
                onClick={() => setConfirmDeleteDoc(null)}
                className="rounded-xl border border-surface-border bg-surface-bg px-4 py-2 text-sm font-medium text-ink-secondary hover:text-ink-primary"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={Boolean(deletingId)}
                onClick={() => void handleConfirmDelete()}
                className="inline-flex items-center gap-2 rounded-xl bg-red-600 px-4 py-2 text-sm font-semibold text-white hover:bg-red-700 disabled:opacity-50"
              >
                {deletingId && <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />}
                Delete
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
