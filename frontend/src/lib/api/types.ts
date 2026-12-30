export interface ApiErrorEnvelope {
  error: {
    code: string;
    message: string;
    details?: Record<string, unknown>;
  };
}

export interface AuthUser {
  id: string;
  email: string;
  created_at: string;
}

export interface AuthSession {
  access_token: string;
  token_type: 'bearer';
  expires_in: number;
  user: AuthUser;
}

export interface LoginPayload {
  email: string;
  password: string;
}

export interface SignupPayload {
  email: string;
  password: string;
}

export interface LogoutResponse {
  status: 'logged_out';
}

export type DocumentStatus = 'processing' | 'ready' | 'failed';

export interface DocumentItem {
  id: string;
  title: string;
  original_filename: string;
  size_bytes: number;
  page_count: number | null;
  status: DocumentStatus;
  failure_code: string | null;
  failure_message: string | null;
  warning: string | null;
  chunk_count: number;
  index_version: string | null;
  created_at: string;
  updated_at: string;
}

export interface DocumentListResponse {
  items: DocumentItem[];
  total: number;
  limit: number;
  offset: number;
}

export interface DocumentDeleteResponse {
  id: string;
  status: 'deleted';
}

export interface ConversationDocumentSummary {
  id: string;
  title: string;
  status: string;
  page_count: number | null;
  is_deleted: boolean;
}

export interface CitationItem {
  id: string;
  ordinal: number;
  document_id: string | null;
  document_title: string | null;
  source_chunk_id: string | null;
  page_number: number;
  snippet: string | null;
  source_unavailable: boolean;
}

export interface MessageItem {
  id: string;
  conversation_id: string;
  role: 'user' | 'assistant';
  content: string;
  status: string;
  reply_to_id: string | null;
  client_request_id: string | null;
  created_at: string;
  citations: CitationItem[];
}

export interface ConversationSummary {
  id: string;
  title: string;
  documents: ConversationDocumentSummary[];
  message_count: number;
  last_message_preview: string | null;
  created_at: string;
  updated_at: string;
}

export interface ConversationListResponse {
  items: ConversationSummary[];
  total: number;
  limit: number;
  offset: number;
}

export interface ConversationDetail {
  id: string;
  title: string;
  documents: ConversationDocumentSummary[];
  messages: MessageItem[];
  created_at: string;
  updated_at: string;
}

export interface ConversationDeleteResponse {
  id: string;
  status: 'deleted';
}

export interface AskQuestionResponse {
  conversation_id: string;
  conversation_title: string;
  user_message: MessageItem;
  assistant_message: MessageItem;
  deduplicated: boolean;
}

export type QuizDifficulty = 'easy' | 'medium' | 'hard';
export type QuizStatus = 'generating' | 'ready' | 'failed';
export type AttemptStatus = 'in_progress' | 'submitted';

export interface QuizDocumentSummary {
  id: string;
  title: string;
  status: string;
  page_count: number | null;
  is_deleted: boolean;
}

export interface QuizQuestionPublic {
  id: string;
  ordinal: number;
  prompt: string;
  options: string[];
}

export interface QuizAttemptSummary {
  id: string;
  quiz_id: string;
  status: AttemptStatus;
  score: number;
  total: number;
  score_percentage: number;
  started_at: string;
  submitted_at: string | null;
}

export interface QuizSummary {
  id: string;
  title: string;
  difficulty: QuizDifficulty;
  question_count: number;
  status: QuizStatus;
  failure_code: string | null;
  failure_message: string | null;
  documents: QuizDocumentSummary[];
  attempt_count: number;
  latest_score_percentage: number | null;
  best_score_percentage: number | null;
  created_at: string;
  updated_at: string;
}

export interface QuizListResponse {
  items: QuizSummary[];
  total: number;
  limit: number;
  offset: number;
}

export interface QuizDetail {
  id: string;
  title: string;
  difficulty: QuizDifficulty;
  question_count: number;
  status: QuizStatus;
  failure_code: string | null;
  failure_message: string | null;
  documents: QuizDocumentSummary[];
  questions: QuizQuestionPublic[];
  attempts: QuizAttemptSummary[];
  created_at: string;
  updated_at: string;
}

export interface QuizDeleteResponse {
  id: string;
  status: 'deleted';
}

