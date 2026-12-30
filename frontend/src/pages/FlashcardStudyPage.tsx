import {
  ArrowLeft,
  ArrowRight,
  CheckCircle2,
  Eye,
  FileText,
  Layers,
  RotateCcw,
} from 'lucide-react';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { PdfSourceViewer, type ActiveCitationTarget } from '@/components/chat/PdfSourceViewer';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/Card';
import { EmptyState } from '@/components/ui/EmptyState';
import { ErrorState } from '@/components/ui/ErrorState';
import { LoadingState } from '@/components/ui/LoadingState';
import { PageHeader } from '@/components/ui/PageHeader';
import { useToast } from '@/components/ui/useToast';
import { useStudyQueueQuery, useSubmitCardReviewMutation } from '@/lib/api/flashcards';
import type { FlashcardItem, ReviewRating } from '@/lib/api/types';

interface RatingSummaryCounts {
  again: number;
  hard: number;
  good: number;
  easy: number;
}

const INITIAL_COUNTS: RatingSummaryCounts = {
  again: 0,
  hard: 0,
  good: 0,
  easy: 0,
};

const RATING_OPTIONS: {
  rating: ReviewRating;
  label: string;
  hotkey: string;
  hint: string;
  className: string;
}[] = [
  {
    rating: 'again',
    label: 'Again',
    hotkey: '1',
    hint: 'Relearn in 10m',
    className: 'border-red-200 bg-red-50 text-red-800 hover:bg-red-100',
  },
  {
    rating: 'hard',
    label: 'Hard',
    hotkey: '2',
    hint: 'Shorter interval',
    className: 'border-amber-200 bg-amber-50 text-amber-800 hover:bg-amber-100',
  },
  {
    rating: 'good',
    label: 'Good',
    hotkey: '3',
    hint: 'Standard SM-2',
    className: 'border-emerald-200 bg-emerald-50 text-emerald-800 hover:bg-emerald-100',
  },
  {
    rating: 'easy',
    label: 'Easy',
    hotkey: '4',
    hint: 'Boosted interval',
    className: 'border-brand-200 bg-brand-50 text-brand-800 hover:bg-brand-100',
  },
];

