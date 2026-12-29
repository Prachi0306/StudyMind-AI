import {
  AlertTriangle,
  ArrowLeft,
  BookOpen,
  BookOpenCheck,
  Check,
  Clock,
  FileText,
  Loader2,
  Play,
  Sparkles,
  Trash2,
} from 'lucide-react';
import { useState, type FormEvent } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/Card';
import { Dialog } from '@/components/ui/Dialog';
import { EmptyState } from '@/components/ui/EmptyState';
import { ErrorState } from '@/components/ui/ErrorState';
import { Input } from '@/components/ui/Input';
import { Label } from '@/components/ui/Label';
import { LoadingState } from '@/components/ui/LoadingState';
import { PageHeader } from '@/components/ui/PageHeader';
import { useToast } from '@/components/ui/useToast';
import { ApiClientError } from '@/lib/api/client';
import { useDocumentsQuery } from '@/lib/api/documents';
import {
  useCreateQuizMutation,
  useDeleteQuizMutation,
  useQuizDetailQuery,
  useQuizzesQuery,
  useStartAttemptMutation,
} from '@/lib/api/quizzes';
import { useSystemStatus } from '@/lib/api/system';
import type { QuizDifficulty, QuizStatus, QuizSummary } from '@/lib/api/types';
import { cn } from '@/lib/cn';

const DIFFICULTIES: { id: QuizDifficulty; label: string; summary: string }[] = [
  { id: 'easy', label: 'Easy', summary: 'Recall & core definitions' },
  { id: 'medium', label: 'Medium', summary: 'Conceptual explanations' },
  { id: 'hard', label: 'Hard', summary: 'Cross-passage synthesis' },
];

function formatDateShort(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleDateString(undefined, {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  });
}

function difficultyBadge(difficulty: QuizDifficulty) {
  const labels: Record<QuizDifficulty, string> = {
    easy: 'Easy',
    medium: 'Medium',
    hard: 'Hard',
  };
  return (
    <Badge
      variant={
        difficulty === 'easy'
          ? 'success'
          : difficulty === 'medium'
            ? 'brand'
            : 'warning'
      }
    >
      {labels[difficulty]}
    </Badge>
  );
}

function statusBadge(status: QuizStatus) {
  if (status === 'ready') {
    return <Badge variant="success">Ready</Badge>;
  }
  if (status === 'generating') {
    return (
      <Badge variant="warning">
        <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />
        Generating
      </Badge>
    );
  }
  return <Badge variant="danger">Failed</Badge>;
}

