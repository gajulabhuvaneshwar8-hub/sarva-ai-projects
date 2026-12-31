import type {
  AgricultureAskRequest,
  AgricultureAskResponse,
  AgricultureStatusResponse,
  AnalyticsStatusResponse,
  AstrologyReadingRequest,
  AstrologyReadingResponse,
  AstrologyStatusResponse,
  AuthStatusResponse,
  ChartDataResponse,
  ChartType,
  ChatRequest,
  ChatResponse,
  ChatStatusResponse,
  CodeConvertRequest,
  CodeConvertResponse,
  CodeExecuteResponse,
  CodeStatusResponse,
  CodeValidateResponse,
  ConversationDetailResponse,
  ConversationResponse,
  CurrentWeatherResponse,
  DatasetAnalysisResponse,
  DatasetInsightsResponse,
  DatasetItemResponse,
  DocumentChatRequest,
  DocumentChatResponse,
  DocumentDetailResponse,
  DocumentItemResponse,
  DocumentStatusConfigResponse,
  HealthResponse,
  MessageResponse,
  ReadinessResponse,
  ResearchSearchRequest,
  ResearchSearchResponse,
  ResearchStatusResponse,
  StudyGenerateRequest,
  StudyGenerateResponse,
  StudyStatusResponse,
  UserProfileResponse,
  UserProfileUpdate,
  VisionAnalyzeResponse,
  VisionMode,
  VisionStatusResponse,
  VoiceMode,
  VoiceProcessResponse,
  VoiceStatusResponse,
  WeatherForecastResponse,
  WeatherStatusResponse,
} from "../types/api";

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/$/, "");

export class ApiError extends Error {
  status: number;
  code: string;
  retryAfterSeconds: number | null;

  constructor(
    message: string,
    status: number,
    code = "api_error",
    retryAfterSeconds: number | null = null,
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.retryAfterSeconds = retryAfterSeconds;
  }
}

export interface ApiFetchOptions extends RequestInit {
  authToken?: string | null;
}

export async function apiFetch<T>(path: string, init?: ApiFetchOptions): Promise<T> {
  const { authToken, headers, ...rest } = init ?? {};
  const mergedHeaders: Record<string, string> = {
    "Content-Type": "application/json",
    ...(headers as Record<string, string> | undefined),
  };
  if (authToken) {
    mergedHeaders.Authorization = `Bearer ${authToken}`;
  }

  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...rest,
    headers: mergedHeaders,
  });

  if (!response.ok) {
    let message = `Request failed with status ${response.status}`;
    let code = "api_error";
    try {
      const data = await response.json();
      if (data?.error?.message) {
        message = data.error.message;
        code = data.error.code ?? code;
      }
    } catch {
      // Keep default error message if body is not JSON
    }
    const retryHeader = response.headers.get("Retry-After");
    const parsedRetry = retryHeader ? Number.parseInt(retryHeader, 10) : NaN;
    const retryAfter = Number.isFinite(parsedRetry) && parsedRetry > 0 ? parsedRetry : null;
    throw new ApiError(message, response.status, code, retryAfter);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  return (await response.json()) as T;
}

export function fetchHealth(): Promise<HealthResponse> {
  return apiFetch<HealthResponse>("/api/v1/health");
}

export function fetchReadiness(): Promise<ReadinessResponse> {
  return apiFetch<ReadinessResponse>("/api/v1/health/ready");
}

export function fetchAuthStatus(): Promise<AuthStatusResponse> {
  return apiFetch<AuthStatusResponse>("/api/v1/auth/status");
}

export function fetchCurrentProfile(authToken: string): Promise<UserProfileResponse> {
  return apiFetch<UserProfileResponse>("/api/v1/auth/me", { authToken });
}

export function updateCurrentProfile(
  authToken: string,
  payload: UserProfileUpdate
): Promise<UserProfileResponse> {
  return apiFetch<UserProfileResponse>("/api/v1/auth/me", {
    method: "PATCH",
    body: JSON.stringify(payload),
    authToken,
  });
}

export function fetchChatStatus(): Promise<ChatStatusResponse> {
  return apiFetch<ChatStatusResponse>("/api/v1/chat/status");
}

