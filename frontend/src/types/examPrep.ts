export type ExamQuestionType =
  | "important"
  | "2_mark"
  | "5_mark"
  | "10_mark"
  | "mcq"
  | "viva"
  | "revision_notes";

export interface ExamPrepStatusResponse {
  ai_configured: boolean;
  ai_provider: string;
  ai_model: string;
  embeddings_configured: boolean;
  telugu_pdf_font_available: boolean;
  supported_extensions: string[];
  max_upload_size_mb: number;
  missing_env_vars: string[];
}

export interface ExamTopicItem {
  id?: string | null;
  unit_number: number;
  unit_title: string;
  topic_name: string;
  page_start?: number | null;
  page_end?: number | null;
  importance_hint: string;
  is_user_edited?: boolean;
}

export interface ExamMaterialResponse {
  id: string;
  document_id: string;
  title: string;
  degree: string;
  branch: string | null;
  semester: string | null;
  subject_name: string | null;
  subject_code: string | null;
  exam_type: string;
  page_count: number | null;
  status: string;
  error_message: string | null;
  analysis_summary: string | null;
  detected_topics: string[];
  outline: Array<{
    unit_number: number;
    unit_title: string;
    page_start: number | null;
    page_end: number | null;
    topics: string[];
  }>;
  definitions: Array<{ term: string; text: string; page: number | null; unit_number: number }>;
  formulas: Array<{ expression: string; page: number | null; unit_number: number }>;
  examples: Array<{ text: string; page: number | null; unit_number: number }>;
  tables_diagrams: Array<{
    kind: string;
    label: string;
    caption: string;
    page: number | null;
    unit_number: number;
  }>;
  indexed_chunks: number;
  created_at: string;
  updated_at: string;
}

export interface ExamMaterialDetailResponse extends ExamMaterialResponse {
  topics: ExamTopicItem[];
}

export interface ExamQuestionResponse {
  id: string;
  bank_id: string;
  material_id: string;
  question_type: string;
  unit_number: number | null;
  topic_name: string | null;
  question_text: string;
  answer_english: string | null;
  answer_telugu: string | null;
  additional_info: string | null;
  options: string[] | null;
  correct_option: string | null;
  explanation_english: string | null;
  explanation_telugu: string | null;
  difficulty: string;
  priority: string;
  marks: number;
  source_document_name: string | null;
  source_page_number: number | null;
  source_section: string | null;
  is_completed: boolean;
  is_bookmarked: boolean;
}

export interface ExamQuestionBankSummaryResponse {
  id: string;
  material_id: string;
  title: string;
  unit_number: number | null;
  unit_title: string | null;
  question_type: string;
  language_preference: string;
  exam_type: string;
  model_name: string | null;
  question_count: number;
  created_at: string;
}

export interface ExamQuestionBankDetailResponse extends ExamQuestionBankSummaryResponse {
  disclaimer: string;
  insufficient_evidence: boolean;
  questions: ExamQuestionResponse[];
}

export interface BookmarkItemResponse {
  id: string;
  question_id: string;
  note: string | null;
  created_at: string;
  question: ExamQuestionResponse;
}

export interface MockTestQuestion {
  id: string;
  question_type: string;
  unit_number: number | null;
  topic_name: string | null;
  question_text: string;
  options?: string[] | null;
  difficulty: string;
  marks: number;
  source_document_name?: string | null;
  source_page_number?: number | null;
  source_section?: string | null;
}

export interface MockTestResponse {
  id: string;
  material_id: string;
  title: string;
  difficulty: string;
  total_marks: number;
  question_count: number;
  question_types: string[];
  questions: MockTestQuestion[];
  language_preference: string;
  created_at: string;
}

export interface MockTestAttemptResponse {
  id: string;
  test_id: string;
  objective_score: number;
  descriptive_score: number;
  total_score: number;
  max_score: number;
  percentage: number;
  weak_topics: string[];
  evaluations: Array<{
    question_id: string;
    question_type: string;
    question_text: string;
    topic_name: string;
    student_answer: string | null;
    correct_option?: string | null;
    is_correct: boolean;
    score: number;
    max_score: number;
    ai_graded: boolean;
    feedback: string;
    model_answer_english?: string | null;
    model_answer_telugu?: string | null;
    source_document_name?: string | null;
    source_page_number?: number | null;
  }>;
  disclaimer: string;
  submitted_at: string;
}

export interface ExamProgressSummaryResponse {
  total_materials: number;
  total_question_banks: number;
  total_questions: number;
  completed_questions: number;
  bookmarked_questions: number;
  total_mock_attempts: number;
  average_score_percent: number | null;
  units: Array<{
    material_id: string;
    material_title: string;
    unit_number: number;
    questions_total: number;
    questions_completed: number;
    completion_percent: number;
    attempts_count: number;
    best_score_percent: number | null;
    last_studied_at: string | null;
  }>;
}
