export interface HealthResponse {
  status: string;
  app_name: string;
  version: string;
  environment: string;
  timestamp: string;
}

export interface ReadinessResponse {
  status: "ready" | "degraded" | string;
  app_name: string;
  version: string;
  environment: string;
  database: "connected" | "unavailable" | string;
  configured_providers: Record<string, boolean>;
  missing_credentials: string[];
  timestamp: string;
}

export interface ApiErrorPayload {
  error: {
    code: string;
    message: string;
    request_id: string | null;
    details: Record<string, unknown>;
  };
}

export interface AuthStatusResponse {
  supabase_auth_configured: boolean;
  jwt_secret_configured: boolean;
  jwks_configured: boolean;
  audience: string;
}

export interface UserProfileResponse {
  id: string;
  email: string | null;
  full_name: string | null;
  preferred_language: "both" | "en" | "te";
  theme_mode: "light" | "dark" | "system";
  avatar_url: string | null;
  created_at: string;
  updated_at: string;
}

export interface UserProfileUpdate {
  full_name?: string;
  preferred_language?: "both" | "en" | "te";
  theme_mode?: "light" | "dark" | "system";
}

export interface ChatStatusResponse {
  configured: boolean;
  provider: string;
  model: string;
  available_providers: Record<string, boolean>;
  missing_env_vars: string[];
}

export interface MessageResponse {
  id: string;
  conversation_id: string;
  role: "user" | "assistant" | "system";
  content: string;
  sections_json: {
    english?: string;
    telugu?: string;
    additional?: string;
  } | null;
  citations_json: Array<Record<string, unknown>> | null;
  model_name: string | null;
  tokens_used: number | null;
  created_at: string;
}

export interface ConversationResponse {
  id: string;
  title: string;
  domain: string;
  language_preference: "both" | "en" | "te";
  is_archived: boolean;
  created_at: string;
  updated_at: string;
}

export interface ConversationDetailResponse extends ConversationResponse {
  messages: MessageResponse[];
}

export interface ChatRequest {
  message: string;
  conversation_id?: string | null;
  language_preference: "both" | "en" | "te";
  domain?: string | null;
}

export interface ChatResponse {
  conversation_id: string;
  conversation_title: string;
  user_message: MessageResponse;
  assistant_message: MessageResponse;
  detected_language: string;
  detected_domain: string;
  provider: string;
  model: string;
  latency_ms: number;
}

export interface ResearchStatusResponse {
  configured: boolean;
  provider: string;
  missing_env_vars: string[];
  env_var_name?: string;
  key_present?: boolean;
  provider_supported?: boolean;
  legacy_alias_detected?: string[];
  diagnostic?: string | null;
}

export interface SearchSourceItem {
  index: number;
  title: string;
  url: string;
  snippet: string;
  source: string;
  domain: string;
  quality_level: "High" | "Medium" | "Low";
  quality_category: string;
  quality_reason: string;
  source_type?: string;
  is_primary?: boolean;
  is_independent?: boolean;
  relevance_score?: number;
  is_outdated?: boolean;
  author_detected?: string | null;
  quality_factors?: string[];
  published_at: string | null;
}

export interface ResearchSearchRequest {
  query: string;
  max_results?: number;
  language_preference: "both" | "en" | "te";
  synthesize?: boolean;
}

export interface ResearchSearchResponse {
  query: string;
  provider: string;
  retrieved_at: string;
  synthesis_available: boolean;
  synthesis_note: string | null;
  evidence_sufficient: boolean;
  evidence_warning: string | null;
  unsupported_statistics: string[];
  quality_disclaimer: string;
  sections: {
    english?: string;
    telugu?: string;
    additional?: string;
  };
  sources: SearchSourceItem[];
  model_name: string | null;
  queries_executed?: string[];
  fallback_triggered?: boolean;
  current_events_mode?: boolean;
  evidence_breakdown?: Record<string, number>;
  conflicting_evidence?: string[];
  outdated_warning?: string | null;
}

export interface WeatherStatusResponse {
  configured: boolean;
  provider: string;
  units: "metric" | "imperial";
  supported_features: string[];
  missing_env_vars: string[];
}

export interface CurrentWeatherResponse {
  city: string;
  country: string | null;
  coordinates: { lat: number; lon: number } | null;
  temperature: number;
  feels_like: number | null;
  humidity: number | null;
  pressure: number | null;
  wind_speed: number | null;
  weather_condition: string;
  description: string;
  observation_timestamp: string;
  units: "metric" | "imperial";
  provider: string;
  timezone?: string | null;
  timezone_offset_seconds?: number | null;
}

