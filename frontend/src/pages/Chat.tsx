import { useEffect, useRef, useState } from "react";
import { useLocation } from "react-router-dom";
import { MessageSquarePlus, Trash2 } from "lucide-react";
import { usePreferences } from "../contexts/PreferencesContext";
import { useWorkspace } from "../contexts/WorkspaceContext";
import { useDocumentTitle } from "../hooks/useDocumentTitle";
import { fetchChatStatus } from "../services/api";
import type { ChatStatusResponse } from "../types/api";
import { ChatComposer } from "../components/chat/ChatComposer";
import { ChatMessage } from "../components/chat/ChatMessage";
import { EmptyState, ErrorState, LoadingSkeleton, StatusBanner } from "../components/common/StateViews";

interface ChatLocationState {
  initialPrompt?: string;
}

export default function Chat() {
  useDocumentTitle("Chat");
  const location = useLocation();
  const { language } = usePreferences();
  const {
    activeConversation,
    loadingMessages,
    isGenerating,
    chatError,
    clearChatError,
    stagedFiles,
    addStagedFiles,
    removeStagedFile,
    clearStagedFiles,
    sendMessage,
    stopGeneration,
    clearActiveConversation,
  } = useWorkspace();

  const [aiStatus, setAiStatus] = useState<ChatStatusResponse | null>(null);
  const sentInitialRef = useRef(false);

  useEffect(() => {
    fetchChatStatus()
      .then(setAiStatus)
      .catch(() => setAiStatus(null));
  }, []);

  useEffect(() => {
    const state = location.state as ChatLocationState | null;
    if (state?.initialPrompt && !sentInitialRef.current) {
      sentInitialRef.current = true;
      void sendMessage(state.initialPrompt, language);
      window.history.replaceState({}, "");
    }
  }, [location.state, language, sendMessage]);

  const handleSubmit = (prompt: string) => {
    void sendMessage(prompt, language);
    clearStagedFiles();
  };

  return (
    <div className="flex min-h-[calc(100dvh-7.5rem)] flex-col">
      <header className="mb-4 flex flex-wrap items-center justify-between gap-3 border-b border-surface-border pb-4">
        <div className="min-w-0">
          <h1 className="truncate text-xl font-bold tracking-tight text-ink-primary">
            {activeConversation ? activeConversation.title : "New Chat"}
          </h1>
          <p className="text-xs text-ink-secondary">
            Bilingual response format:{" "}
            {language === "both"
              ? "Simple English + Simple Telugu"
              : language === "te"
                ? "Simple Telugu only"
                : "Simple English only"}
            {aiStatus?.configured && ` · ${aiStatus.provider} (${aiStatus.model})`}
          </p>
        </div>

        {activeConversation && (
          <button
            type="button"
            onClick={() => void clearActiveConversation()}
            disabled={isGenerating}
            className="inline-flex items-center gap-1.5 rounded-lg border border-surface-border bg-surface-card px-3 py-1.5 text-xs font-medium text-ink-secondary hover:border-red-300 hover:text-red-600 transition-colors disabled:opacity-50"
          >
            <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
            Delete conversation
          </button>
        )}
      </header>

      {aiStatus && !aiStatus.configured && (
        <div className="mb-4">
          <StatusBanner
            tone="warning"
            title="AI provider key not configured on backend"
            description={
              aiStatus.missing_env_vars.length > 0
                ? `Active provider "${aiStatus.provider}" requires ${aiStatus.missing_env_vars.join(", ")} in backend/.env. No simulated or fake AI answers will be returned.`
                : `Active provider "${aiStatus.provider}" is not currently configured on the server. No simulated or fake AI answers will be returned.`
            }
          />
        </div>
      )}

      {chatError && (
        <div className="mb-4">
          <ErrorState
            title="Chat request failed"
            message={chatError}
            onRetry={clearChatError}
          />
        </div>
      )}

      <div className="flex-1 space-y-4 overflow-y-auto pb-6">
        {loadingMessages ? (
          <LoadingSkeleton lines={4} />
        ) : !activeConversation || activeConversation.messages.length === 0 ? (
          <EmptyState
            icon={MessageSquarePlus}
            title="Ask SarvaAI anything"
            description="Your conversations are saved securely under your authenticated account in PostgreSQL. Responses appear in Simple English, Simple Telugu, or both based on your language selector."
          />
        ) : (
          <div className="space-y-4" aria-live="polite">
            {activeConversation.messages.map((msg) => (
              <ChatMessage key={msg.id} message={msg} languagePreference={language} />
            ))}
          </div>
        )}
      </div>

      <div className="sticky bottom-0 bg-surface-bg pt-2 pb-2">
        <ChatComposer
          attachments={stagedFiles}
          onAddAttachments={addStagedFiles}
          onRemoveAttachment={removeStagedFile}
          onSubmit={handleSubmit}
          isGenerating={isGenerating}
          onStop={stopGeneration}
          size="compact"
        />
      </div>
    </div>
  );
}
