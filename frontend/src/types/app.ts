export type ThemeMode = "light" | "dark" | "system";

export type LanguagePreference = "both" | "en" | "te";

export interface AttachedFileItem {
  id: string;
  file: File;
  name: string;
  sizeBytes: number;
  extension: string;
  mimeType: string;
  addedAt: string;
}

export interface CitationItem {
  title: string;
  url?: string;
  documentName?: string;
  pageNumber?: number;
  publishedAt?: string;
}

export interface StructuredAnswerSections {
  english?: string;
  telugu?: string;
  additional?: string;
}

export type MessageRole = "user" | "assistant" | "system_notice";

export interface ChatMessageData {
  id: string;
  role: MessageRole;
  content: string;
  createdAt: string;
  domain?: string;
  languagePreference?: LanguagePreference;
  attachments?: Array<{ name: string; sizeBytes: number; extension: string }>;
  sections?: StructuredAnswerSections;
  citations?: CitationItem[];
  isStreaming?: boolean;
  isSaved?: boolean;
  feedback?: "helpful" | "unhelpful" | null;
  statusNote?: string;
}

export interface ConversationDraft {
  id: string;
  title: string;
  createdAt: string;
  updatedAt: string;
  languagePreference: LanguagePreference;
  messages: ChatMessageData[];
}

export interface ToastMessage {
  id: string;
  title: string;
  description?: string;
  variant: "info" | "success" | "warning" | "error";
}
