import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { useAuth } from "./AuthContext";
import {
  deleteConversationApi,
  fetchConversationDetail,
  fetchConversations,
  streamChatMessage,
} from "../services/api";
import type { ConversationResponse, MessageResponse } from "../types/api";
import type {
  AttachedFileItem,
  ChatMessageData,
  ConversationDraft,
  LanguagePreference,
} from "../types/app";

interface WorkspaceContextValue {
  conversations: ConversationDraft[];
  activeConversationId: string | null;
  activeConversation: ConversationDraft | null;
  loadingConversations: boolean;
  loadingMessages: boolean;
  isGenerating: boolean;
  chatError: string | null;
  stagedFiles: AttachedFileItem[];
  savedAnswers: ChatMessageData[];
  refreshConversations: () => Promise<void>;
  selectConversation: (id: string | null) => void;
  sendMessage: (
    prompt: string,
    language: LanguagePreference,
    domain?: string
  ) => Promise<void>;
  stopGeneration: () => void;
  clearChatError: () => void;
  clearActiveConversation: () => Promise<void>;
  deleteConversation: (id: string) => Promise<void>;
  addStagedFiles: (files: AttachedFileItem[]) => void;
  removeStagedFile: (id: string) => void;
  clearStagedFiles: () => void;
}

const WorkspaceContext = createContext<WorkspaceContextValue | null>(null);

function mapMessage(msg: MessageResponse): ChatMessageData {
  return {
    id: msg.id,
    role: msg.role === "system" ? "system_notice" : msg.role,
    content: msg.content,
    createdAt: msg.created_at,
    sections: msg.sections_json ?? undefined,
    citations: undefined,
  };
}

function mapConversation(conv: ConversationResponse, messages: ChatMessageData[] = []): ConversationDraft {
  return {
    id: conv.id,
    title: conv.title,
    createdAt: conv.created_at,
    updatedAt: conv.updated_at,
    languagePreference: conv.language_preference,
    messages,
  };
}