export function QuizCenterPage() {
  const { id: routeQuizId } = useParams<{ id?: string }>();
  const navigate = useNavigate();
  const { pushToast } = useToast();

  const { data: systemData, isLoading, isError, error, refetch, isWakingUp } =
    useSystemStatus();
  const readyDocsQuery = useDocumentsQuery({ status: 'ready', limit: 100 });
  const quizzesQuery = useQuizzesQuery({ limit: 30 });
  const quizDetailQuery = useQuizDetailQuery(routeQuizId);

  const createQuizMutation = useCreateQuizMutation();
  const deleteQuizMutation = useDeleteQuizMutation();
  const startAttemptMutation = useStartAttemptMutation();

  const [difficulty, setDifficulty] = useState<QuizDifficulty>('medium');
  const [questionCount, setQuestionCount] = useState(5);
  const [customTitle, setCustomTitle] = useState('');
  const [selectedDocIds, setSelectedDocIds] = useState<string[]>([]);
  const [formError, setFormError] = useState<string | null>(null);
  const [deletingQuiz, setDeletingQuiz] = useState<QuizSummary | null>(null);

  const maxQuestions = systemData?.limits.max_quiz_questions ?? 30;
  const maxSelectedDocs = systemData?.limits.max_selected_docs ?? 5;
  const dailyQuizLimit = systemData?.limits.daily_quiz_limit ?? 5;
  const readyDocs = readyDocsQuery.data?.items ?? [];

  const toggleDoc = (docId: string) => {
    setFormError(null);
    setSelectedDocIds((prev) => {
      if (prev.includes(docId)) {
        return prev.filter((item) => item !== docId);
      }
      if (prev.length >= maxSelectedDocs) {
        pushToast({
          title: `Maximum ${maxSelectedDocs} PDFs allowed`,
          description: `Select up to ${maxSelectedDocs} Ready PDFs per quiz.`,
          tone: 'error',
        });
        return prev;
      }
      return [...prev, docId];
    });
  };

  const handleGenerateQuiz = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setFormError(null);

    if (selectedDocIds.length === 0) {
      setFormError('Select at least one Ready PDF to generate a quiz.');
      return;
    }

    const clientReqId =
      typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
        ? crypto.randomUUID()
        : `quiz-${Date.now()}`;

    try {
      const created = await createQuizMutation.mutateAsync({
        document_ids: selectedDocIds,
        difficulty,
        question_count: Math.min(maxQuestions, Math.max(1, questionCount)),
        title: customTitle.trim() || undefined,
        client_request_id: clientReqId,
      });
      setCustomTitle('');
      pushToast({
        title: 'Quiz generation queued',
        description: `Generating ${created.question_count} ${created.difficulty} questions from your selected PDFs.`,
        tone: 'success',
      });
      navigate(`/quizzes/${created.id}`);
    } catch (err) {
      const msg =
        err instanceof ApiClientError
          ? err.message
          : 'Unable to start quiz generation.';
      setFormError(msg);
      pushToast({ title: 'Quiz generation failed', description: msg, tone: 'error' });
    }
  };

  const handleStartAttempt = async (quizId: string) => {
    try {
      const attempt = await startAttemptMutation.mutateAsync(quizId);
      navigate(`/attempts/${attempt.id}`);
    } catch (err) {
      pushToast({
        title: 'Could not start quiz',
        description:
          err instanceof ApiClientError ? err.message : 'Please try again shortly.',
        tone: 'error',
      });
    }
  };

  const confirmDeleteQuiz = async () => {
    if (!deletingQuiz) return;
    const deletedId = deletingQuiz.id;
    try {
      await deleteQuizMutation.mutateAsync(deletedId);
      pushToast({
        title: 'Quiz deleted',
        description: `"${deletingQuiz.title}" and its attempts were deleted. Source PDFs remain intact.`,
        tone: 'success',
      });
      setDeletingQuiz(null);
      if (routeQuizId === deletedId) {
        navigate('/quizzes', { replace: true });
      }
    } catch (err) {
      pushToast({
        title: 'Delete failed',
        description:
          err instanceof ApiClientError ? err.message : 'Unable to delete quiz.',
        tone: 'error',
      });
    }
  };

  // Dedicated Quiz Detail & Attempts View when /quizzes/:id is active
  if (routeQuizId) {
    const detail = quizDetailQuery.data;
    return (
      <div className="space-y-6">
        <PageHeader
          title={detail?.title ?? 'Quiz Overview'}
          description="Start a new timed-free attempt or review previous scored attempts."
          badge={
            detail ? (
              <div className="flex items-center gap-1.5">
                {difficultyBadge(detail.difficulty)}
                {statusBadge(detail.status)}
              </div>
            ) : undefined
          }
          actions={
            <Link to="/quizzes">
              <Button variant="outline" size="sm">
                <ArrowLeft className="h-4 w-4" aria-hidden="true" />
                Back to Quiz Center
              </Button>
            </Link>
          }
        />

        {quizDetailQuery.isLoading ? (
          <LoadingState label="Loading quiz details..." />
        ) : quizDetailQuery.isError ? (
          <ErrorState
            title="Could not open quiz"
            message={
              quizDetailQuery.error instanceof Error
                ? quizDetailQuery.error.message
                : 'This quiz may have been deleted.'
            }
            onRetry={() => void quizDetailQuery.refetch()}
          />
        ) : detail ? (
          <div className="grid gap-6 lg:grid-cols-5">
            <Card className="lg:col-span-2">
              <CardHeader>
                <CardTitle>Quiz Configuration</CardTitle>
                <CardDescription>
                  {detail.question_count} MCQ question
                  {detail.question_count === 1 ? '' : 's'} grounded in your PDFs.
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-4">
                <div className="space-y-1.5">
                  <p className="text-xs font-medium text-ink-secondary">
                    Source Documents
                  </p>
                  <div className="flex flex-wrap gap-1.5">
                    {detail.documents.map((doc) => (
                      <Badge
                        key={doc.id}
                        variant={doc.is_deleted ? 'warning' : 'neutral'}
                      >
                        <FileText className="h-3 w-3" aria-hidden="true" />
                        {doc.title}
                        {doc.is_deleted ? ' (deleted)' : ''}
                      </Badge>
                    ))}
                  </div>
                </div>

                {detail.status === 'generating' ? (
                  <div className="flex items-center gap-3 rounded-xl border border-amber-200 bg-amber-50/70 p-3.5 text-xs text-amber-900">
                    <Loader2 className="h-4 w-4 shrink-0 animate-spin" aria-hidden="true" />
                    <span>
                      Retrieving passages and validating grounded MCQs. This updates
                      automatically.
                    </span>
                  </div>
                ) : detail.status === 'failed' ? (
                  <div
                    role="alert"
                    className="flex items-start gap-2.5 rounded-xl border border-rose-200 bg-rose-50 p-3.5 text-xs text-rose-800"
                  >
                    <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                    <span>
                      {detail.failure_message ??
                        'Quiz generation failed. Please create a new quiz.'}
                    </span>
                  </div>
                ) : (
                  <Button
                    variant="primary"
                    disabled={startAttemptMutation.isPending}
                    onClick={() => void handleStartAttempt(detail.id)}
                    className="w-full"
                  >
                    <Play className="h-4 w-4" aria-hidden="true" />
                    {startAttemptMutation.isPending ? 'Starting...' : 'Start Quiz Attempt'}
                  </Button>
                )}

                <p className="text-[11px] leading-relaxed text-ink-muted">
                  Answer keys, explanations, and source-page citations remain locked
                  server-side until your attempt is submitted.
                </p>
              </CardContent>
            </Card>

            <Card className="lg:col-span-3">
              <CardHeader>
                <CardTitle>Attempt History</CardTitle>
                <CardDescription>
                  Review submitted scores or resume an in-progress attempt.
                </CardDescription>
              </CardHeader>
              <CardContent>
                {detail.attempts.length === 0 ? (
                  <EmptyState
                    icon={<Clock className="h-5 w-5" aria-hidden="true" />}
                    title="No attempts yet"
                    description={
                      detail.status === 'ready'
                        ? 'Click "Start Quiz Attempt" to answer questions and receive your score.'
                        : 'Attempts become available once quiz generation finishes.'
                    }
                  />
                ) : (
                  <ul className="divide-y divide-slate-200 rounded-xl border border-slate-200">
                    {detail.attempts.map((attempt) => (
                      <li
                        key={attempt.id}
                        className="flex flex-wrap items-center justify-between gap-3 p-3.5 text-sm"
                      >
                        <div className="space-y-1">
                          <div className="flex items-center gap-2">
                            <Badge
                              variant={
                                attempt.status === 'submitted' ? 'success' : 'warning'
                              }
                            >
                              {attempt.status === 'submitted'
                                ? `${attempt.score_percentage}% (${attempt.score}/${attempt.total})`
                                : 'In Progress'}
                            </Badge>
                          </div>
                          <p className="text-xs text-ink-muted">
                            {attempt.submitted_at
                              ? `Submitted ${formatDateShort(attempt.submitted_at)}`
                              : `Started ${formatDateShort(attempt.started_at)}`}
                          </p>
                        </div>

                        <Link to={`/attempts/${attempt.id}`}>
                          <Button variant="outline" size="sm">
                            <BookOpen className="h-3.5 w-3.5" aria-hidden="true" />
                            {attempt.status === 'submitted'
                              ? 'Review Answers'
                              : 'Resume Attempt'}
                          </Button>
                        </Link>
                      </li>
                    ))}
                  </ul>
                )}
              </CardContent>
            </Card>
          </div>
        ) : null}
      </div>
    );
  }

  const quizzes = quizzesQuery.data?.items ?? [];
  const totalQuizzes = quizzesQuery.data?.total ?? 0;

  return (
    <div className="space-y-6">
      <PageHeader
        title="Quiz Center"
        description="Generate source-grounded MCQ quizzes across Easy, Medium, and Hard difficulty levels."
        badge={<Badge variant="brand">Up to {dailyQuizLimit} quizzes / day</Badge>}
      />

      {isLoading ? (
        <LoadingState label="Loading Quiz Center..." isWakingUp={isWakingUp} />
      ) : isError ? (
        <ErrorState
          title="Quiz Center unavailable"
          message={
            error instanceof Error
              ? error.message
              : 'Unable to reach the FastAPI backend.'
          }
          onRetry={() => void refetch()}
        />
      ) : (
        <div className="grid gap-6 lg:grid-cols-5">
          <Card className="lg:col-span-2">
            <CardHeader>
              <CardTitle>Create MCQ Quiz</CardTitle>
              <CardDescription>
                Configure difficulty, question count, and Ready source PDFs.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <form onSubmit={(e) => void handleGenerateQuiz(e)} className="space-y-5">
                <div className="space-y-1.5">
                  <Label htmlFor="quiz-title-input">Quiz Title (optional)</Label>
                  <Input
                    id="quiz-title-input"
                    value={customTitle}
                    onChange={(e) => setCustomTitle(e.target.value)}
                    placeholder="e.g. Midterm Cell Bio Practice"
                    maxLength={255}
                  />
                </div>

                <div className="space-y-2">
                  <Label>Difficulty</Label>
                  <div
                    role="radiogroup"
                    aria-label="Quiz difficulty"
                    className="grid gap-2"
                  >
                    {DIFFICULTIES.map((level) => {
                      const selected = difficulty === level.id;
                      return (
                        <button
                          key={level.id}
                          type="button"
                          role="radio"
                          aria-checked={selected}
                          onClick={() => setDifficulty(level.id)}
                          className={cn(
                            'flex items-center justify-between rounded-xl border px-3.5 py-2.5 text-left transition-colors',
                            selected
                              ? 'border-brand-600 bg-brand-50/70'
                              : 'border-slate-200 bg-surface hover:bg-slate-50'
                          )}
                        >
                          <div>
                            <p className="text-sm font-semibold text-ink">{level.label}</p>
                            <p className="text-xs text-ink-secondary">{level.summary}</p>
                          </div>
                          <span
                            className={cn(
                              'h-4 w-4 rounded-full border-2',
                              selected
                                ? 'border-brand-600 bg-brand-600'
                                : 'border-slate-300 bg-surface'
                            )}
                            aria-hidden="true"
                          />
                        </button>
                      );
                    })}
                  </div>
                </div>

                <div className="space-y-1.5">
                  <Label htmlFor="quiz-question-count">
                    Question Count (1–{maxQuestions})
                  </Label>
                  <Input
                    id="quiz-question-count"
                    type="number"
                    min={1}
                    max={maxQuestions}
                    value={questionCount}
                    onChange={(e) => {
                      const next = Number(e.target.value);
                      if (!Number.isNaN(next)) {
                        setQuestionCount(Math.min(maxQuestions, Math.max(1, next)));
                      }
                    }}
                  />
                </div>

                <div className="space-y-2">
                  <div className="flex items-center justify-between">
                    <Label>
                      Selected Documents ({selectedDocIds.length} / {maxSelectedDocs})
                    </Label>
                    {readyDocs.length === 0 ? (
                      <Link
                        to="/documents"
                        className="text-xs font-medium text-brand-600 hover:text-brand-700"
                      >
                        Upload PDFs
                      </Link>
                    ) : null}
                  </div>

                  {readyDocsQuery.isLoading ? (
                    <p className="text-xs text-ink-muted">Loading Ready documents...</p>
                  ) : readyDocs.length === 0 ? (
                    <div className="flex items-center gap-2.5 rounded-xl border border-dashed border-slate-200 bg-slate-50/70 p-3 text-xs text-ink-secondary">
                      <FileText
                        className="h-4 w-4 shrink-0 text-ink-muted"
                        aria-hidden="true"
                      />
                      <span>
                        Upload and index at least one study PDF in My Documents first.
                      </span>
                    </div>
                  ) : (
                    <ul
                      aria-label="Available Ready PDFs"
                      className="max-h-48 space-y-1.5 overflow-y-auto pr-1"
                    >
                      {readyDocs.map((doc) => {
                        const checked = selectedDocIds.includes(doc.id);
                        return (
                          <li key={doc.id}>
                            <button
                              type="button"
                              role="checkbox"
                              aria-checked={checked}
                              onClick={() => toggleDoc(doc.id)}
                              className={cn(
                                'flex w-full items-center justify-between gap-2 rounded-xl border px-3 py-2 text-left text-xs transition-colors',
                                checked
                                  ? 'border-brand-500 bg-brand-50/70'
                                  : 'border-slate-200 bg-surface hover:bg-slate-50'
                              )}
                            >
                              <span className="truncate font-medium text-ink">
                                {doc.title}
                              </span>
                              <span
                                className={cn(
                                  'flex h-4 w-4 shrink-0 items-center justify-center rounded border',
                                  checked
                                    ? 'border-brand-600 bg-brand-600 text-white'
                                    : 'border-slate-300 bg-white'
                                )}
                              >
                                {checked ? (
                                  <Check className="h-3 w-3" aria-hidden="true" />
                                ) : null}
                              </span>
                            </button>
                          </li>
                        );
                      })}
                    </ul>
                  )}
                </div>

                {formError ? (
                  <p
                    role="alert"
                    className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800"
                  >
                    {formError}
                  </p>
                ) : null}

                <Button
                  type="submit"
                  variant="primary"
                  disabled={
                    createQuizMutation.isPending ||
                    selectedDocIds.length === 0 ||
                    readyDocs.length === 0
                  }
                  className="w-full"
                >
                  {createQuizMutation.isPending ? (
                    <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                  ) : (
                    <Sparkles className="h-4 w-4" aria-hidden="true" />
                  )}
                  {createQuizMutation.isPending ? 'Generating Quiz...' : 'Generate Quiz'}
                </Button>
              </form>
            </CardContent>
          </Card>

          <Card className="lg:col-span-3">
            <CardHeader>
              <CardTitle>Quiz History &amp; Attempts</CardTitle>
              <CardDescription>
                {totalQuizzes} generated quiz{totalQuizzes === 1 ? '' : 'zes'}. Review
                scores, explanations, and source citations.
              </CardDescription>
            </CardHeader>
            <CardContent>
              {quizzesQuery.isLoading ? (
                <LoadingState label="Loading your quizzes..." />
              ) : quizzesQuery.isError ? (
                <ErrorState
                  title="Could not load quizzes"
                  message="Unable to fetch your quiz history."
                  onRetry={() => void quizzesQuery.refetch()}
                />
              ) : quizzes.length === 0 ? (
                <EmptyState
                  icon={<BookOpenCheck className="h-5 w-5" aria-hidden="true" />}
                  title="No quizzes generated yet"
                  description="Select one or more Ready PDFs and difficulty level on the left to generate a grounded practice quiz."
                />
              ) : (
                <ul className="divide-y divide-slate-200 rounded-xl border border-slate-200">
                  {quizzes.map((quiz) => (
                    <li
                      key={quiz.id}
                      className="flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between"
                    >
                      <div className="min-w-0 flex-1 space-y-1.5">
                        <div className="flex flex-wrap items-center gap-2">
                          <Link
                            to={`/quizzes/${quiz.id}`}
                            className="truncate text-sm font-semibold text-ink hover:text-brand-600"
                          >
                            {quiz.title}
                          </Link>
                          {difficultyBadge(quiz.difficulty)}
                          {statusBadge(quiz.status)}
                        </div>

                        <p className="text-xs text-ink-secondary">
                          {quiz.question_count} questions · {formatDateShort(quiz.created_at)} ·{' '}
                          {quiz.attempt_count} attempt
                          {quiz.attempt_count === 1 ? '' : 's'}
                          {quiz.latest_score_percentage !== null
                            ? ` · Latest: ${quiz.latest_score_percentage}%`
                            : ''}
                          {quiz.best_score_percentage !== null
                            ? ` · Best: ${quiz.best_score_percentage}%`
                            : ''}
                        </p>

                        <div className="flex flex-wrap gap-1">
                          {quiz.documents.map((doc) => (
                            <Badge
                              key={doc.id}
                              variant={doc.is_deleted ? 'warning' : 'neutral'}
                              className="text-[11px]"
                            >
                              {doc.title}
                              {doc.is_deleted ? ' (deleted)' : ''}
                            </Badge>
                          ))}
                        </div>

                        {quiz.status === 'failed' && quiz.failure_message ? (
                          <p className="text-xs text-rose-700" role="alert">
                            {quiz.failure_message}
                          </p>
                        ) : null}
                      </div>

                      <div className="flex shrink-0 flex-wrap items-center gap-2">
                        {quiz.status === 'ready' ? (
                          <Button
                            variant="primary"
                            size="sm"
                            disabled={startAttemptMutation.isPending}
                            onClick={() => void handleStartAttempt(quiz.id)}
                          >
                            <Play className="h-3.5 w-3.5" aria-hidden="true" />
                            Take Quiz
                          </Button>
                        ) : null}

                        <Link to={`/quizzes/${quiz.id}`}>
                          <Button variant="outline" size="sm">
                            Details
                          </Button>
                        </Link>

                        <Button
                          variant="outline"
                          size="sm"
                          aria-label={`Delete quiz ${quiz.title}`}
                          onClick={() => setDeletingQuiz(quiz)}
                          className="text-rose-700 hover:border-rose-300 hover:bg-rose-50"
                        >
                          <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                          Delete
                        </Button>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>
        </div>
      )}

      <Dialog
        open={deletingQuiz !== null}
        onClose={() => setDeletingQuiz(null)}
        title="Delete quiz?"
        description={
          deletingQuiz
            ? `Deleting "${deletingQuiz.title}" removes its questions and attempt history only. Your source PDFs remain intact.`
            : undefined
        }
      >
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={() => setDeletingQuiz(null)}>
            Cancel
          </Button>
          <Button
            variant="danger"
            disabled={deleteQuizMutation.isPending}
            onClick={() => void confirmDeleteQuiz()}
          >
            {deleteQuizMutation.isPending ? 'Deleting...' : 'Delete permanently'}
          </Button>
        </div>
      </Dialog>
    </div>
  );
}
