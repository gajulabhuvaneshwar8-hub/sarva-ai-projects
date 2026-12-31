import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ArrowRight, Clock, MessageSquare, Sparkles, Trash2 } from "lucide-react";
import { AI_FEATURE_CARDS, SUGGESTED_PROMPTS } from "../data/navigation";
import { useWorkspace } from "../contexts/WorkspaceContext";
import { useDocumentTitle } from "../hooks/useDocumentTitle";
import { ChatComposer } from "../components/chat/ChatComposer";
import { EmptyState } from "../components/common/StateViews";

export default function Dashboard() {
  useDocumentTitle("Dashboard");
  const navigate = useNavigate();
  const [composerValue, setComposerValue] = useState("");
  const {
    conversations,
    stagedFiles,
    addStagedFiles,
    removeStagedFile,
    clearStagedFiles,
    selectConversation,
    deleteConversation,
  } = useWorkspace();

  const handleSubmit = (prompt: string) => {
    selectConversation(null);
    clearStagedFiles();
    navigate("/chat", { state: { initialPrompt: prompt } });
  };

  return (
    <div className="space-y-8 pb-8">
      {/* Welcome / Hero */}
      <section className="pt-2 text-center sm:pt-4">
        <span className="inline-flex items-center gap-1.5 rounded-full border border-surface-border bg-surface-card px-3 py-1 text-xs font-medium text-brand-primary shadow-sm">
          <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
          One AI. Every Question. Every Language. Every Solution.
        </span>
        <h1 className="mt-4 text-3xl font-bold tracking-tight text-ink-primary sm:text-4xl">
          Welcome to Sarva<span className="text-brand-primary">AI</span>
        </h1>
        <p className="mx-auto mt-2 max-w-2xl text-sm text-ink-secondary sm:text-base">
          Ask questions, upload documents or datasets, and explore specialized assistants with
          explanations in simple English and{" "}
          <span lang="te" className="font-medium text-ink-primary">
            తెలుగు
          </span>
          .
        </p>

        {/* Large AI Question Composer */}
        <div className="mx-auto mt-6 max-w-3xl text-left">
          <ChatComposer
            value={composerValue}
            onValueChange={setComposerValue}
            attachments={stagedFiles}
            onAddAttachments={addStagedFiles}
            onRemoveAttachment={removeStagedFile}
            onSubmit={handleSubmit}
            size="large"
            submitLabel="Start conversation draft"
          />

          {/* Suggested Prompts */}
          <div className="mt-4 flex flex-wrap justify-center gap-2" aria-label="Suggested prompts">
            {SUGGESTED_PROMPTS.map((item) => (
              <button
                key={item.id}
                type="button"
                onClick={() => setComposerValue(item.prompt)}
                className="inline-flex items-center gap-1.5 rounded-full border border-surface-border bg-surface-card px-3.5 py-1.5 text-xs font-medium text-ink-secondary shadow-sm hover:border-brand-primary/40 hover:text-brand-primary transition-colors min-h-[34px]"
              >
                <span>{item.label}</span>
              </button>
            ))}
          </div>
        </div>
      </section>

      {/* AI Module Cards */}
      <section aria-labelledby="modules-heading">
        <div className="mb-4 flex items-center justify-between gap-2">
          <div>
            <h2 id="modules-heading" className="text-lg font-semibold text-ink-primary">
              Explore AI Modules
            </h2>
            <p className="text-xs text-ink-secondary">
              Dedicated domain assistants ready to connect with live backend services.
            </p>
          </div>
        </div>

        <ul className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {AI_FEATURE_CARDS.map((card) => {
            const Icon = card.icon;
            return (
              <li key={card.id}>
                <Link
                  to={card.path}
                  className="group flex h-full flex-col rounded-2xl border border-surface-border bg-surface-card p-5 shadow-sm transition-all hover:border-brand-primary/40 hover:shadow-md"
                >
                  <div className="flex items-start justify-between gap-3">
                    <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-brand-soft text-brand-primary">
                      <Icon className="h-5 w-5" aria-hidden="true" />
                    </div>
                    <span className="rounded-full border border-surface-border bg-surface-subtle px-2 py-0.5 text-[11px] font-medium text-ink-secondary">
                      {card.phase}
                    </span>
                  </div>
                  <h3 className="mt-4 text-sm font-semibold text-ink-primary group-hover:text-brand-primary transition-colors">
                    {card.title}
                  </h3>
                  <p lang="te" className="mt-0.5 text-xs font-medium text-brand-primary/90">
                    {card.teluguLabel}
                  </p>
                  <p className="mt-2 flex-1 text-xs leading-relaxed text-ink-secondary">
                    {card.description}
                  </p>
                  <span className="mt-4 inline-flex items-center gap-1 text-xs font-medium text-brand-primary">
                    Open module
                    <ArrowRight
                      className="h-3.5 w-3.5 transition-transform group-hover:translate-x-0.5"
                      aria-hidden="true"
                    />
                  </span>
                </Link>
              </li>
            );
          })}
        </ul>
      </section>

      {/* Recent Conversations */}
      <section aria-labelledby="recent-heading">
        <div className="mb-4 flex items-center justify-between gap-2">
          <h2 id="recent-heading" className="text-lg font-semibold text-ink-primary">
            Recent Conversations
          </h2>
          {conversations.length > 0 && (
            <span className="text-xs text-ink-secondary">
              {conversations.length} session draft{conversations.length > 1 ? "s" : ""}
            </span>
          )}
        </div>

        {conversations.length === 0 ? (
          <EmptyState
            icon={MessageSquare}
            title="No conversations yet"
            badge="Session empty state"
            description="Ask a question in the composer above to create a draft conversation. Persistent history across accounts connects in Phases 3–5."
          />
        ) : (
          <ul className="divide-y divide-surface-border rounded-2xl border border-surface-border bg-surface-card shadow-sm">
            {conversations.map((conv) => (
              <li
                key={conv.id}
                className="flex items-center justify-between gap-3 px-4 py-3.5 hover:bg-surface-bg transition-colors"
              >
                <button
                  type="button"
                  onClick={() => {
                    selectConversation(conv.id);
                    navigate("/chat");
                  }}
                  className="flex min-w-0 flex-1 items-center gap-3 text-left"
                >
                  <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-brand-soft text-brand-primary">
                    <MessageSquare className="h-4 w-4" aria-hidden="true" />
                  </div>
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-medium text-ink-primary">{conv.title}</p>
                    <p className="mt-0.5 flex items-center gap-1.5 text-xs text-ink-secondary">
                      <Clock className="h-3 w-3" aria-hidden="true" />
                      {new Date(conv.updatedAt).toLocaleTimeString([], {
                        hour: "2-digit",
                        minute: "2-digit",
                      })}
                      <span>·</span>
                      <span>
                        {conv.languagePreference === "both"
                          ? "EN + TE"
                          : conv.languagePreference === "te"
                            ? "Telugu"
                            : "English"}
                      </span>
                    </p>
                  </div>
                </button>
                <button
                  type="button"
                  onClick={() => deleteConversation(conv.id)}
                  aria-label={`Delete conversation ${conv.title}`}
                  className="rounded-lg p-2 text-ink-secondary hover:bg-surface-subtle hover:text-red-600"
                >
                  <Trash2 className="h-4 w-4" aria-hidden="true" />
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