export function fetchConversations(authToken: string): Promise<ConversationResponse[]> {
  return apiFetch<ConversationResponse[]>("/api/v1/conversations", { authToken });
}

export function fetchConversationDetail(
  authToken: string,
  conversationId: string
): Promise<ConversationDetailResponse> {
  return apiFetch<ConversationDetailResponse>(`/api/v1/conversations/${conversationId}`, {
    authToken,
  });
}

export function deleteConversationApi(
  authToken: string,
  conversationId: string
): Promise<void> {
  return apiFetch<void>(`/api/v1/conversations/${conversationId}`, {
    method: "DELETE",
    authToken,
  });
}

export function sendChatMessage(
  authToken: string,
  payload: ChatRequest
): Promise<ChatResponse> {
  return apiFetch<ChatResponse>("/api/v1/chat", {
    method: "POST",
    body: JSON.stringify(payload),
    authToken,
  });
}

export interface StreamChatHandlers {
  onStart?: (event: {
    conversation_id: string;
    conversation_title: string;
    detected_language: string;
    detected_domain: string;
    user_message: MessageResponse;
  }) => void;
  onDelta?: (text: string) => void;
  onDone?: (event: {
    conversation_id: string;
    assistant_message: MessageResponse;
    provider: string;
    model: string;
    latency_ms: number;
  }) => void;
  onError?: (error: { code: string; message: string }) => void;
}

