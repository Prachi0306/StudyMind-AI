export interface ApiErrorEnvelope {
  error: {
    code: string;
    message: string;
    details?: Record<string, unknown>;
  };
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