export function FlashcardStudyPage() {
  const { id: deckId } = useParams<{ id: string }>();
  const [searchParams, setSearchParams] = useSearchParams();
  const { pushToast } = useToast();

  const dueOnly = searchParams.get('mode') !== 'all';
  const queueQuery = useStudyQueueQuery(deckId, dueOnly, 50);
  const submitReviewMutation = useSubmitCardReviewMutation();

  // Freeze session cards on load so reviewing a card does not shift indices mid-session
  const [sessionCards, setSessionCards] = useState<FlashcardItem[] | null>(null);
  const [currentIndex, setCurrentIndex] = useState(0);
  const [isFlipped, setIsFlipped] = useState(false);
  const [ratedCounts, setRatedCounts] = useState<RatingSummaryCounts>(INITIAL_COUNTS);
  const [reviewedCardIds, setReviewedCardIds] = useState<Set<string>>(() => new Set());
  const [sessionFinished, setSessionFinished] = useState(false);
  const [activeCitation, setActiveCitation] = useState<ActiveCitationTarget | null>(null);
  const [submitError, setSubmitError] = useState<string | null>(null);

  // One stable idempotency key per card turn inside this study session
  const turnRequestIdsRef = useRef<Record<string, string>>({});

  useEffect(() => {
    setSessionCards(null);
    setCurrentIndex(0);
    setIsFlipped(false);
    setRatedCounts(INITIAL_COUNTS);
    setReviewedCardIds(new Set());
    setSessionFinished(false);
    setActiveCitation(null);
    setSubmitError(null);
    turnRequestIdsRef.current = {};
  }, [deckId, dueOnly]);

  useEffect(() => {
    if (queueQuery.data && sessionCards === null) {
      setSessionCards(queueQuery.data.cards);
    }
  }, [queueQuery.data, sessionCards]);

  const cards = useMemo(() => sessionCards ?? [], [sessionCards]);
  const currentCard = cards[currentIndex] ?? null;

  const getTurnRequestId = useCallback((cardId: string) => {
    if (!turnRequestIdsRef.current[cardId]) {
      turnRequestIdsRef.current[cardId] = crypto.randomUUID();
    }
    return turnRequestIdsRef.current[cardId];
  }, []);

  const handleFlip = useCallback(() => {
    setIsFlipped((prev) => !prev);
  }, []);

  const handleRate = useCallback(
    async (rating: ReviewRating) => {
      if (!currentCard || submitReviewMutation.isPending) return;
      setSubmitError(null);
      try {
        const result = await submitReviewMutation.mutateAsync({
          cardId: currentCard.id,
          rating,
          client_request_id: getTurnRequestId(currentCard.id),
        });

        setSessionCards((prev) =>
          prev ? prev.map((c) => (c.id === result.card.id ? result.card : c)) : prev
        );

        if (!reviewedCardIds.has(currentCard.id)) {
          setRatedCounts((prev) => ({
            ...prev,
            [rating]: prev[rating] + 1,
          }));
          setReviewedCardIds((prev) => {
            const next = new Set(prev);
            next.add(currentCard.id);
            return next;
          });
        }

        // Advance to next card or finish session
        if (currentIndex + 1 < cards.length) {
          setCurrentIndex((i) => i + 1);
          setIsFlipped(false);
        } else {
          setSessionFinished(true);
        }
      } catch (err) {
        const message =
          err instanceof Error ? err.message : 'Failed to save review rating.';
        setSubmitError(message);
        pushToast({ title: 'Review failed', description: message, tone: 'error' });
      }
    },
    [
      cards.length,
      currentCard,
      currentIndex,
      getTurnRequestId,
      pushToast,
      reviewedCardIds,
      submitReviewMutation,
    ]
  );

  // Keyboard shortcuts: Space/Enter flip, 1-4 rate after flip, Left/Right navigate
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === 'INPUT' ||
          target.tagName === 'TEXTAREA' ||
          target.tagName === 'SELECT')
      ) {
        return;
      }
      if (!currentCard || sessionFinished) return;

      if (event.code === 'Space' || event.key === 'Enter') {
        event.preventDefault();
        handleFlip();
      } else if (event.key === 'ArrowRight' && currentIndex + 1 < cards.length) {
        event.preventDefault();
        setCurrentIndex((i) => i + 1);
        setIsFlipped(false);
      } else if (event.key === 'ArrowLeft' && currentIndex > 0) {
        event.preventDefault();
        setCurrentIndex((i) => i - 1);
        setIsFlipped(false);
      } else if (isFlipped) {
        const match = RATING_OPTIONS.find((opt) => opt.hotkey === event.key);
        if (match) {
          event.preventDefault();
          void handleRate(match.rating);
        }
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [cards.length, currentCard, currentIndex, handleFlip, handleRate, isFlipped, sessionFinished]);

  const restartAsAllCards = () => {
    setSearchParams({ mode: 'all' });
  };

  const restartNewSession = async () => {
    setSessionCards(null);
    setCurrentIndex(0);
    setIsFlipped(false);
    setRatedCounts(INITIAL_COUNTS);
    setReviewedCardIds(new Set());
    setSessionFinished(false);
    turnRequestIdsRef.current = {};
    await queueQuery.refetch();
  };

  const backHref = deckId ? `/flashcards/decks/${deckId}` : '/flashcards';
  const backLabel = deckId ? 'Back to Deck' : 'Back to Flashcards';
  const headerTitle = queueQuery.data?.deck_title
    ? `Study: ${queueQuery.data.deck_title}`
    : 'Study Due Flashcards';

  if (queueQuery.isLoading || (queueQuery.data && sessionCards === null)) {
    return <LoadingState label="Preparing your spaced repetition queue..." />;
  }

  if (queueQuery.isError) {
    return (
      <div className="space-y-4">
        <Link
          to={backHref}
          className="inline-flex items-center gap-1.5 text-sm font-medium text-ink-secondary hover:text-ink"
        >
          <ArrowLeft className="h-4 w-4" aria-hidden="true" />
          {backLabel}
        </Link>
        <ErrorState
          title="Could not load study queue"
          message={
            queueQuery.error instanceof Error
              ? queueQuery.error.message
              : 'Study session failed to load.'
          }
          onRetry={() => void queueQuery.refetch()}
        />
      </div>
    );
  }

  const totalRated =
    ratedCounts.again + ratedCounts.hard + ratedCounts.good + ratedCounts.easy;

  return (
    <div className="space-y-6">
      <div>
        <Link
          to={backHref}
          className="inline-flex items-center gap-1.5 text-sm font-medium text-ink-secondary hover:text-ink"
        >
          <ArrowLeft className="h-4 w-4" aria-hidden="true" />
          {backLabel}
        </Link>
      </div>

      <PageHeader
        title={headerTitle}
        description={
          dueOnly
            ? 'Reviewing cards scheduled as due now under SM-2.'
            : 'Practicing all cards in this study queue.'
        }
        badge={
          <Badge variant={dueOnly ? 'brand' : 'neutral'}>
            {dueOnly ? 'Due Queue' : 'Practice All'}
          </Badge>
        }
        actions={
          dueOnly ? (
            <Button variant="outline" size="sm" onClick={restartAsAllCards}>
              Practice All Cards
            </Button>
          ) : (
            <Button
              variant="outline"
              size="sm"
              onClick={() => setSearchParams({})}
            >
              Switch to Due Only
            </Button>
          )
        }
      />

      {cards.length === 0 ? (
        <Card>
          <CardContent className="py-12">
            <EmptyState
              icon={<CheckCircle2 className="h-6 w-6 text-emerald-600" aria-hidden="true" />}
              title={dueOnly ? 'All caught up on due cards' : 'No flashcards to study'}
              description={
                dueOnly
                  ? 'Every scheduled card has a future review date. You can practice all cards anytime or return to your decks.'
                  : 'Add manual cards or generate grounded cards from a PDF to begin studying.'
              }
              action={
                <div className="flex flex-wrap justify-center gap-2">
                  {dueOnly && (queueQuery.data?.total_cards ?? 0) > 0 ? (
                    <Button variant="primary" onClick={restartAsAllCards}>
                      Practice All ({queueQuery.data?.total_cards})
                    </Button>
                  ) : null}
                  <Link to={backHref}>
                    <Button variant="outline">{backLabel}</Button>
                  </Link>
                </div>
              }
            />
          </CardContent>
        </Card>
      ) : sessionFinished ? (
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <CheckCircle2 className="h-5 w-5 text-emerald-600" aria-hidden="true" />
              Review Session Complete
            </CardTitle>
            <CardDescription>
              You reviewed {totalRated} card{totalRated === 1 ? '' : 's'} in this session. Every rating updated your SM-2 intervals on the server.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-6">
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <div className="rounded-xl border border-red-200 bg-red-50 p-3 text-center">
                <p className="text-xs font-medium text-red-700">Again</p>
                <p className="mt-1 text-2xl font-semibold text-red-900 tabular-nums">
                  {ratedCounts.again}
                </p>
              </div>
              <div className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-center">
                <p className="text-xs font-medium text-amber-700">Hard</p>
                <p className="mt-1 text-2xl font-semibold text-amber-900 tabular-nums">
                  {ratedCounts.hard}
                </p>
              </div>
              <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-center">
                <p className="text-xs font-medium text-emerald-700">Good</p>
                <p className="mt-1 text-2xl font-semibold text-emerald-900 tabular-nums">
                  {ratedCounts.good}
                </p>
              </div>
              <div className="rounded-xl border border-brand-200 bg-brand-50 p-3 text-center">
                <p className="text-xs font-medium text-brand-700">Easy</p>
                <p className="mt-1 text-2xl font-semibold text-brand-900 tabular-nums">
                  {ratedCounts.easy}
                </p>
              </div>
            </div>

            <div className="flex flex-wrap gap-3">
              <Link to={backHref}>
                <Button variant="primary">
                  <Layers className="h-4 w-4" aria-hidden="true" />
                  {backLabel}
                </Button>
              </Link>
              <Button variant="outline" onClick={() => void restartNewSession()}>
                <RotateCcw className="h-4 w-4" aria-hidden="true" />
                Refresh Queue
              </Button>
            </div>
          </CardContent>
        </Card>
      ) : currentCard ? (
        <div className={`grid gap-6 ${activeCitation ? 'lg:grid-cols-12' : ''}`}>
          <div className={activeCitation ? 'lg:col-span-7 space-y-4' : 'mx-auto w-full max-w-3xl space-y-4'}>
            {/* Progress Bar */}
            <div className="flex items-center justify-between text-xs font-medium text-ink-secondary">
              <span>
                Card {currentIndex + 1} of {cards.length}
              </span>
              <span>
                Reps: {currentCard.repetitions} · Interval: {currentCard.interval_days}d · EF:{' '}
                {currentCard.ease_factor.toFixed(2)}
              </span>
            </div>
            <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-200">
              <div
                className="h-full bg-brand-600 transition-all"
                style={{ width: `${Math.round(((currentIndex + 1) / cards.length) * 100)}%` }}
              />
            </div>

            {/* Study Card (strictly hides back answer until flipped) */}
            <Card className="min-h-[320px] flex flex-col justify-between">
              <CardHeader className="flex flex-row items-center justify-between gap-2 border-b border-slate-100 pb-3">
                <Badge variant={isFlipped ? 'success' : 'brand'}>
                  {isFlipped ? 'Answer Revealed' : 'Question Prompt'}
                </Badge>
                <div className="flex items-center gap-2">
                  <Button
                    variant="ghost"
                    size="sm"
                    disabled={currentIndex === 0}
                    onClick={() => {
                      setCurrentIndex((i) => Math.max(0, i - 1));
                      setIsFlipped(false);
                    }}
                    aria-label="Previous card"
                  >
                    <ArrowLeft className="h-4 w-4" aria-hidden="true" />
                  </Button>
                  <Button
                    variant="ghost"
                    size="sm"
                    disabled={currentIndex + 1 >= cards.length}
                    onClick={() => {
                      setCurrentIndex((i) => Math.min(cards.length - 1, i + 1));
                      setIsFlipped(false);
                    }}
                    aria-label="Next card"
                  >
                    <ArrowRight className="h-4 w-4" aria-hidden="true" />
                  </Button>
                </div>
              </CardHeader>

              <CardContent className="flex flex-1 flex-col justify-between gap-6 py-6">
                <div className="space-y-4">
                  <div>
                    <p className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
                      Front
                    </p>
                    <p className="mt-1.5 text-lg font-semibold leading-snug text-ink">
                      {currentCard.front_text}
                    </p>
                  </div>

                  {isFlipped ? (
                    <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4 space-y-3">
                      <div>
                        <p className="text-xs font-semibold uppercase tracking-wider text-emerald-700">
                          Answer
                        </p>
                        <p className="mt-1 text-base leading-relaxed text-ink">
                          {currentCard.back_text}
                        </p>
                      </div>

                      {currentCard.page_number ? (
                        <div className="border-t border-slate-200 pt-2.5">
                          {currentCard.source_unavailable ? (
                            <span className="text-xs text-ink-muted">
                              Source unavailable (original PDF deleted · p. {currentCard.page_number})
                            </span>
                          ) : (
                            <button
                              type="button"
                              onClick={() =>
                                setActiveCitation({
                                  documentId: currentCard.document_id,
                                  documentTitle: currentCard.document_title,
                                  pageNumber: currentCard.page_number ?? 1,
                                  snippet: currentCard.snippet,
                                  sourceUnavailable: currentCard.source_unavailable,
                                })
                              }
                              className="inline-flex items-center gap-1.5 rounded-md border border-brand-200 bg-white px-2.5 py-1 text-xs font-medium text-brand-700 hover:bg-brand-50"
                            >
                              <FileText className="h-3.5 w-3.5" aria-hidden="true" />
                              Open source: {currentCard.document_title ?? 'PDF'} · p.{' '}
                              {currentCard.page_number}
                            </button>
                          )}
                        </div>
                      ) : null}
                    </div>
                  ) : null}
                </div>

                {submitError ? (
                  <p role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700">
                    {submitError}
                  </p>
                ) : null}

                {!isFlipped ? (
                  <div className="flex flex-col items-center gap-2 pt-2">
                    <Button
                      variant="primary"
                      size="lg"
                      onClick={handleFlip}
                      className="w-full sm:w-auto sm:min-w-[220px]"
                    >
                      <Eye className="h-4 w-4" aria-hidden="true" />
                      Show Answer
                    </Button>
                    <p className="text-xs text-ink-muted">
                      Tip: Press Space or Enter to flip
                    </p>
                  </div>
                ) : (
                  <div className="space-y-2 pt-2">
                    <p className="text-center text-xs font-medium text-ink-secondary">
                      Rate your recall (keys 1–4)
                    </p>
                    <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
                      {RATING_OPTIONS.map((opt) => (
                        <button
                          key={opt.rating}
                          type="button"
                          disabled={submitReviewMutation.isPending}
                          onClick={() => void handleRate(opt.rating)}
                          className={`flex flex-col items-center justify-center rounded-xl border px-3 py-2.5 text-center transition-colors disabled:opacity-50 ${opt.className}`}
                        >
                          <span className="text-sm font-semibold">
                            {opt.label}{' '}
                            <span className="ml-0.5 text-xs opacity-70">({opt.hotkey})</span>
                          </span>
                          <span className="text-[11px] opacity-80">{opt.hint}</span>
                        </button>
                      ))}
                    </div>
                  </div>
                )}
              </CardContent>
            </Card>
          </div>

          {activeCitation ? (
            <div className="lg:col-span-5">
              <div className="sticky top-20 space-y-2 rounded-2xl border border-slate-200 bg-surface p-4 shadow-sm">
                <div className="flex items-center justify-between">
                  <h3 className="text-sm font-semibold text-ink">Source PDF Citation</h3>
                  <Button variant="ghost" size="sm" onClick={() => setActiveCitation(null)}>
                    Close
                  </Button>
                </div>
                <PdfSourceViewer target={activeCitation} />
              </div>
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