export interface ForecastItemResponse {
  timestamp: string;
  temperature: number;
  feels_like: number | null;
  humidity: number | null;
  wind_speed: number | null;
  condition: string;
  description: string;
  precipitation_probability: number | null;
}

export interface DailyForecastItemResponse {
  date: string;
  temperature_max: number;
  temperature_min: number;
  precipitation_probability_max: number | null;
  wind_speed_max: number | null;
  condition: string;
  description: string;
}

export interface WeatherForecastResponse {
  city: string;
  country: string | null;
  coordinates: { lat: number; lon: number } | null;
  timezone_offset_seconds: number | null;
  timezone: string | null;
  units: "metric" | "imperial";
  provider: string;
  forecast_interval: string;
  forecast_horizon: string;
  items: ForecastItemResponse[];
  daily_items: DailyForecastItemResponse[];
}

export interface AgricultureStatusResponse {
  ai_configured: boolean;
  research_configured: boolean;
  weather_configured: boolean;
  missing_env_vars: string[];
  search_provider?: string | null;
  search_diagnostic?: string | null;
}

export interface AgricultureAskRequest {
  question: string;
  language: "both" | "en" | "te";
  crop?: string | null;
  location?: string | null;
  soil_type?: string | null;
  growth_stage?: string | null;
}

export interface AgricultureSourceItem {
  index: number;
  title: string;
  url: string;
  snippet: string;
  source: string;
  domain?: string;
  source_tier?: string;
  quality_level?: "High" | "Medium" | "Low";
  relevance_score?: number;
  crop_matched?: boolean;
  stage_matched?: boolean;
  soil_matched?: boolean;
  region_matched?: boolean;
  relevance_factors?: string[];
  supports_claims?: number[];
  published_at: string | null;
  region_level?: string;
  region_label?: string;
  region_group?: "telangana" | "andhra_pradesh" | "other_state" | "national" | "international" | "secondary" | "unverified" | string;
  region_rank?: number;
  is_telangana_specific?: boolean;
  region_note?: string | null;
}

export interface AgricultureRejectedSourceItem {
  title: string;
  url: string;
  domain: string;
  source_tier: string;
  rejection_reason: string;
}

export interface AgricultureClaimVerificationItem {
  index: number;
  claim: string;
  status: "Supported" | "Partially Supported" | "Unsupported" | "Conflicting";
  cited_indices: number[];
  reason: string;
  quantities_checked: string[];
  supporting_source_title?: string | null;
  supporting_source_url?: string | null;
  supporting_passage?: string | null;
  crop?: string | null;
  growth_stage?: string | null;
  region_label?: string | null;
  region_group?: string | null;
}

export interface AgricultureAskResponse {
  question: string;
  detected_language: string;
  high_risk_detected: boolean;
  high_risk_warning: string | null;
  disclaimer: string;
  ai_available: boolean;
  sections: {
    english?: string;
    telugu?: string;
    additional?: string;
  };
  sources: AgricultureSourceItem[];
  rejected_sources?: AgricultureRejectedSourceItem[];
  claim_verifications?: AgricultureClaimVerificationItem[];
  total_claims_detected?: number;
  verified_claims_count?: number;
  unverified_claims_count?: number;
  verification_incomplete?: boolean;
  incomplete_reason?: string | null;
  bilingual_warnings?: string[];
  invalid_citations?: string[];
  telugu_verification_notice?: string | null;
  weather_context: CurrentWeatherResponse | null;
  weather_stale?: boolean;
  weather_freshness_status?: "fresh" | "stale" | "uncertain";
  weather_observation_utc?: string | null;
  weather_observation_ist?: string | null;
  weather_freshness_note?: string | null;
  rainfall_forecast_summary?: string | null;
  irrigation_detected?: boolean;
  missing_field_info?: string[];
  missing_weather_info?: string[];
  missing_crop_info?: string[];
  missing_soil_irrigation_info?: string[];
  missing_info_telugu?: string[];
  local_evidence_available?: boolean;
  local_evidence_notice?: string | null;
  unavailable_integrations: string[];
  model_name: string | null;
}

export interface CodeStatusResponse {
  configured: boolean;
  supported_languages: string[];
  limits: {
    max_code_bytes: number;
    timeout_seconds: number;
    max_memory_mb: number;
    max_output_bytes: number;
  };
  missing_env_vars: string[];
}

export interface CodeValidateResponse {
  valid: boolean;
  language: string;
  error_message: string | null;
  error_line: number | null;
  error_column: number | null;
}

export interface CodeExecuteResponse {
  execution_id: string;
  status: string;
  stdout: string;
  stderr: string;
  exit_code: number | null;
  execution_time_ms: number;
  language: string;
  truncated: boolean;
}