export async function streamChatMessage(
  authToken: string,
  payload: ChatRequest,
  handlers: StreamChatHandlers,
  signal?: AbortSignal
): Promise<void> {
  const response = await fetch(`${API_BASE_URL}/api/v1/chat/stream`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${authToken}`,
    },
    body: JSON.stringify(payload),
    signal,
  });

  if (!response.ok || !response.body) {
    let message = `Request failed with status ${response.status}`;
    let code = "api_error";
    try {
      const data = await response.json();
      if (data?.error?.message) {
        message = data.error.message;
        code = data.error.code ?? code;
      }
    } catch {
      // keep fallback message
    }
    const retryHeader = response.headers.get("Retry-After");
    const parsedRetry = retryHeader ? Number.parseInt(retryHeader, 10) : NaN;
    const retryAfter = Number.isFinite(parsedRetry) && parsedRetry > 0 ? parsedRetry : null;
    throw new ApiError(message, response.status, code, retryAfter);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  const processBlock = (block: string) => {
    const lines = block.split(/\r?\n/);
    let eventName = "message";
    const dataLines: string[] = [];
    for (const line of lines) {
      if (line.startsWith("event:")) {
        eventName = line.slice(6).trim();
      } else if (line.startsWith("data:")) {
        dataLines.push(line.slice(5).trim());
      }
    }
    if (dataLines.length === 0) return;
    const raw = dataLines.join("\n");
    let parsed: Record<string, unknown>;
    try {
      parsed = JSON.parse(raw) as Record<string, unknown>;
    } catch {
      return;
    }

    if (eventName === "start" && handlers.onStart) {
      handlers.onStart(parsed as Parameters<NonNullable<StreamChatHandlers["onStart"]>>[0]);
    } else if (eventName === "delta" && handlers.onDelta) {
      const text = typeof parsed.text === "string" ? parsed.text : "";
      if (text) handlers.onDelta(text);
    } else if (eventName === "done" && handlers.onDone) {
      handlers.onDone(parsed as Parameters<NonNullable<StreamChatHandlers["onDone"]>>[0]);
    } else if (eventName === "error" && handlers.onError) {
      handlers.onError({
        code: typeof parsed.code === "string" ? parsed.code : "stream_error",
        message:
          typeof parsed.message === "string"
            ? parsed.message
            : "An error occurred while streaming the response.",
      });
    }
  };

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let separatorIndex = buffer.indexOf("\n\n");
    while (separatorIndex !== -1) {
      const block = buffer.slice(0, separatorIndex).trim();
      buffer = buffer.slice(separatorIndex + 2);
      if (block) processBlock(block);
      separatorIndex = buffer.indexOf("\n\n");
    }
  }
  if (buffer.trim()) {
    processBlock(buffer.trim());
  }
}

export function fetchResearchStatus(): Promise<ResearchStatusResponse> {
  return apiFetch<ResearchStatusResponse>("/api/v1/research/status");
}

export function runWebResearch(
  authToken: string,
  payload: ResearchSearchRequest
): Promise<ResearchSearchResponse> {
  return apiFetch<ResearchSearchResponse>("/api/v1/research/search", {
    method: "POST",
    body: JSON.stringify(payload),
    authToken,
  });
}

export function fetchWeatherStatus(): Promise<WeatherStatusResponse> {
  return apiFetch<WeatherStatusResponse>("/api/v1/weather/status");
}

export function fetchCurrentWeather(
  city: string,
  units: "metric" | "imperial",
  authToken?: string | null
): Promise<CurrentWeatherResponse> {
  const qs = new URLSearchParams({ city, units });
  return apiFetch<CurrentWeatherResponse>(`/api/v1/weather/current?${qs.toString()}`, {
    authToken,
  });
}

export function fetchWeatherForecast(
  city: string,
  units: "metric" | "imperial",
  authToken?: string | null
): Promise<WeatherForecastResponse> {
  const qs = new URLSearchParams({ city, units });
  return apiFetch<WeatherForecastResponse>(`/api/v1/weather/forecast?${qs.toString()}`, {
    authToken,
  });
}

export function fetchAgricultureStatus(): Promise<AgricultureStatusResponse> {
  return apiFetch<AgricultureStatusResponse>("/api/v1/agriculture/status");
}

export function askAgricultureApi(
  authToken: string,
  payload: AgricultureAskRequest
): Promise<AgricultureAskResponse> {
  return apiFetch<AgricultureAskResponse>("/api/v1/agriculture/ask", {
    method: "POST",
    body: JSON.stringify(payload),
    authToken,
  });
}

export function fetchCodeStatus(): Promise<CodeStatusResponse> {
  return apiFetch<CodeStatusResponse>("/api/v1/code/status");
}

export function validateCodeApi(
  authToken: string,
  payload: { language: string; code: string }
): Promise<CodeValidateResponse> {
  return apiFetch<CodeValidateResponse>("/api/v1/code/validate", {
    method: "POST",
    body: JSON.stringify(payload),
    authToken,
  });
}

export function executeCodeApi(
  authToken: string,
  payload: { language: string; code: string; timeout_seconds?: number },
  signal?: AbortSignal
): Promise<CodeExecuteResponse> {
  return apiFetch<CodeExecuteResponse>("/api/v1/code/execute", {
    method: "POST",
    body: JSON.stringify(payload),
    authToken,
    signal,
  });
}

export function convertCodeApi(
  authToken: string,
  payload: CodeConvertRequest
): Promise<CodeConvertResponse> {
  return apiFetch<CodeConvertResponse>("/api/v1/code/convert", {
    method: "POST",
    body: JSON.stringify(payload),
    authToken,
  });
}

export function fetchAnalyticsStatus(): Promise<AnalyticsStatusResponse> {
  return apiFetch<AnalyticsStatusResponse>("/api/v1/analytics/status");
}

export async function uploadDatasetApi(
  authToken: string,
  file: File
): Promise<DatasetAnalysisResponse> {
  const formData = new FormData();
  formData.append("file", file);
  const response = await fetch(`${API_BASE_URL}/api/v1/analytics/datasets/upload`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${authToken}`,
    },
    body: formData,
  });
  if (!response.ok) {
    let message = `Upload failed with status ${response.status}`;
    let code = "upload_error";
    try {
      const data = await response.json();
      if (data?.error?.message) {
        message = data.error.message;
        code = data.error.code ?? code;
      }
    } catch {
      // keep default
    }
    const retryHeader = response.headers.get("Retry-After");
    const parsedRetry = retryHeader ? Number.parseInt(retryHeader, 10) : NaN;
    const retryAfter = Number.isFinite(parsedRetry) && parsedRetry > 0 ? parsedRetry : null;
    throw new ApiError(message, response.status, code, retryAfter);
  }
  return (await response.json()) as DatasetAnalysisResponse;
}

