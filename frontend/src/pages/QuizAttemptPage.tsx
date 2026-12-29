import {
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  BookOpen,
  CheckCircle2,
  ClipboardCheck,
  Play,
  XCircle,
} from 'lucide-react';
import { useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import {
  PdfSourceViewer,
  type ActiveCitationTarget,
} from '@/components/chat/PdfSourceViewer';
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
import { ErrorState } from '@/components/ui/ErrorState';
import { LoadingState } from '@/components/ui/LoadingState';
import { PageHeader } from '@/components/ui/PageHeader';
import { useToast } from '@/components/ui/useToast';
import { ApiClientError } from '@/lib/api/client';
import {
  useQuizAttemptQuery,
  useStartAttemptMutation,
  useSubmitAttemptMutation,
} from '@/lib/api/quizzes';
import type { QuizQuestionSource } from '@/lib/api/types';
import { cn } from '@/lib/cn';

const OPTION_LETTERS = ['A', 'B', 'C', 'D'] as const;

function sourceToTarget(src: QuizQuestionSource): ActiveCitationTarget {
  return {
    documentId: src.document_id,
    documentTitle: src.document_title,
    pageNumber: src.page_number,
    snippet: src.snippet,
    sourceUnavailable: src.source_unavailable,
  };
}

export function QuizAttemptPage() {
  const { id: attemptId } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const { pushToast } = useToast();

  const attemptQuery = useQuizAttemptQuery(attemptId);
  const submitMutation = useSubmitAttemptMutation(attemptId ?? '');
  const retakeMutation = useStartAttemptMutation();

  const [currentIdx, setCurrentIdx] = useState(0);
  const [answersMap, setAnswersMap] = useState<Record<string, number>>({});
  const [confirmSubmitOpen, setConfirmSubmitOpen] = useState(false);
  const [activeCitation, setActiveCitation] = useState<ActiveCitationTarget | null>(null);
  const [mobileSourceOpen, setMobileSourceOpen] = useState(false);

  useEffect(() => {
    setCurrentIdx(0);
    setAnswersMap({});
    setConfirmSubmitOpen(false);
    setActiveCitation(null);
    setMobileSourceOpen(false);
  }, [attemptId]);

  const attempt = attemptQuery.data;

  const handleSelectOption = (questionId: string, optionIndex: number) => {
    setAnswersMap((prev) => ({ ...prev, [questionId]: optionIndex }));
  };

  const handleConfirmSubmit = async () => {
    if (!attempt) return;
    const clientRequestId =
      typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
        ? crypto.randomUUID()
        : `submit-${Date.now()}`;
    const payloadAnswers = attempt.questions.map((q) => ({
      question_id: q.id,
      selected_index: answersMap[q.id] ?? null,
    }));

    try {
      const scored = await submitMutation.mutateAsync({
        answers: payloadAnswers,
        client_request_id: clientRequestId,
      });
      setConfirmSubmitOpen(false);
      pushToast({
        title: `Score: ${scored.score_percentage}%`,
        description: `${scored.correct_count} correct out of ${scored.total} questions.`,
        tone: 'success',
      });
      const firstSrc = scored.results?.[0]?.sources[0];
      if (firstSrc) {
        setActiveCitation(sourceToTarget(firstSrc));
      }
    } catch (err) {
      pushToast({
        title: 'Submission failed',
        description:
          err instanceof ApiClientError ? err.message : 'Unable to submit quiz.',
        tone: 'error',
      });
    }
  };

  const handleRetake = async () => {
    if (!attempt) return;
    try {
      const next = await retakeMutation.mutateAsync(attempt.quiz_id);
      navigate(`/attempts/${next.id}`);
    } catch (err) {
      pushToast({
        title: 'Could not start retake',
        description:
          err instanceof ApiClientError ? err.message : 'Please try again.',
        tone: 'error',
      });
    }
  };

  const handleOpenCitation = (src: QuizQuestionSource) => {
    setActiveCitation(sourceToTarget(src));
    if (typeof window !== 'undefined' && window.innerWidth < 1280) {
      setMobileSourceOpen(true);
    }
  };

  if (attemptQuery.isLoading) {
    return <LoadingState label="Loading quiz attempt..." />;
  }

  if (attemptQuery.isError || !attempt) {
    return (
      <ErrorState
        title="Quiz attempt unavailable"
        message={
          attemptQuery.error instanceof Error
            ? attemptQuery.error.message
            : 'Attempt could not be found.'
        }
        onRetry={() => void attemptQuery.refetch()}
      />
    );
  }

  // =========================================================================
  // SUBMITTED STATE: SCORE SUMMARY, EXPLANATIONS, & SOURCE PAGE VIEWER
  // =========================================================================
  if (attempt.status === 'submitted' && attempt.results) {
    return (
      <div className="space-y-6">
        <PageHeader
          title={`${attempt.quiz_title} — Results`}
          description="Server-scored results with answer explanations and verified PDF page citations."
          badge={<Badge variant="brand">{attempt.difficulty}</Badge>}
          actions={
            <div className="flex flex-wrap items-center gap-2">
              <Button
                variant="outline"
                size="sm"
                onClick={() => void handleRetake()}
                disabled={retakeMutation.isPending}
              >
                <Play className="h-3.5 w-3.5" aria-hidden="true" />
                Retake Quiz
              </Button>
              <Link to={`/quizzes/${attempt.quiz_id}`}>
                <Button variant="outline" size="sm">
                  <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
                  Quiz Overview
                </Button>
              </Link>
            </div>
          }
        />

        <section
          aria-label="Quiz score summary"
          className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4"
        >
          <Card>
            <CardHeader className="pb-2">
              <CardDescription>Final Score</CardDescription>
              <CardTitle className="text-2xl tabular-nums text-brand-700">
                {attempt.score_percentage}%
              </CardTitle>
            </CardHeader>
            <CardContent>
              <p className="text-xs text-ink-muted">
                {attempt.score} of {attempt.total} points
              </p>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="pb-2">
              <CardDescription>Correct</CardDescription>
              <CardTitle className="text-2xl tabular-nums text-emerald-700">
                {attempt.correct_count}
              </CardTitle>
            </CardHeader>
            <CardContent>
              <p className="text-xs text-ink-muted">Verified right answers</p>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="pb-2">
              <CardDescription>Incorrect</CardDescription>
              <CardTitle className="text-2xl tabular-nums text-rose-700">
                {attempt.incorrect_count}
              </CardTitle>
            </CardHeader>
            <CardContent>
              <p className="text-xs text-ink-muted">Wrong selections</p>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="pb-2">
              <CardDescription>Unanswered</CardDescription>
              <CardTitle className="text-2xl tabular-nums text-slate-700">
                {attempt.unanswered_count}
              </CardTitle>
            </CardHeader>
            <CardContent>
              <p className="text-xs text-ink-muted">Scored 0 points</p>
            </CardContent>
          </Card>
        </section>

        <div className="grid min-w-0 gap-6 xl:grid-cols-[1fr_380px]">
          <div className="min-w-0 space-y-4">
            {attempt.results.map((item) => (
              <Card key={item.question_id}>
                <CardHeader className="space-y-2 pb-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
                      Question {item.ordinal}
                    </span>
                    {item.is_correct ? (
                      <Badge variant="success">
                        <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                        Correct
                      </Badge>
                    ) : item.selected_index === null ? (
                      <Badge variant="warning">Unanswered</Badge>
                    ) : (
                      <Badge variant="danger">
                        <XCircle className="h-3 w-3" aria-hidden="true" />
                        Incorrect
                      </Badge>
                    )}
                  </div>
                  <CardTitle className="text-base leading-snug">{item.prompt}</CardTitle>
                </CardHeader>
                <CardContent className="space-y-4">
                  <ul className="space-y-2">
                    {item.options.map((optText, optIdx) => {
                      const isCorrectOpt = optIdx === item.correct_index;
                      const isSelectedOpt = optIdx === item.selected_index;
                      return (
                        <li
                          key={optIdx}
                          className={cn(
                            'flex flex-col gap-2 rounded-xl border px-3.5 py-2.5 text-sm sm:flex-row sm:items-start sm:justify-between',
                            isCorrectOpt
                              ? 'border-emerald-300 bg-emerald-50/80 text-emerald-950'
                              : isSelectedOpt
                                ? 'border-rose-300 bg-rose-50/80 text-rose-950'
                                : 'border-slate-200 bg-surface text-ink-secondary'
                          )}
                        >
                          <span className="min-w-0 break-words">
                            <strong className="mr-2 font-semibold">
                              {OPTION_LETTERS[optIdx]}.
                            </strong>
                            {optText}
                          </span>
                          {isSelectedOpt || isCorrectOpt ? (
                            <div className="flex shrink-0 flex-wrap items-center gap-1">
                              {isSelectedOpt ? (
                                <Badge variant="neutral">Your Choice</Badge>
                              ) : null}
                              {isCorrectOpt ? (
                                <Badge variant="success">Correct Answer</Badge>
                              ) : null}
                            </div>
                          ) : null}
                        </li>
                      );
                    })}
                  </ul>

                  <div className="rounded-xl border border-slate-200 bg-slate-50/80 p-3.5 text-xs leading-relaxed text-ink">
                    <p className="font-semibold text-ink">Explanation</p>
                    <p className="mt-1 text-ink-secondary">{item.explanation}</p>
                  </div>

                  {item.sources.length > 0 ? (
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-xs font-medium text-ink-muted">Sources:</span>
                      {item.sources.map((src) =>
                        src.source_unavailable || !src.document_id ? (
                          <Badge key={src.id} variant="warning">
                            <AlertTriangle className="h-3 w-3" aria-hidden="true" />
                            Source unavailable (deleted PDF, p. {src.page_number})
                          </Badge>
                        ) : (
                          <button
                            key={src.id}
                            type="button"
                            onClick={() => handleOpenCitation(src)}
                            className="inline-flex items-center gap-1.5 rounded-lg border border-brand-200 bg-brand-50/70 px-2.5 py-1 text-xs font-medium text-brand-700 transition-colors hover:bg-brand-100"
                          >
                            <BookOpen className="h-3 w-3 shrink-0" aria-hidden="true" />
                            <span className="max-w-[180px] truncate">
                              {src.document_title ?? 'Study PDF'}
                            </span>
                            <span className="font-semibold">p. {src.page_number}</span>
                          </button>
                        )
                      )}
                    </div>
                  ) : null}
                </CardContent>
              </Card>
            ))}
          </div>

          <aside
            aria-label="Quiz PDF source viewer"
            className="hidden h-fit sticky top-20 flex-col rounded-xl border border-slate-200 bg-surface p-4 xl:flex"
          >
            <div className="mb-3 flex items-center justify-between border-b border-slate-200 pb-3">
              <h2 className="text-sm font-semibold text-ink">Source Citation Viewer</h2>
              <Badge variant="neutral">Page Viewer</Badge>
            </div>
            {!mobileSourceOpen ? <PdfSourceViewer target={activeCitation} /> : null}
          </aside>
        </div>

        {mobileSourceOpen ? (
          <div
            role="dialog"
            aria-modal="true"
            aria-label="Citations and PDF viewer"
            className="fixed inset-0 z-50 flex flex-col bg-surface xl:hidden"
          >
            <div className="flex h-16 items-center justify-between border-b border-slate-200 px-4">
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setMobileSourceOpen(false)}
                className="min-h-[44px]"
              >
                <ArrowLeft className="h-4 w-4" aria-hidden="true" />
                Back to results
              </Button>
              <Badge variant="brand">PDF Source</Badge>
            </div>
            <div className="flex flex-1 flex-col overflow-y-auto p-4">
              <PdfSourceViewer target={activeCitation} />
            </div>
          </div>
        ) : null}
      </div>
    );
  }

  // =========================================================================
  // ACTIVE IN-PROGRESS RUNNER (NO ANSWER KEYS OR EXPLANATIONS PRESENT)
  // =========================================================================
  const totalQuestions = attempt.questions.length;
  const safeIdx = Math.min(Math.max(0, currentIdx), Math.max(0, totalQuestions - 1));
  const currentQuestion = attempt.questions[safeIdx];
  const answeredCount = attempt.questions.filter(
    (q) => answersMap[q.id] !== undefined
  ).length;
  const unansweredCount = totalQuestions - answeredCount;

  return (
    <div className="space-y-6">
      <PageHeader
        title={attempt.quiz_title}
        description="Select the best answer for each question. Explanations and page citations unlock after submission."
        badge={<Badge variant="brand">{attempt.difficulty}</Badge>}
        actions={
          <Link to={`/quizzes/${attempt.quiz_id}`}>
            <Button variant="outline" size="sm">
              <ArrowLeft className="h-4 w-4" aria-hidden="true" />
              Back to Quiz
            </Button>
          </Link>
        }
      />

      <Card>
        <CardHeader className="gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <CardTitle>
              Question {safeIdx + 1} of {totalQuestions}
            </CardTitle>
            <CardDescription>
              {answeredCount} answered · {unansweredCount} remaining
            </CardDescription>
          </div>

          <div
            role="navigation"
            aria-label="Question navigator"
            className="flex flex-wrap gap-1.5"
          >
            {attempt.questions.map((q, idx) => {
              const isCurrent = idx === safeIdx;
              const isAnswered = answersMap[q.id] !== undefined;
              return (
                <button
                  key={q.id}
                  type="button"
                  onClick={() => setCurrentIdx(idx)}
                  aria-label={`Question ${idx + 1}${isAnswered ? ' (answered)' : ''}`}
                  aria-current={isCurrent ? 'step' : undefined}
                  className={cn(
                    'h-8 min-w-[2rem] rounded-lg border px-2 text-xs font-semibold transition-colors',
                    isCurrent
                      ? 'border-brand-600 bg-brand-600 text-white'
                      : isAnswered
                        ? 'border-emerald-300 bg-emerald-50 text-emerald-800 hover:bg-emerald-100'
                        : 'border-slate-200 bg-surface text-ink-secondary hover:bg-slate-50'
                  )}
                >
                  {idx + 1}
                </button>
              );
            })}
          </div>
        </CardHeader>

        {currentQuestion ? (
          <CardContent className="space-y-5">
            <p className="text-base font-medium leading-relaxed text-ink">
              {currentQuestion.prompt}
            </p>

            <div
              role="radiogroup"
              aria-label={`Options for question ${currentQuestion.ordinal}`}
              className="space-y-2.5"
            >
              {currentQuestion.options.map((optText, optIdx) => {
                const selected = answersMap[currentQuestion.id] === optIdx;
                return (
                  <button
                    key={optIdx}
                    type="button"
                    role="radio"
                    aria-checked={selected}
                    onClick={() => handleSelectOption(currentQuestion.id, optIdx)}
                    className={cn(
                      'flex w-full items-center justify-between gap-3 rounded-xl border px-4 py-3 text-left text-sm transition-colors',
                      selected
                        ? 'border-brand-600 bg-brand-50/80 font-medium text-ink'
                        : 'border-slate-200 bg-surface text-ink-secondary hover:bg-slate-50'
                    )}
                  >
                    <span>
                      <strong className="mr-2 font-semibold text-ink">
                        {OPTION_LETTERS[optIdx]}.
                      </strong>
                      {optText}
                    </span>
                    <span
                      className={cn(
                        'h-4 w-4 shrink-0 rounded-full border-2',
                        selected
                          ? 'border-brand-600 bg-brand-600'
                          : 'border-slate-300 bg-white'
                      )}
                      aria-hidden="true"
                    />
                  </button>
                );
              })}
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 pt-4">
              <div className="flex items-center gap-2">
                <Button
                  variant="outline"
                  disabled={safeIdx === 0}
                  onClick={() => setCurrentIdx((i) => Math.max(0, i - 1))}
                >
                  <ArrowLeft className="h-4 w-4" aria-hidden="true" />
                  Previous
                </Button>
                <Button
                  variant="outline"
                  disabled={safeIdx >= totalQuestions - 1}
                  onClick={() =>
                    setCurrentIdx((i) => Math.min(totalQuestions - 1, i + 1))
                  }
                >
                  Next
                  <ArrowRight className="h-4 w-4" aria-hidden="true" />
                </Button>
              </div>

              <Button
                variant="primary"
                onClick={() => setConfirmSubmitOpen(true)}
                disabled={submitMutation.isPending}
              >
                <ClipboardCheck className="h-4 w-4" aria-hidden="true" />
                Submit Quiz
              </Button>
            </div>
          </CardContent>
        ) : null}
      </Card>

      <Dialog
        open={confirmSubmitOpen}
        onClose={() => setConfirmSubmitOpen(false)}
        title="Submit quiz for scoring?"
        description={
          unansweredCount > 0
            ? `You answered ${answeredCount} of ${totalQuestions} questions. ${unansweredCount} unanswered question(s) will count as 0 points.`
            : `All ${totalQuestions} questions answered. Once submitted, answers cannot be edited.`
        }
      >
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={() => setConfirmSubmitOpen(false)}>
            Review Questions
          </Button>
          <Button
            variant="primary"
            disabled={submitMutation.isPending}
            onClick={() => void handleConfirmSubmit()}
          >
            {submitMutation.isPending ? 'Scoring...' : 'Confirm & Submit'}
          </Button>
        </div>
      </Dialog>
    </div>
  );
}
