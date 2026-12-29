import { QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AppRoutes } from '@/App';
import { ToastProvider } from '@/components/ui/Toast';
import * as apiClient from '@/lib/api/client';
import type {
  AuthUser,
  DocumentItem,
  QuizAttemptDetail,
  QuizDetail,
  QuizSummary,
  SystemStatus,
} from '@/lib/api/types';
import { AuthProvider } from '@/lib/auth/AuthContext';
import { createAppQueryClient } from '@/lib/queryClient';

const MOCK_USER: AuthUser = {
  id: '00000000-0000-0000-0000-000000000001',
  email: 'student@example.edu',
  created_at: '2026-12-29T10:00:00Z',
};

const MOCK_STATUS: SystemStatus = {
  service: 'StudyMind AI',
  version: '0.5.0',
  milestone: 'M5 Quiz Generation & Scoring',
  environment: 'test',
  database: 'ok',
  limits: {
    max_upload_bytes: 10485760,
    max_pdf_pages: 100,
    max_documents_per_user: 10,
    max_selected_docs: 5,
    max_question_chars: 2000,
    daily_question_limit: 30,
    daily_quiz_limit: 5,
    max_quiz_questions: 30,
  },
  capabilities: {
    auth_enabled: true,
    documents_enabled: true,
    chat_enabled: true,
    quizzes_enabled: true,
    ai_enabled: true,
  },
};

const READY_DOCS: DocumentItem[] = [
  {
    id: 'doc-bio',
    title: 'Cell Biology',
    original_filename: 'cell_biology.pdf',
    size_bytes: 4096,
    page_count: 12,
    status: 'ready',
    failure_code: null,
    failure_message: null,
    warning: null,
    chunk_count: 8,
    index_version: 'dev:d64:v1',
    created_at: '2026-12-29T11:00:00Z',
    updated_at: '2026-12-29T11:00:05Z',
  },
  {
    id: 'doc-chem',
    title: 'Organic Chemistry',
    original_filename: 'ochem.pdf',
    size_bytes: 5120,
    page_count: 20,
    status: 'ready',
    failure_code: null,
    failure_message: null,
    warning: null,
    chunk_count: 10,
    index_version: 'dev:d64:v1',
    created_at: '2026-12-29T11:05:00Z',
    updated_at: '2026-12-29T11:05:05Z',
  },
];

