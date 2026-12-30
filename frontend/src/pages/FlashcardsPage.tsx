import {
  BookOpen,
  CalendarClock,
  CheckCircle2,
  Flame,
  Layers,
  Loader2,
  Play,
  Plus,
  Search,
  Sparkles,
  Trash2,
} from 'lucide-react';
import { useMemo, useState, type FormEvent } from 'react';
import { Link, useNavigate } from 'react-router-dom';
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
import { LoadingState } from '@/components/ui/LoadingState';
import { PageHeader } from '@/components/ui/PageHeader';
import { useToast } from '@/components/ui/useToast';
import { useDocumentsQuery } from '@/lib/api/documents';
import {
  useCreateDeckMutation,
  useDeleteDeckMutation,
  useFlashcardDecksQuery,
  useFlashcardProgressQuery,
} from '@/lib/api/flashcards';
import type { DeckSummary } from '@/lib/api/types';
import { formatDate } from '@/lib/format';

export function FlashcardsPage() {
  const navigate = useNavigate();
  const { pushToast } = useToast();

  const [searchTerm, setSearchTerm] = useState('');
  const [createOpen, setCreateOpen] = useState(false);
  const [createMode, setCreateMode] = useState<'ai' | 'manual'>('ai');
  const [titleInput, setTitleInput] = useState('');
  const [selectedDocIds, setSelectedDocIds] = useState<string[]>([]);
  const [cardCount, setCardCount] = useState<number>(8);
  const [deleteTarget, setDeleteTarget] = useState<DeckSummary | null>(null);
  const [formError, setFormError] = useState<string | null>(null);

  const progressQuery = useFlashcardProgressQuery();
  const decksQuery = useFlashcardDecksQuery({ q: searchTerm, limit: 50 });
  const docsQuery = useDocumentsQuery({ status: 'ready', limit: 50 });

  const createDeckMutation = useCreateDeckMutation();
  const deleteDeckMutation = useDeleteDeckMutation();

  const readyDocs = useMemo(() => docsQuery.data?.items ?? [], [docsQuery.data?.items]);
  const decks = decksQuery.data?.items ?? [];
  const progress = progressQuery.data;
  const maxActivity = useMemo(() => {
    const counts = progress?.review_activity.map((p) => p.reviews) ?? [0];
    return Math.max(1, ...counts);
  }, [progress]);

  const toggleDocSelection = (docId: string) => {
    setSelectedDocIds((prev) =>
      prev.includes(docId) ? prev.filter((id) => id !== docId) : [...prev, docId]
    );
  };

  const openCreateModal = (mode: 'ai' | 'manual') => {
    setCreateMode(mode);
    setFormError(null);
    setTitleInput('');
    const firstDoc = readyDocs[0];
    if (mode === 'ai' && selectedDocIds.length === 0 && firstDoc) {
      setSelectedDocIds([firstDoc.id]);
    }
    setCreateOpen(true);
  };

  const handleCreateSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setFormError(null);

    if (createMode === 'manual') {
      const cleanTitle = titleInput.trim();
      if (!cleanTitle) {
        setFormError('Enter a deck title for your manual deck.');
        return;
      }
      try {
        const created = await createDeckMutation.mutateAsync({
          title: cleanTitle,
          document_ids: [],
          card_count: 0,
        });
        setCreateOpen(false);
        pushToast({ title: 'Deck created', tone: 'success' });
        navigate(`/flashcards/decks/${created.id}`);
      } catch (err) {
        setFormError(err instanceof Error ? err.message : 'Failed to create deck.');
      }
      return;
    }

    if (selectedDocIds.length === 0) {
      setFormError('Select at least one Ready PDF to generate grounded flashcards.');
      return;
    }
    if (cardCount < 1 || cardCount > 30) {
      setFormError('Card count must be between 1 and 30.');
      return;
    }

    try {
      const created = await createDeckMutation.mutateAsync({
        title: titleInput.trim() || undefined,
        document_ids: selectedDocIds,
        card_count: cardCount,
        client_request_id: crypto.randomUUID(),
      });
      setCreateOpen(false);
      pushToast({
        title: 'Flashcard generation queued',
        description: `Creating ${cardCount} grounded cards from your selected PDFs.`,
        tone: 'success',
      });
      navigate(`/flashcards/decks/${created.id}`);
    } catch (err) {
      setFormError(err instanceof Error ? err.message : 'Could not start flashcard generation.');
    }
  };

  const handleConfirmDelete = async () => {
    if (!deleteTarget) return;
    try {
      await deleteDeckMutation.mutateAsync(deleteTarget.id);
      pushToast({
        title: 'Deck deleted',
        description: `"${deleteTarget.title}" removed. Source PDFs remain in My Documents.`,
        tone: 'success',
      });
      setDeleteTarget(null);
    } catch (err) {
      pushToast({
        title: 'Delete failed',
        description: err instanceof Error ? err.message : 'Could not delete deck.',
        tone: 'error',
      });
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Flashcards & Spaced Repetition"
        description="Generate grounded study decks from your PDFs, edit cards manually, and review due cards on an SM-2 schedule."
        badge={<Badge variant="brand">SM-2 Active Recall</Badge>}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {(progress?.due_today ?? 0) > 0 ? (
              <Link to="/flashcards/study">
                <Button variant="primary">
                  <Play className="h-4 w-4" aria-hidden="true" />
                  Study Due ({progress?.due_today})
                </Button>
              </Link>
            ) : null}
            <Button variant="outline" onClick={() => openCreateModal('manual')}>
              <Plus className="h-4 w-4" aria-hidden="true" />
              New Manual Deck
            </Button>
            <Button variant="primary" onClick={() => openCreateModal('ai')}>
              <Sparkles className="h-4 w-4" aria-hidden="true" />
              Generate from PDFs
            </Button>
          </div>
        }
      />

      {/* Persisted Progress Dashboard */}
      {progressQuery.isError ? (
        <ErrorState
          title="Could not load flashcard progress"
          message={
            progressQuery.error instanceof Error
              ? progressQuery.error.message
              : 'Progress statistics could not be retrieved.'
          }
          onRetry={() => void progressQuery.refetch()}
        />
      ) : (
        <section aria-label="Spaced repetition statistics" className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <Card>
            <CardHeader className="pb-2">
              <CardDescription className="flex items-center justify-between">
                <span>Due Today</span>
                <CalendarClock className="h-4 w-4 text-brand-600" aria-hidden="true" />
              </CardDescription>
              <CardTitle className="text-2xl tabular-nums">
                {progressQuery.isLoading ? '...' : (progress?.due_today ?? 0)}
              </CardTitle>
            </CardHeader>
            <CardContent>
              <p className="text-xs text-ink-muted">
                {progress?.upcoming_7_days ?? 0} scheduled over the next 7 days.
              </p>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="pb-2">
              <CardDescription className="flex items-center justify-between">
                <span>Reviewed Today</span>
                <Flame className="h-4 w-4 text-amber-600" aria-hidden="true" />
              </CardDescription>
              <CardTitle className="text-2xl tabular-nums">
                {progressQuery.isLoading ? '...' : (progress?.reviewed_today ?? 0)}
              </CardTitle>
            </CardHeader>
            <CardContent>
              <p className="text-xs text-ink-muted">
                {progress?.total_reviews ?? 0} total lifetime card reviews logged.
              </p>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="pb-2">
              <CardDescription className="flex items-center justify-between">
                <span>Total Flashcards</span>
                <BookOpen className="h-4 w-4 text-emerald-600" aria-hidden="true" />
              </CardDescription>
              <CardTitle className="text-2xl tabular-nums">
                {progressQuery.isLoading ? '...' : (progress?.total_cards ?? 0)}
              </CardTitle>
            </CardHeader>
            <CardContent>
              <p className="text-xs text-ink-muted">
                Across {progress?.total_decks ?? 0} active study decks.
              </p>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="pb-2">
              <CardDescription className="flex items-center justify-between">
                <span>7-Day Review Activity</span>
                <CheckCircle2 className="h-4 w-4 text-brand-600" aria-hidden="true" />
              </CardDescription>
            </CardHeader>
            <CardContent>
              {progress?.review_activity ? (
                <div
                  className="flex h-12 items-end gap-1.5 pt-1"
                  aria-label="Daily review activity for the past 7 days"
                >
                  {progress.review_activity.map((point) => {
                    const heightPct =
                      point.reviews > 0
                        ? Math.max(18, Math.round((point.reviews / maxActivity) * 100))
                        : 8;
                    return (
                      <div
                        key={point.date}
                        className="flex flex-1 flex-col items-center gap-1"
                        title={`${point.date}: ${point.reviews} review${point.reviews === 1 ? '' : 's'}`}
                      >
                        <div className="flex h-9 w-full items-end">
                          <div
                            className={`w-full rounded-sm transition-all ${
                              point.reviews > 0 ? 'bg-brand-600' : 'bg-slate-200'
                            }`}
                            style={{ height: `${heightPct}%` }}
                          />
                        </div>
                        <span className="text-[10px] font-medium text-ink-muted">
                          {point.date.slice(8)}
                        </span>
                      </div>
                    );
                  })}
                </div>
              ) : (
                <p className="text-xs text-ink-muted">Loading activity...</p>
              )}
            </CardContent>
          </Card>
        </section>
      )}

      {/* Search + Decks Listing */}
      <Card>
        <CardHeader className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <CardTitle>Your Study Decks</CardTitle>
            <CardDescription>
              Open any deck to browse cards, inspect PDF page citations, or launch a review session.
            </CardDescription>
          </div>
          <div className="relative w-full sm:w-64">
            <Search
              className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-muted"
              aria-hidden="true"
            />
            <Input
              aria-label="Search flashcard decks"
              placeholder="Search decks..."
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              className="pl-9"
            />
          </div>
        </CardHeader>
        <CardContent>
          {decksQuery.isLoading ? (
            <LoadingState label="Loading your flashcard decks..." />
          ) : decksQuery.isError ? (
            <ErrorState
              title="Could not load decks"
              message={
                decksQuery.error instanceof Error
                  ? decksQuery.error.message
                  : 'Failed to retrieve flashcard decks.'
              }
              onRetry={() => void decksQuery.refetch()}
            />
          ) : decks.length === 0 ? (
            <EmptyState
              icon={<Layers className="h-5 w-5" aria-hidden="true" />}
              title={searchTerm.trim() ? 'No matching decks found' : 'No flashcard decks yet'}
              description={
                searchTerm.trim()
                  ? 'Try clearing your search filter or create a new deck.'
                  : 'Generate grounded flashcards from your Ready PDFs or create a manual deck to start spaced repetition.'
              }
              action={
                <div className="flex flex-wrap justify-center gap-2">
                  <Button variant="primary" size="sm" onClick={() => openCreateModal('ai')}>
                    <Sparkles className="h-4 w-4" aria-hidden="true" />
                    Generate from PDFs
                  </Button>
                  <Button variant="outline" size="sm" onClick={() => openCreateModal('manual')}>
                    <Plus className="h-4 w-4" aria-hidden="true" />
                    Create Manual Deck
                  </Button>
                </div>
              }
            />
          ) : (
            <div className="grid gap-4 md:grid-cols-2">
              {decks.map((deck) => (
                <div
                  key={deck.id}
                  className="flex flex-col justify-between rounded-xl border border-slate-200 bg-surface p-4 transition-colors hover:border-slate-300"
                >
                  <div className="space-y-3">
                    <div className="flex items-start justify-between gap-2">
                      <Link
                        to={`/flashcards/decks/${deck.id}`}
                        className="text-base font-semibold text-ink hover:text-brand-600"
                      >
                        {deck.title}
                      </Link>
                      {deck.generation_status === 'generating' ? (
                        <Badge variant="warning" className="shrink-0 gap-1">
                          <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />
                          Generating
                        </Badge>
                      ) : deck.generation_status === 'failed' ? (
                        <Badge variant="danger" className="shrink-0">
                          Failed
                        </Badge>
                      ) : deck.due_count > 0 ? (
                        <Badge variant="brand" className="shrink-0">
                          {deck.due_count} due
                        </Badge>
                      ) : (
                        <Badge variant="success" className="shrink-0">
                          Caught up
                        </Badge>
                      )}
                    </div>

                    {deck.generation_status === 'failed' && deck.generation_failure_message ? (
                      <p className="rounded-lg bg-red-50 px-2.5 py-1.5 text-xs text-red-700">
                        {deck.generation_failure_message}
                      </p>
                    ) : null}

                    {deck.documents.length > 0 ? (
                      <div className="flex flex-wrap gap-1.5">
                        {deck.documents.map((doc) => (
                          <Badge key={doc.id} variant="neutral" className="max-w-[200px] truncate">
                            {doc.title}
                          </Badge>
                        ))}
                      </div>
                    ) : (
                      <p className="text-xs text-ink-muted">Manual deck (no PDF sources linked)</p>
                    )}

                    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-ink-secondary">
                      <span>{deck.card_count} card{deck.card_count === 1 ? '' : 's'}</span>
                      <span>{deck.reviewed_count} reviewed</span>
                      <span>Created {formatDate(deck.created_at)}</span>
                    </div>
                  </div>

                  <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <Link to={`/flashcards/decks/${deck.id}`}>
                        <Button variant="outline" size="sm">
                          Open Deck
                        </Button>
                      </Link>
                      {deck.card_count > 0 ? (
                        <Link
                          to={
                            deck.due_count > 0
                              ? `/flashcards/decks/${deck.id}/study`
                              : `/flashcards/decks/${deck.id}/study?mode=all`
                          }
                        >
                          <Button variant="primary" size="sm">
                            <Play className="h-3.5 w-3.5" aria-hidden="true" />
                            {deck.due_count > 0 ? `Study (${deck.due_count})` : 'Practice'}
                          </Button>
                        </Link>
                      ) : null}
                    </div>
                    <Button
                      variant="ghost"
                      size="sm"
                      aria-label={`Delete deck ${deck.title}`}
                      onClick={() => setDeleteTarget(deck)}
                      className="text-ink-muted hover:text-red-600"
                    >
                      <Trash2 className="h-4 w-4" aria-hidden="true" />
                    </Button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>

      {/* Create / Generate Deck Dialog */}
      <Dialog
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title={createMode === 'ai' ? 'Generate Flashcards from PDFs' : 'Create Manual Deck'}
        description={
          createMode === 'ai'
            ? 'Select one or more Ready PDFs. Every generated card keeps a verified page citation.'
            : 'Create an empty deck and add your own custom study flashcards.'
        }
      >
        <form onSubmit={(e) => void handleCreateSubmit(e)} className="mt-4 space-y-4">
          <div className="flex rounded-lg border border-slate-200 p-1">
            <button
              type="button"
              onClick={() => {
                setCreateMode('ai');
                setFormError(null);
              }}
              className={`flex-1 rounded-md px-3 py-1.5 text-xs font-semibold transition-colors ${
                createMode === 'ai'
                  ? 'bg-brand-600 text-white'
                  : 'text-ink-secondary hover:text-ink'
              }`}
            >
              AI from PDFs
            </button>
            <button
              type="button"
              onClick={() => {
                setCreateMode('manual');
                setFormError(null);
              }}
              className={`flex-1 rounded-md px-3 py-1.5 text-xs font-semibold transition-colors ${
                createMode === 'manual'
                  ? 'bg-brand-600 text-white'
                  : 'text-ink-secondary hover:text-ink'
              }`}
            >
              Manual Deck
            </button>
          </div>

          <div className="space-y-1.5">
            <label htmlFor="deck-title-input" className="block text-sm font-medium text-ink">
              Deck title {createMode === 'ai' ? '(optional)' : ''}
            </label>
            <Input
              id="deck-title-input"
              placeholder={
                createMode === 'ai'
                  ? 'e.g., Cell Biology Midterm'
                  : 'e.g., Organic Chemistry Reactions'
              }
              value={titleInput}
              onChange={(e) => setTitleInput(e.target.value)}
              maxLength={255}
            />
          </div>

          {createMode === 'ai' ? (
            <>
              <div className="space-y-2">
                <span className="block text-sm font-medium text-ink">
                  Source PDFs ({selectedDocIds.length} selected)
                </span>
                {docsQuery.isLoading ? (
                  <p className="text-xs text-ink-muted">Loading ready documents...</p>
                ) : readyDocs.length === 0 ? (
                  <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-800">
                    No Ready PDFs available yet. Upload and process a PDF in{' '}
                    <Link to="/documents" className="font-semibold underline">
                      My Documents
                    </Link>{' '}
                    first, or create a manual deck.
                  </div>
                ) : (
                  <div className="max-h-44 space-y-1.5 overflow-y-auto rounded-lg border border-slate-200 p-2">
                    {readyDocs.map((doc) => {
                      const checked = selectedDocIds.includes(doc.id);
                      return (
                        <label
                          key={doc.id}
                          className="flex cursor-pointer items-center justify-between gap-2 rounded-md px-2 py-1.5 text-sm hover:bg-slate-50"
                        >
                          <span className="flex items-center gap-2 truncate">
                            <input
                              type="checkbox"
                              checked={checked}
                              onChange={() => toggleDocSelection(doc.id)}
                              className="h-4 w-4 rounded border-slate-300 text-brand-600 focus:ring-brand-500"
                            />
                            <span className="truncate font-medium text-ink">{doc.title}</span>
                          </span>
                          <span className="shrink-0 text-xs text-ink-muted">
                            {doc.page_count ?? 1}p
                          </span>
                        </label>
                      );
                    })}
                  </div>
                )}
              </div>

              <div className="space-y-1.5">
                <label htmlFor="card-count-input" className="block text-sm font-medium text-ink">
                  Number of flashcards (1–30)
                </label>
                <div className="flex flex-wrap items-center gap-2">
                  {[5, 8, 12, 20].map((preset) => (
                    <button
                      key={preset}
                      type="button"
                      onClick={() => setCardCount(preset)}
                      className={`rounded-lg border px-3 py-1 text-xs font-medium ${
                        cardCount === preset
                          ? 'border-brand-600 bg-brand-50 text-brand-700'
                          : 'border-slate-200 text-ink-secondary hover:bg-slate-50'
                      }`}
                    >
                      {preset}
                    </button>
                  ))}
                  <Input
                    id="card-count-input"
                    type="number"
                    min={1}
                    max={30}
                    value={cardCount}
                    onChange={(e) => setCardCount(Number(e.target.value) || 1)}
                    className="w-20"
                  />
                </div>
              </div>
            </>
          ) : null}

          {formError ? (
            <p role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700">
              {formError}
            </p>
          ) : null}

          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="outline" onClick={() => setCreateOpen(false)}>
              Cancel
            </Button>
            <Button
              type="submit"
              variant="primary"
              disabled={createDeckMutation.isPending || (createMode === 'ai' && readyDocs.length === 0)}
            >
              {createDeckMutation.isPending
                ? 'Working...'
                : createMode === 'ai'
                  ? 'Generate Flashcards'
                  : 'Create Deck'}
            </Button>
          </div>
        </form>
      </Dialog>

      {/* Delete Deck Confirmation Dialog */}
      <Dialog
        open={Boolean(deleteTarget)}
        onClose={() => setDeleteTarget(null)}
        title="Delete Flashcard Deck?"
        description={
          deleteTarget
            ? `Are you sure you want to delete "${deleteTarget.title}" and its ${deleteTarget.card_count} cards? Your original PDFs will remain untouched in My Documents.`
            : undefined
        }
      >
        <div className="mt-5 flex justify-end gap-2">
          <Button variant="outline" onClick={() => setDeleteTarget(null)}>
            Cancel
          </Button>
          <Button
            variant="danger"
            disabled={deleteDeckMutation.isPending}
            onClick={() => void handleConfirmDelete()}
          >
            {deleteDeckMutation.isPending ? 'Deleting...' : 'Delete Deck'}
          </Button>
        </div>
      </Dialog>
    </div>
  );
}