export interface QuizQuestionSource {
  id: string;
  document_id: string | null;
  document_title: string | null;
  source_chunk_id: string | null;
  page_number: number;
  snippet: string | null;
  source_unavailable: boolean;
}

export interface SubmittedAnswerInput {
  question_id: string;
  selected_index: number | null;
}

export interface QuizQuestionResult {
  question_id: string;
  ordinal: number;
  prompt: string;
  options: string[];
  selected_index: number | null;
  correct_index: number;
  is_correct: boolean;
  explanation: string;
  sources: QuizQuestionSource[];
}

export interface QuizAttemptDetail {
  id: string;
  quiz_id: string;
  quiz_title: string;
  difficulty: QuizDifficulty;
  status: AttemptStatus;
  score: number;
  total: number;
  correct_count: number;
  incorrect_count: number;
  unanswered_count: number;
  score_percentage: number;
  started_at: string;
  submitted_at: string | null;
  questions: QuizQuestionPublic[];
  results: QuizQuestionResult[] | null;
  deduplicated: boolean;
}

export interface ProductLimits {
  max_upload_bytes: number;
  max_pdf_pages: number;
  max_documents_per_user: number;
  max_selected_docs: number;
  max_question_chars: number;
  daily_question_limit: number;
  daily_quiz_limit: number;
  max_quiz_questions: number;
}

export interface MilestoneCapabilities {
  auth_enabled: boolean;
  documents_enabled: boolean;
  chat_enabled: boolean;
  quizzes_enabled: boolean;
  ai_enabled: boolean;
}

export interface SystemStatus {
  service: string;
  version: string;
  milestone: string;
  environment: 'development' | 'test' | 'staging' | 'production';
  database: 'ok' | 'unavailable';
  limits: ProductLimits;
  capabilities: MilestoneCapabilities;
}

export interface ReadinessStatus {
  status: 'ready' | 'not_ready';
  checks: {
    database: 'ok' | 'unavailable';
  };
}

export type GenerationStatus = 'idle' | 'generating' | 'ready' | 'failed';
export type FlashcardSourceType = 'manual' | 'ai';
export type ReviewRating = 'again' | 'hard' | 'good' | 'easy';

export interface DeckDocumentSummary {
  id: string;
  title: string;
  status: DocumentStatus;
}

export interface FlashcardItem {
  id: string;
  deck_id: string;
  front_text: string;
  back_text: string;
  source_type: FlashcardSourceType;
  document_id: string | null;
  document_title: string | null;
  page_number: number | null;
  snippet: string | null;
  source_unavailable: boolean;
  ease_factor: number;
  interval_days: number;
  repetitions: number;
  lapses: number;
  due_at: string;
  is_due: boolean;
  last_reviewed_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface DeckSummary {
  id: string;
  title: string;
  generation_status: GenerationStatus;
  generation_failure_code: string | null;
  generation_failure_message: string | null;
  requested_card_count: number;
  card_count: number;
  due_count: number;
  reviewed_count: number;
  documents: DeckDocumentSummary[];
  created_at: string;
  updated_at: string;
}

export interface DeckDetail extends DeckSummary {
  cards: FlashcardItem[];
}

export interface DeckListResponse {
  items: DeckSummary[];
  total: number;
  limit: number;
  offset: number;
}

export interface StudyQueueResponse {
  deck_id: string | null;
  deck_title: string | null;
  due_only: boolean;
  total_due: number;
  total_cards: number;
  cards: FlashcardItem[];
}

export interface FlashcardReviewRecord {
  id: string;
  card_id: string;
  deck_id: string;
  rating: ReviewRating;
  previous_interval_days: number;
  new_interval_days: number;
  previous_ease_factor: number;
  new_ease_factor: number;
  previous_repetitions: number;
  new_repetitions: number;
  next_due_at: string;
  reviewed_at: string;
}

export interface FlashcardReviewSubmitResponse {
  card: FlashcardItem;
  review: FlashcardReviewRecord;
  deduplicated: boolean;
}

export interface DailyReviewActivityPoint {
  date: string;
  reviews: number;
}

export interface FlashcardProgressStats {
  total_decks: number;
  total_cards: number;
  due_today: number;
  reviewed_today: number;
  total_reviews: number;
  upcoming_7_days: number;
  review_activity: DailyReviewActivityPoint[];
}

export interface FlashcardDeleteResponse {
  id: string;
  status: string;
}