function setupQuizApp(initialRoute: string) {
  apiClient.setAccessToken('jwt-token');

  if (!URL.createObjectURL) {
    URL.createObjectURL = vi.fn(() => 'blob:mock-quiz-pdf');
  } else {
    vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:mock-quiz-pdf');
  }
  if (!URL.revokeObjectURL) {
    URL.revokeObjectURL = vi.fn();
  } else {
    vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {});
  }

  let quizzes: Record<string, QuizDetail> = {};
  let attempts: Record<string, QuizAttemptDetail> = {};

  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = typeof input === 'string' ? input : input.toString();
    const method = (init?.method || 'GET').toUpperCase();

    if (url.includes('/v1/auth/me')) {
      return new Response(JSON.stringify(MOCK_USER), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      });
    }
    if (url.includes('/v1/system/status')) {
      return new Response(JSON.stringify(MOCK_STATUS), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      });
    }
    if (url.includes('/v1/documents/') && url.endsWith('/file')) {
      return new Response(new Blob(['%PDF-1.4\n'], { type: 'application/pdf' }), {
        status: 200,
        headers: { 'content-type': 'application/pdf' },
      });
    }
    if (url.includes('/v1/documents')) {
      return new Response(
        JSON.stringify({ items: READY_DOCS, total: READY_DOCS.length, limit: 100, offset: 0 }),
        { status: 200, headers: { 'content-type': 'application/json' } }
      );
    }

    if (url.includes('/v1/conversations')) {
      return new Response(
        JSON.stringify({ items: [], total: 0, limit: 30, offset: 0 }),
        { status: 200, headers: { 'content-type': 'application/json' } }
      );
    }

    if ((url.endsWith('/v1/quizzes') || url.includes('/v1/quizzes?')) && method === 'POST') {
      const payload = JSON.parse(String(init?.body)) as {
        document_ids: string[];
        difficulty: 'easy' | 'medium' | 'hard';
        question_count: number;
      };
      const docs = READY_DOCS.filter((d) => payload.document_ids.includes(d.id)).map((d) => ({
        id: d.id,
        title: d.title,
        status: d.status,
        page_count: d.page_count,
        is_deleted: false,
      }));
      const detail: QuizDetail = {
        id: 'quiz-1',
        title: 'Cell Biology + 1 more (Hard)',
        difficulty: payload.difficulty,
        question_count: payload.question_count,
        status: 'ready',
        failure_code: null,
        failure_message: null,
        documents: docs,
        questions: [
          {
            id: 'q-1',
            ordinal: 1,
            prompt: 'Where does oxidative phosphorylation occur?',
            options: ['Inner mitochondria', 'Golgi body', 'Ribosome', 'Lysosome'],
          },
          {
            id: 'q-2',
            ordinal: 2,
            prompt: 'What do enzymes lower during a reaction?',
            options: ['Temperature', 'Activation energy', 'Molecular mass', 'Pressure'],
          },
        ],
        attempts: [],
        created_at: '2026-12-29T12:00:00Z',
        updated_at: '2026-12-29T12:00:01Z',
      };
      quizzes[detail.id] = detail;
      return new Response(JSON.stringify(detail), {
        status: 201,
        headers: { 'content-type': 'application/json' },
      });
    }

    if (url.endsWith('/v1/quizzes') || url.includes('/v1/quizzes?')) {
      const items: QuizSummary[] = Object.values(quizzes).map((q) => {
        const sub = q.attempts.filter((a) => a.status === 'submitted');
        const pcts = sub.map((a) => a.score_percentage);
        return {
          id: q.id,
          title: q.title,
          difficulty: q.difficulty,
          question_count: q.question_count,
          status: q.status,
          failure_code: q.failure_code,
          failure_message: q.failure_message,
          documents: q.documents,
          attempt_count: sub.length,
          latest_score_percentage: pcts[0] ?? null,
          best_score_percentage: pcts.length > 0 ? Math.max(...pcts) : null,
          created_at: q.created_at,
          updated_at: q.updated_at,
        };
      });
      return new Response(
        JSON.stringify({ items, total: items.length, limit: 30, offset: 0 }),
        { status: 200, headers: { 'content-type': 'application/json' } }
      );
    }

    if (url.endsWith('/v1/quizzes/quiz-1/attempts/start') && method === 'POST') {
      const quiz = quizzes['quiz-1'];
      if (!quiz) {
        return new Response('{}', { status: 404 });
      }
      const att: QuizAttemptDetail = {
        id: 'attempt-1',
        quiz_id: quiz.id,
        quiz_title: quiz.title,
        difficulty: quiz.difficulty,
        status: 'in_progress',
        score: 0,
        total: quiz.questions.length,
        correct_count: 0,
        incorrect_count: 0,
        unanswered_count: quiz.questions.length,
        score_percentage: 0,
        started_at: '2026-12-29T12:01:00Z',
        submitted_at: null,
        questions: quiz.questions,
        results: null,
        deduplicated: false,
      };
      attempts[att.id] = att;
      return new Response(JSON.stringify(att), {
        status: 201,
        headers: { 'content-type': 'application/json' },
      });
    }

    if (url.endsWith('/v1/quizzes/quiz-1')) {
      if (method === 'DELETE') {
        const next = { ...quizzes };
        delete next['quiz-1'];
        quizzes = next;
        attempts = {};
        return new Response(JSON.stringify({ id: 'quiz-1', status: 'deleted' }), {
          status: 200,
          headers: { 'content-type': 'application/json' },
        });
      }
      const existing = quizzes['quiz-1'];
      if (!existing) return new Response('{}', { status: 404 });
      return new Response(JSON.stringify(existing), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      });
    }

    if (url.endsWith('/v1/quiz-attempts/attempt-1/submit') && method === 'POST') {
      const att = attempts['attempt-1'];
      if (!att) return new Response('{}', { status: 404 });
      const payload = JSON.parse(String(init?.body)) as {
        answers: { question_id: string; selected_index: number | null }[];
      };
      const ansByQ = Object.fromEntries(
        payload.answers.map((a) => [a.question_id, a.selected_index])
      );
      const q1Sel = ansByQ['q-1'] ?? null;
      const q2Sel = ansByQ['q-2'] ?? null;
      const scored: QuizAttemptDetail = {
        ...att,
        status: 'submitted',
        score: (q1Sel === 0 ? 1 : 0) + (q2Sel === 1 ? 1 : 0),
        total: 2,
        correct_count: (q1Sel === 0 ? 1 : 0) + (q2Sel === 1 ? 1 : 0),
        incorrect_count: (q1Sel !== null && q1Sel !== 0 ? 1 : 0) + (q2Sel !== null && q2Sel !== 1 ? 1 : 0),
        unanswered_count: (q1Sel === null ? 1 : 0) + (q2Sel === null ? 1 : 0),
        score_percentage: ((q1Sel === 0 ? 1 : 0) + (q2Sel === 1 ? 1 : 0)) * 50,
        submitted_at: '2026-12-29T12:02:00Z',
        results: [
          {
            question_id: 'q-1',
            ordinal: 1,
            prompt: 'Where does oxidative phosphorylation occur?',
            options: ['Inner mitochondria', 'Golgi body', 'Ribosome', 'Lysosome'],
            selected_index: q1Sel,
            correct_index: 0,
            is_correct: q1Sel === 0,
            explanation: 'Mitochondria inner cristae synthesize ATP via oxidative phosphorylation.',
            sources: [
              {
                id: 'src-1',
                document_id: 'doc-bio',
                document_title: 'Cell Biology',
                source_chunk_id: 'c-1',
                page_number: 5,
                snippet: 'Oxidative phosphorylation runs on mitochondrial cristae.',
                source_unavailable: false,
              },
            ],
          },
          {
            question_id: 'q-2',
            ordinal: 2,
            prompt: 'What do enzymes lower during a reaction?',
            options: ['Temperature', 'Activation energy', 'Molecular mass', 'Pressure'],
            selected_index: q2Sel,
            correct_index: 1,
            is_correct: q2Sel === 1,
            explanation: 'Catalytic enzymes lower the activation energy barrier.',
            sources: [
              {
                id: 'src-2',
                document_id: 'doc-chem',
                document_title: 'Organic Chemistry',
                source_chunk_id: 'c-2',
                page_number: 2,
                snippet: 'Enzymes decrease activation energy.',
                source_unavailable: false,
              },
            ],
          },
        ],
      };
      attempts['attempt-1'] = scored;
      return new Response(JSON.stringify(scored), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      });
    }

    if (url.endsWith('/v1/quiz-attempts/attempt-1')) {
      const att = attempts['attempt-1'];
      if (!att) return new Response('{}', { status: 404 });
      return new Response(JSON.stringify(att), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      });
    }

    return new Response('{}', { status: 404 });
  });

  const queryClient = createAppQueryClient({ retry: false });
  return render(
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <AuthProvider>
          <MemoryRouter initialEntries={[initialRoute]}>
            <AppRoutes />
          </MemoryRouter>
        </AuthProvider>
      </ToastProvider>
    </QueryClientProvider>
  );
}

