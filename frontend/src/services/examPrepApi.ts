import { ApiError, apiFetch } from "./api";
import type {
  BookmarkItemResponse,
  ExamMaterialDetailResponse,
  ExamMaterialResponse,
  ExamPrepStatusResponse,
  ExamProgressSummaryResponse,
  ExamQuestionBankDetailResponse,
  ExamQuestionBankSummaryResponse,
  ExamQuestionResponse,
  ExamQuestionType,
  ExamTopicItem,
  MockTestAttemptResponse,
  MockTestResponse,
} from "../types/examPrep";

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/$/, "");

export function fetchExamPrepStatus(): Promise<ExamPrepStatusResponse> {
  return apiFetch<ExamPrepStatusResponse>("/api/v1/exam-prep/status");
}

export async function uploadExamMaterialApi(
  authToken: string,
  formData: FormData
): Promise<ExamMaterialDetailResponse> {
  const response = await fetch(`${API_BASE_URL}/api/v1/exam-prep/materials`, {
    method: "POST",
    headers: { Authorization: `Bearer ${authToken}` },
    body: formData,
  });
  if (!response.ok) {
    let message = `Upload failed (${response.status})`;
    try {
      const data = await response.json();
      if (data?.error?.message) message = data.error.message;
    } catch {
      // ignore
    }
    throw new ApiError(message, response.status);
  }
  return (await response.json()) as ExamMaterialDetailResponse;
}

export function fetchExamMaterialsApi(authToken: string): Promise<ExamMaterialResponse[]> {
  return apiFetch<ExamMaterialResponse[]>("/api/v1/exam-prep/materials", { authToken });
}

export function fetchExamMaterialDetailApi(
  authToken: string,
  materialId: string
): Promise<ExamMaterialDetailResponse> {
  return apiFetch<ExamMaterialDetailResponse>(`/api/v1/exam-prep/materials/${materialId}`, {
    authToken,
  });
}

export function deleteExamMaterialApi(authToken: string, materialId: string): Promise<void> {
  return apiFetch<void>(`/api/v1/exam-prep/materials/${materialId}`, {
    method: "DELETE",
    authToken,
  });
}

export function updateExamTopicsApi(
  authToken: string,
  materialId: string,
  topics: ExamTopicItem[]
): Promise<ExamTopicItem[]> {
  return apiFetch<ExamTopicItem[]>(`/api/v1/exam-prep/materials/${materialId}/topics`, {
    method: "PATCH",
    body: JSON.stringify({ topics }),
    authToken,
  });
}

export function generateExamQuestionsApi(
  authToken: string,
  payload: {
    material_id: string;
    question_type: ExamQuestionType;
    count: number;
    unit_number?: number | null;
    unit_title?: string | null;
    topics?: string[] | null;
    language_preference: "both" | "en" | "te";
    exam_type: "Internal" | "Mid Examination" | "Semester Examination" | "General Practice";
  }
): Promise<ExamQuestionBankDetailResponse> {
  return apiFetch<ExamQuestionBankDetailResponse>("/api/v1/exam-prep/questions/generate", {
    method: "POST",
    body: JSON.stringify(payload),
    authToken,
  });
}

export function fetchQuestionBanksApi(
  authToken: string,
  materialId?: string
): Promise<ExamQuestionBankSummaryResponse[]> {
  const qs = materialId ? `?material_id=${encodeURIComponent(materialId)}` : "";
  return apiFetch<ExamQuestionBankSummaryResponse[]>(`/api/v1/exam-prep/question-banks${qs}`, {
    authToken,
  });
}

export function fetchQuestionBankDetailApi(
  authToken: string,
  bankId: string
): Promise<ExamQuestionBankDetailResponse> {
  return apiFetch<ExamQuestionBankDetailResponse>(`/api/v1/exam-prep/question-banks/${bankId}`, {
    authToken,
  });
}

export function regenerateQuestionBankApi(
  authToken: string,
  bankId: string
): Promise<ExamQuestionBankDetailResponse> {
  return apiFetch<ExamQuestionBankDetailResponse>(
    `/api/v1/exam-prep/question-banks/${bankId}/regenerate`,
    { method: "POST", authToken }
  );
}

export function setQuestionCompletedApi(
  authToken: string,
  questionId: string,
  isCompleted: boolean
): Promise<ExamQuestionResponse> {
  return apiFetch<ExamQuestionResponse>(`/api/v1/exam-prep/questions/${questionId}/complete`, {
    method: "PATCH",
    body: JSON.stringify({ is_completed: isCompleted }),
    authToken,
  });
}

export function fetchBookmarksApi(authToken: string): Promise<BookmarkItemResponse[]> {
  return apiFetch<BookmarkItemResponse[]>("/api/v1/exam-prep/bookmarks", { authToken });
}

export function addBookmarkApi(
  authToken: string,
  questionId: string,
  note?: string
): Promise<BookmarkItemResponse> {
  return apiFetch<BookmarkItemResponse>("/api/v1/exam-prep/bookmarks", {
    method: "POST",
    body: JSON.stringify({ question_id: questionId, note: note || null }),
    authToken,
  });
}

export function deleteBookmarkApi(authToken: string, bookmarkId: string): Promise<void> {
  return apiFetch<void>(`/api/v1/exam-prep/bookmarks/${bookmarkId}`, {
    method: "DELETE",
    authToken,
  });
}

export function generateMockTestApi(
  authToken: string,
  payload: {
    material_id: string;
    title?: string | null;
    unit_number?: number | null;
    difficulty: "Easy" | "Medium" | "Hard";
    question_count: number;
    question_types: Array<"mcq" | "2_mark" | "5_mark" | "10_mark" | "viva">;
    language_preference: "both" | "en" | "te";
  }
): Promise<MockTestResponse> {
  return apiFetch<MockTestResponse>("/api/v1/exam-prep/mock-tests/generate", {
    method: "POST",
    body: JSON.stringify(payload),
    authToken,
  });
}

export function fetchMockTestsApi(authToken: string): Promise<MockTestResponse[]> {
  return apiFetch<MockTestResponse[]>("/api/v1/exam-prep/mock-tests", { authToken });
}

export function submitMockTestApi(
  authToken: string,
  testId: string,
  answers: Record<string, string>
): Promise<MockTestAttemptResponse> {
  return apiFetch<MockTestAttemptResponse>(`/api/v1/exam-prep/mock-tests/${testId}/submit`, {
    method: "POST",
    body: JSON.stringify({ answers }),
    authToken,
  });
}

export function fetchExamProgressApi(authToken: string): Promise<ExamProgressSummaryResponse> {
  return apiFetch<ExamProgressSummaryResponse>("/api/v1/exam-prep/progress", { authToken });
}

export async function downloadExamPdf(
  authToken: string,
  path: string,
  filename: string
): Promise<void> {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    headers: { Authorization: `Bearer ${authToken}` },
  });
  if (!response.ok) {
    throw new ApiError(`PDF export failed (${response.status})`, response.status);
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}