export function fetchDatasetsApi(authToken: string): Promise<DatasetItemResponse[]> {
  return apiFetch<DatasetItemResponse[]>("/api/v1/analytics/datasets", { authToken });
}

export function fetchDatasetAnalysisApi(
  authToken: string,
  datasetId: string
): Promise<DatasetAnalysisResponse> {
  return apiFetch<DatasetAnalysisResponse>(`/api/v1/analytics/datasets/${datasetId}/analyze`, {
    authToken,
  });
}

export function fetchDatasetChartApi(
  authToken: string,
  datasetId: string,
  payload: {
    chart_type: ChartType;
    x_column?: string | null;
    y_column?: string | null;
    aggregation?: "mean" | "sum" | "median";
    bins?: number;
  }
): Promise<ChartDataResponse> {
  return apiFetch<ChartDataResponse>(`/api/v1/analytics/datasets/${datasetId}/chart`, {
    method: "POST",
    body: JSON.stringify(payload),
    authToken,
  });
}

export function fetchDatasetInsightsApi(
  authToken: string,
  datasetId: string,
  payload: { question?: string | null; language: "both" | "en" | "te" }
): Promise<DatasetInsightsResponse> {
  return apiFetch<DatasetInsightsResponse>(`/api/v1/analytics/datasets/${datasetId}/insights`, {
    method: "POST",
    body: JSON.stringify(payload),
    authToken,
  });
}

export function deleteDatasetApi(authToken: string, datasetId: string): Promise<void> {
  return apiFetch<void>(`/api/v1/analytics/datasets/${datasetId}`, {
    method: "DELETE",
    authToken,
  });
}

export function fetchStudyStatus(): Promise<StudyStatusResponse> {
  return apiFetch<StudyStatusResponse>("/api/v1/study/status");
}

export function generateStudyAnswerApi(
  authToken: string,
  payload: StudyGenerateRequest
): Promise<StudyGenerateResponse> {
  return apiFetch<StudyGenerateResponse>("/api/v1/study/generate", {
    method: "POST",
    body: JSON.stringify(payload),
    authToken,
  });
}

export function fetchDocumentsStatus(): Promise<DocumentStatusConfigResponse> {
  return apiFetch<DocumentStatusConfigResponse>("/api/v1/documents/status");
}