describe('M5 Multi-PDF Quiz Generation, Attempt Runner, Scoring & History', () => {
  afterEach(() => {
    apiClient.setAccessToken(null);
    vi.restoreAllMocks();
  });

  it('creates multi-PDF hard quiz, runs attempt navigation without keys, submits for score/explanations/PDF citation, and deletes quiz', async () => {
    const user = userEvent.setup();
    setupQuizApp('/quizzes');

    // Select Hard difficulty, 2 questions, and 2 Ready PDFs
    await user.click(await screen.findByRole('radio', { name: /Hard/i }));
    const countInput = screen.getByLabelText(/Question Count/i);
    await user.clear(countInput);
    await user.type(countInput, '2');

    await user.click(screen.getByRole('checkbox', { name: /Cell Biology/i }));
    await user.click(screen.getByRole('checkbox', { name: /Organic Chemistry/i }));
    expect(screen.getByText(/Selected Documents \(2 \/ 5\)/i)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Generate Quiz' }));

    // Detail view -> Start Quiz Attempt
    await user.click(await screen.findByRole('button', { name: 'Start Quiz Attempt' }));

    // Active runner: Question 1 of 2; NO answer key or explanation leaked yet
    expect(await screen.findByText('Question 1 of 2')).toBeInTheDocument();
    expect(screen.queryByText(/Correct Answer/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Mitochondria inner cristae/i)).not.toBeInTheDocument();

    await user.click(screen.getByRole('radio', { name: /A\. Inner mitochondria/i }));
    await user.click(screen.getByRole('button', { name: /Next/i }));

    // Question 2 of 2 (leave intentionally wrong to verify 50% scoring or select correct for 100%)
    expect(screen.getByText('Question 2 of 2')).toBeInTheDocument();
    await user.click(screen.getByRole('radio', { name: /B\. Activation energy/i }));

    // Open confirmation dialog and submit
    await user.click(screen.getByRole('button', { name: 'Submit Quiz' }));
    expect(screen.getByRole('dialog', { name: 'Submit quiz for scoring?' })).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /Confirm & Submit/i }));

    // Results screen: 100% score, explanation, and source citation PDF opens at page 2
    expect(await screen.findByText('100%')).toBeInTheDocument();
    expect(
      screen.getByText(/Mitochondria inner cristae synthesize ATP/i)
    ).toBeInTheDocument();

    const chemSourceBtn = screen.getByRole('button', { name: /Organic Chemistry.*p\. 2/i });
    await user.click(chemSourceBtn);
    const pdfIframes = await screen.findAllByTitle('Organic Chemistry - Page 2');
    expect(pdfIframes[0]).toHaveAttribute('src', 'blob:mock-quiz-pdf#page=2');

    // Back to Quiz Center via sidebar and delete quiz cleanly
    await user.click(screen.getByRole('link', { name: 'Quiz Center' }));
    await user.click(await screen.findByRole('button', { name: /Delete quiz Cell Biology/i }));
    expect(screen.getByRole('dialog', { name: 'Delete quiz?' })).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Delete permanently' }));
    expect(await screen.findByText(/No quizzes generated yet/i)).toBeInTheDocument();
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:mock-quiz-pdf');
  });
});