export function WorkspaceProvider({ children }: { children: ReactNode }) {
  const { accessToken } = useAuth();
  const [conversations, setConversations] = useState<ConversationDraft[]>([]);
  const [activeConversationId, setActiveConversationId] = useState<string | null>(null);
  const [loadingConversations, setLoadingConversations] = useState(false);
  const [loadingMessages, setLoadingMessages] = useState(false);
  const [isGenerating, setIsGenerating] = useState(false);
  const [chatError, setChatError] = useState<string | null>(null);
  const [stagedFiles, setStagedFiles] = useState<AttachedFileItem[]>([]);
  const [savedAnswers] = useState<ChatMessageData[]>([]);
  const abortRef = useRef<AbortController | null>(null);

  const refreshConversations = useCallback(async () => {
    if (!accessToken) {
      setConversations([]);
      setActiveConversationId(null);
      return;
    }
    setLoadingConversations(true);
    try {
      const items = await fetchConversations(accessToken);
      setConversations((prev) => {
        const existingMap = new Map(prev.map((c) => [c.id, c.messages]));
        return items.map((c) => mapConversation(c, existingMap.get(c.id) ?? []));
      });
    } catch (err) {
      console.error("Failed to load conversations:", err);
    } finally {
      setLoadingConversations(false);
    }
  }, [accessToken]);

  useEffect(() => {
    void refreshConversations();
  }, [refreshConversations]);

  const selectConversation = useCallback(
    (id: string | null) => {
      setChatError(null);
      setActiveConversationId(id);
      if (!id || !accessToken) return;

      setLoadingMessages(true);
      fetchConversationDetail(accessToken, id)
        .then((detail) => {
          const mappedMessages = detail.messages.map(mapMessage);
          setConversations((prev) => {
            const exists = prev.some((c) => c.id === detail.id);
            const updated = mapConversation(detail, mappedMessages);
            if (!exists) return [updated, ...prev];
            return prev.map((c) => (c.id === detail.id ? updated : c));
          });
        })
        .catch((err) => {
          setChatError(
            err instanceof Error ? err.message : "Failed to load conversation history."
          );
        })
        .finally(() => {
          setLoadingMessages(false);
        });
    },
    [accessToken]
  );

  const stopGeneration = useCallback(() => {
    abortRef.current?.abort();
    abortRef.current = null;
    setIsGenerating(false);
  }, []);

  const sendMessage = useCallback(
    async (prompt: string, language: LanguagePreference, domain?: string) => {
      const trimmed = prompt.trim();
      if (!trimmed) return;
      if (!accessToken) {
        setChatError("Please sign in to send messages.");
        return;
      }

      setChatError(null);
      setIsGenerating(true);

      const controller = new AbortController();
      abortRef.current = controller;
      const streamingTempId = `streaming-${crypto.randomUUID()}`;
      let targetConvId = activeConversationId;
      let accumulatedText = "";

      try {
        await streamChatMessage(
          accessToken,
          {
            message: trimmed,
            conversation_id: targetConvId,
            language_preference: language,
            domain: domain ?? null,
          },
          {
            onStart: (ev) => {
              targetConvId = ev.conversation_id;
              setActiveConversationId(ev.conversation_id);
              const userMsg = mapMessage(ev.user_message);
              const streamingPlaceholder: ChatMessageData = {
                id: streamingTempId,
                role: "assistant",
                content: "",
                createdAt: new Date().toISOString(),
                domain: ev.detected_domain,
                languagePreference: language,
                isStreaming: true,
              };
              setConversations((prev) => {
                const exists = prev.some((c) => c.id === ev.conversation_id);
                if (!exists) {
                  return [
                    {
                      id: ev.conversation_id,
                      title: ev.conversation_title,
                      createdAt: ev.user_message.created_at,
                      updatedAt: ev.user_message.created_at,
                      languagePreference: language,
                      messages: [userMsg, streamingPlaceholder],
                    },
                    ...prev,
                  ];
                }
                return prev.map((c) =>
                  c.id === ev.conversation_id
                    ? {
                        ...c,
                        updatedAt: ev.user_message.created_at,
                        languagePreference: language,
                        messages: [...c.messages, userMsg, streamingPlaceholder],
                      }
                    : c
                );
              });
            },
            onDelta: (delta) => {
              accumulatedText += delta;
              if (!targetConvId) return;
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === targetConvId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === streamingTempId ? { ...m, content: accumulatedText } : m
                        ),
                      }
                    : c
                )
              );
            },
            onDone: (ev) => {
              const finalMsg = mapMessage(ev.assistant_message);
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === ev.conversation_id
                    ? {
                        ...c,
                        updatedAt: ev.assistant_message.created_at,
                        messages: c.messages.map((m) =>
                          m.id === streamingTempId ? finalMsg : m
                        ),
                      }
                    : c
                )
              );
            },
            onError: (err) => {
              setChatError(err.message);
              if (targetConvId) {
                setConversations((prev) =>
                  prev.map((c) =>
                    c.id === targetConvId
                      ? {
                          ...c,
                          messages: c.messages.filter((m) => m.id !== streamingTempId),
                        }
                      : c
                  )
                );
              }
            },
          },
          controller.signal
        );
      } catch (err) {
        if (err instanceof DOMException && err.name === "AbortError") {
          // User pressed Stop
          if (targetConvId) {
            setConversations((prev) =>
              prev.map((c) =>
                c.id === targetConvId
                  ? {
                      ...c,
                      messages: c.messages.map((m) =>
                        m.id === streamingTempId ? { ...m, isStreaming: false } : m
                      ),
                    }
                  : c
              )
            );
          }
        } else {
          setChatError(
            err instanceof Error
              ? err.message
              : "Unable to connect to the SarvaAI chat backend."
          );
          if (targetConvId) {
            setConversations((prev) =>
              prev.map((c) =>
                c.id === targetConvId
                  ? {
                      ...c,
                      messages: c.messages.filter((m) => m.id !== streamingTempId),
                    }
                  : c
              )
            );
          }
        }
      } finally {
        abortRef.current = null;
        setIsGenerating(false);
      }
    },
    [accessToken, activeConversationId]
  );

  const deleteConversation = useCallback(
    async (id: string) => {
      if (!accessToken) return;
      try {
        await deleteConversationApi(accessToken, id);
        setConversations((prev) => prev.filter((conv) => conv.id !== id));
        setActiveConversationId((prev) => (prev === id ? null : prev));
      } catch (err) {
        setChatError(
          err instanceof Error ? err.message : "Failed to delete conversation."
        );
      }
    },
    [accessToken]
  );

  const clearActiveConversation = useCallback(async () => {
    if (!activeConversationId) return;
    await deleteConversation(activeConversationId);
  }, [activeConversationId, deleteConversation]);

  const addStagedFiles = useCallback((files: AttachedFileItem[]) => {
    setStagedFiles((prev) => [...prev, ...files]);
  }, []);

  const removeStagedFile = useCallback((id: string) => {
    setStagedFiles((prev) => prev.filter((item) => item.id !== id));
  }, []);

  const clearStagedFiles = useCallback(() => {
    setStagedFiles([]);
  }, []);

  const activeConversation =
    conversations.find((item) => item.id === activeConversationId) ?? null;

  return (
    <WorkspaceContext.Provider
      value={{
        conversations,
        activeConversationId,
        activeConversation,
        loadingConversations,
        loadingMessages,
        isGenerating,
        chatError,
        stagedFiles,
        savedAnswers,
        refreshConversations,
        selectConversation,
        sendMessage,
        stopGeneration,
        clearChatError: () => setChatError(null),
        clearActiveConversation,
        deleteConversation,
        addStagedFiles,
        removeStagedFile,
        clearStagedFiles,
      }}
    >
      {children}
    </WorkspaceContext.Provider>
  );
}

export function useWorkspace(): WorkspaceContextValue {
  const ctx = useContext(WorkspaceContext);
  if (!ctx) throw new Error("useWorkspace must be used inside WorkspaceProvider");
  return ctx;
}