export function uploadDocumentApi(
  authToken: string,
  file: File,
  onProgress?: (percent: number) => void
): Promise<DocumentItemResponse> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${API_BASE_URL}/api/v1/documents/upload`);
    xhr.setRequestHeader("Authorization", `Bearer ${authToken}`);

    if (onProgress && xhr.upload) {
      xhr.upload.onprogress = (event) => {
        if (event.lengthComputable) {
          onProgress(Math.min(100, Math.round((event.loaded / event.total) * 100)));
        }
      };
    }

    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          resolve(JSON.parse(xhr.responseText) as DocumentItemResponse);
        } catch {
          reject(new ApiError("Server returned an invalid response.", xhr.status, "upload_error"));
        }
        return;
      }
      let message = `Upload failed with status ${xhr.status}`;
      let code = "upload_error";
      try {
        const data = JSON.parse(xhr.responseText);
        if (data?.error?.message) {
          message = data.error.message;
          code = data.error.code ?? code;
        }
      } catch {
        // keep default message
      }
      reject(new ApiError(message, xhr.status, code));
    };

    xhr.onerror = () => {
      reject(new ApiError("Network error while uploading document.", 0, "network_error"));
    };

    const formData = new FormData();
    formData.append("file", file);
    xhr.send(formData);
  });
}

export function fetchDocumentsApi(authToken: string): Promise<DocumentItemResponse[]> {
  return apiFetch<DocumentItemResponse[]>("/api/v1/documents", { authToken });
}

export function fetchDocumentDetailApi(
  authToken: string,
  documentId: string
): Promise<DocumentDetailResponse> {
  return apiFetch<DocumentDetailResponse>(`/api/v1/documents/${documentId}`, { authToken });
}

export function reprocessDocumentApi(
  authToken: string,
  documentId: string
): Promise<DocumentItemResponse> {
  return apiFetch<DocumentItemResponse>(`/api/v1/documents/${documentId}/reprocess`, {
    method: "POST",
    authToken,
  });
}

export function deleteDocumentApi(authToken: string, documentId: string): Promise<void> {
  return apiFetch<void>(`/api/v1/documents/${documentId}`, {
    method: "DELETE",
    authToken,
  });
}

export function askDocumentsApi(
  authToken: string,
  payload: DocumentChatRequest
): Promise<DocumentChatResponse> {
  return apiFetch<DocumentChatResponse>("/api/v1/documents/chat", {
    method: "POST",
    body: JSON.stringify(payload),
    authToken,
  });
}

export function fetchVisionStatus(): Promise<VisionStatusResponse> {
  return apiFetch<VisionStatusResponse>("/api/v1/vision/status");
}

export async function analyzeImageApi(
  authToken: string,
  payload: {
    file: File;
    mode: VisionMode;
    language_preference: "both" | "en" | "te";
    prompt?: string;
  }
): Promise<VisionAnalyzeResponse> {
  const formData = new FormData();
  formData.append("file", payload.file);
  formData.append("mode", payload.mode);
  formData.append("language_preference", payload.language_preference);
  if (payload.prompt && payload.prompt.trim()) {
    formData.append("prompt", payload.prompt.trim());
  }

  const response = await fetch(`${API_BASE_URL}/api/v1/vision/analyze`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${authToken}`,
    },
    body: formData,
  });

  if (!response.ok) {
    let message = `Image analysis failed with status ${response.status}`;
    let code = "vision_error";
    try {
      const data = await response.json();
      if (data?.error?.message) {
        message = data.error.message;
        code = data.error.code ?? code;
      }
    } catch {
      // keep default
    }
    const retryHeader = response.headers.get("Retry-After");
    const parsedRetry = retryHeader ? Number.parseInt(retryHeader, 10) : NaN;
    const retryAfter = Number.isFinite(parsedRetry) && parsedRetry > 0 ? parsedRetry : null;
    throw new ApiError(message, response.status, code, retryAfter);
  }

  return (await response.json()) as VisionAnalyzeResponse;
}

export function fetchVoiceStatus(): Promise<VoiceStatusResponse> {
  return apiFetch<VoiceStatusResponse>("/api/v1/voice/status");
}

export async function processVoiceAudioApi(
  authToken: string,
  payload: {
    file: File;
    mode: VoiceMode;
    language_preference: "both" | "en" | "te";
    prompt?: string;
  }
): Promise<VoiceProcessResponse> {
  const formData = new FormData();
  formData.append("file", payload.file);
  formData.append("mode", payload.mode);
  formData.append("language_preference", payload.language_preference);
  if (payload.prompt && payload.prompt.trim()) {
    formData.append("prompt", payload.prompt.trim());
  }

  const response = await fetch(`${API_BASE_URL}/api/v1/voice/transcribe-and-respond`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${authToken}`,
    },
    body: formData,
  });

  if (!response.ok) {
    let message = `Voice processing failed with status ${response.status}`;
    let code = "voice_error";
    try {
      const data = await response.json();
      if (data?.error?.message) {
        message = data.error.message;
        code = data.error.code ?? code;
      }
    } catch {
      // keep default
    }
    const retryHeader = response.headers.get("Retry-After");
    const parsedRetry = retryHeader ? Number.parseInt(retryHeader, 10) : NaN;
    const retryAfter = Number.isFinite(parsedRetry) && parsedRetry > 0 ? parsedRetry : null;
    throw new ApiError(message, response.status, code, retryAfter);
  }

  return (await response.json()) as VoiceProcessResponse;
}

export function fetchAstrologyStatus(): Promise<AstrologyStatusResponse> {
  return apiFetch<AstrologyStatusResponse>("/api/v1/astrology/status");
}

export function generateAstrologyReadingApi(
  authToken: string,
  payload: AstrologyReadingRequest
): Promise<AstrologyReadingResponse> {
  return apiFetch<AstrologyReadingResponse>("/api/v1/astrology/reading", {
    method: "POST",
    body: JSON.stringify(payload),
    authToken,
  });
}