export interface CodeConvertRequest {
  source_language: string;
  target_language: string;
  code: string;
  language_preference?: "en" | "te";
}

export interface CodeConvertResponse {
  source_language: string;
  target_language: string;
  converted_code: string;
  notes: string[];
  warnings: string[];
}

export type ChartType = "bar" | "line" | "pie" | "histogram" | "scatter" | "heatmap";

export interface AnalyticsStatusResponse {
  supported_extensions: string[];
  max_upload_size_mb: number;
  max_rows: number;
  max_columns: number;
  ai_configured: boolean;
}

export interface DatasetItemResponse {
  id: string;
  filename: string;
  extension: string;
  size_bytes: number;
  status: string;
  created_at: string;
}

export interface DatasetColumnMeta {
  name: string;
  dtype: string;
  kind: "numeric" | "categorical" | "datetime" | "boolean";
  non_null_count: number;
  null_count: number;
  null_percent: number;
  unique_count: number;
}

export interface DescriptiveStatRow {
  column: string;
  count: number;
  mean: number | null;
  std: number | null;
  min: number | null;
  q25: number | null;
  median: number | null;
  q75: number | null;
  max: number | null;
}

export interface CategoricalDistribution {
  column: string;
  total_non_null: number;
  unique_count: number;
  values: Array<{ label: string; count: number; percent: number }>;
}

export interface CorrelationMatrix {
  columns: string[];
  matrix: Array<Array<number | null>>;
}

export interface DatasetAnalysisResponse {
  dataset: DatasetItemResponse;
  row_count: number;
  column_count: number;
  preview: Array<Record<string, string | number | boolean | null>>;
  columns: DatasetColumnMeta[];
  descriptive_stats: DescriptiveStatRow[];
  missing_values: {
    total_cells: number;
    total_missing: number;
    missing_percent: number;
    columns: Array<{ name: string; missing_count: number; missing_percent: number }>;
  };
  duplicates: {
    duplicate_row_count: number;
    duplicate_percent: number;
  };
  correlations: CorrelationMatrix;
  categorical_distributions: CategoricalDistribution[];
}

export interface ChartDataResponse {
  chart_type: ChartType;
  x_column: string | null;
  y_column: string | null;
  series: Array<Record<string, string | number | null>>;
  heatmap: CorrelationMatrix | null;
}

export interface DatasetInsightsResponse {
  dataset_id: string;
  ai_available: boolean;
  note: string | null;
  sections: {
    english?: string;
    telugu?: string;
    additional?: string;
  };
  model_name: string | null;
}

export interface StudyStatusResponse {
  configured: boolean;
  provider: string;
  model: string;
  missing_env_vars: string[];
  btech_formats: string[];
  mba_formats: string[];
}

export interface StudyGenerateRequest {
  track: "btech" | "mba";
  output_format: string;
  topic: string;
  subject?: string | null;
  semester_or_year?: string | null;
  language_preference: "both" | "en" | "te";
}

export interface StudyGenerateResponse {
  track: "btech" | "mba";
  output_format: string;
  topic: string;
  subject: string | null;
  semester_or_year: string | null;
  language_preference: "both" | "en" | "te";
  detected_language: string;
  sections: {
    english?: string;
    telugu?: string;
    additional?: string;
  };
  plain_text: string;
  provider: string;
  model: string;
  tokens_used: number | null;
  latency_ms: number;
}

export interface DocumentStatusConfigResponse {
  ai_configured: boolean;
  ai_provider: string;
  ai_model: string;
  embeddings_configured: boolean;
  embedding_provider: string;
  embedding_model: string;
  embedding_dimensions: number;
  supported_extensions: string[];
  max_upload_size_mb: number;
  chunk_size: number | null;
  chunk_overlap: number | null;
  top_k: number | null;
  min_similarity: number | null;
  missing_env_vars: string[];
}

export interface DocumentItemResponse {
  id: string;
  filename: string;
  extension: string;
  mime_type: string;
  size_bytes: number;
  page_count: number | null;
  chunk_count: number;
  status: "pending" | "processing" | "ready" | "failed";
  status_label: "Uploaded" | "Processing" | "Ready" | "Failed" | string;
  error_message: string | null;
  created_at: string;
  updated_at: string;
}

export interface DocumentChunkPreview {
  chunk_index: number;
  page_number: number | null;
  token_count: number | null;
  content: string;
}

export interface DocumentDetailResponse extends DocumentItemResponse {
  preview_chunks: DocumentChunkPreview[];
}

export interface DocumentChatRequest {
  question: string;
  document_ids?: string[] | null;
  language_preference: "both" | "en" | "te";
  top_k?: number | null;
}

export interface DocumentCitationResponse {
  index: number;
  document_id: string;
  document_name: string;
  page_number: number | null;
  chunk_index: number;
  similarity: number;
  snippet: string;
  row_references?: string[];
  sheet_name?: string | null;
}

export interface ComputedStatResponse {
  column: string;
  count: number;
  min_value: number;
  min_row_number: number;
  min_source_index: number;
  min_row_detail: string;
  max_value: number;
  max_row_number: number;
  max_source_index: number;
  max_row_detail: string;
  total_sum: number;
  average: number;
  median?: number | null;
  std_dev?: number | null;
  scope_note: string;
  partial_warning: boolean;
  source_document_id?: string | null;
  source_document_name?: string | null;
  sheet_name?: string | null;
  unique_source_rows?: number;
  retrieved_row_occurrences?: number;
}

export interface RelationshipStatResponse {
  x_column: string;
  y_column: string;
  n_observations: number;
  skipped_rows: number;
  correlation_defined: boolean;
  pearson_r: number | null;
  strength_label: string;
  slope: number | null;
  intercept: number | null;
  r_squared: number | null;
  regression_equation: string | null;
  interpretation_en: string;
  interpretation_te: string;
  causation_note_en: string;
  causation_note_te: string;
  source_documents: string[];
  source_document_id?: string | null;
  sheet_name?: string | null;
  row_references: string[];
  retrieved_row_occurrences?: number;
  unique_source_rows?: number;
  scope_note: string;
  partial_warning: boolean;
  multiple_documents_note?: string | null;
}

export interface DocumentChatResponse {
  question: string;
  detected_language: string;
  found_in_documents: boolean;
  sections: {
    english?: string;
    telugu?: string;
    additional?: string;
  };
  plain_text: string;
  citations: DocumentCitationResponse[];
  provider: string | null;
  model: string | null;
  tokens_used: number | null;
  latency_ms: number;
  prompt_injection_flagged: boolean;
  computed_stats?: ComputedStatResponse[];
  statistical_insights?: RelationshipStatResponse[];
  statistical_error?: string | null;
  multiple_documents_note?: string | null;
}

export type VisionMode = "describe" | "ocr" | "study_notes" | "analyze";

export interface VisionStatusResponse {
  configured: boolean;
  provider: string;
  model: string;
  supported_extensions: string[];
  supported_modes: VisionMode[];
  max_image_size_mb: number;
  missing_env_vars: string[];
}

export interface VisionAnalyzeResponse {
  mode: VisionMode;
  language_preference: "both" | "en" | "te";
  mime_type: string;
  size_bytes: number;
  prompt: string;
  sections: {
    english?: string | null;
    telugu?: string | null;
    additional?: string | null;
  };
  plain_text: string;
  provider: string;
  model: string;
  tokens_used: number | null;
  latency_ms: number;
}

export type VoiceMode = "respond" | "transcribe";

export interface VoiceStatusResponse {
  configured: boolean;
  provider: string;
  model: string;
  supported_extensions: string[];
  supported_modes: VoiceMode[];
  max_audio_size_mb: number;
  missing_env_vars: string[];
}

export interface VoiceProcessResponse {
  mode: VoiceMode;
  language_preference: "both" | "en" | "te";
  mime_type: string;
  size_bytes: number;
  transcript: string;
  sections: {
    english?: string | null;
    telugu?: string | null;
    additional?: string | null;
  };
  plain_text: string;
  provider: string;
  model: string;
  tokens_used: number | null;
  latency_ms: number;
}

export type AstrologyMode = "daily_horoscope" | "birth_chart" | "compatibility" | "ask";

export interface ZodiacSignInfo {
  id: string;
  english: string;
  vedic: string;
  telugu: string;
}

export interface AstrologyStatusResponse {
  configured: boolean;
  provider: string;
  model: string;
  supported_modes: AstrologyMode[];
  zodiac_signs: ZodiacSignInfo[];
  missing_env_vars: string[];
}

export interface AstrologyReadingRequest {
  mode: AstrologyMode;
  language_preference: "both" | "en" | "te";
  sign?: string | null;
  partner_sign?: string | null;
  name?: string | null;
  birth_date?: string | null;
  birth_time?: string | null;
  birth_place?: string | null;
  question?: string | null;
}

export interface AstrologyReadingResponse {
  mode: AstrologyMode;
  language_preference: "both" | "en" | "te";
  subject_label: string;
  disclaimer: string;
  sections: {
    english?: string | null;
    telugu?: string | null;
    additional?: string | null;
  };
  plain_text: string;
  provider: string;
  model: string;
  tokens_used: number | null;
  latency_ms: number;
}
