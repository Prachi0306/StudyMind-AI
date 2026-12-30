import {
  ArrowLeft,
  BookOpen,
  Edit3,
  FileText,
  Loader2,
  Play,
  Plus,
  Sparkles,
  Trash2,
} from 'lucide-react';
import { useMemo, useState, type FormEvent } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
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
import { Dialog } from '@/components/ui/Dialog';
import { EmptyState } from '@/components/ui/EmptyState';
import { ErrorState } from '@/components/ui/ErrorState';
import { Input } from '@/components/ui/Input';
import { LoadingState } from '@/components/ui/LoadingState';
import { PageHeader } from '@/components/ui/PageHeader';
import { useToast } from '@/components/ui/useToast';
import { useDocumentsQuery } from '@/lib/api/documents';
import {
  useAddManualCardMutation,
  useDeleteCardMutation,
  useDeleteDeckMutation,
  useFlashcardDeckDetailQuery,
  useFlashcardDecksQuery,
  useGenerateDeckCardsMutation,
  useUpdateCardMutation,
  useUpdateDeckMutation,
} from '@/lib/api/flashcards';
import type { FlashcardItem } from '@/lib/api/types';
import { formatDate } from '@/lib/format';

export function FlashcardDeckPage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const { pushToast } = useToast();

  const deckQuery = useFlashcardDeckDetailQuery(id);
  const allDecksQuery = useFlashcardDecksQuery({ limit: 50 });
  const docsQuery = useDocumentsQuery({ status: 'ready', limit: 50 });

  const updateDeckMutation = useUpdateDeckMutation(id ?? '');
  const generateMoreMutation = useGenerateDeckCardsMutation(id ?? '');
  const deleteDeckMutation = useDeleteDeckMutation();
  const addCardMutation = useAddManualCardMutation(id ?? '');
  const updateCardMutation = useUpdateCardMutation(id ?? '');
  const deleteCardMutation = useDeleteCardMutation(id ?? '');

  const [renameOpen, setRenameOpen] = useState(false);
  const [renameValue, setRenameValue] = useState('');
  const [deleteDeckOpen, setDeleteDeckOpen] = useState(false);

  const [generateOpen, setGenerateOpen] = useState(false);
  const [genDocIds, setGenDocIds] = useState<string[]>([]);
  const [genCount, setGenCount] = useState<number>(5);
  const [genError, setGenError] = useState<string | null>(null);

  const [addOpen, setAddOpen] = useState(false);
  const [newFront, setNewFront] = useState('');
  const [newBack, setNewBack] = useState('');

  const [editTarget, setEditTarget] = useState<FlashcardItem | null>(null);
  const [editFront, setEditFront] = useState('');
  const [editBack, setEditBack] = useState('');
  const [editDeckId, setEditDeckId] = useState('');

  const [deleteCardTarget, setDeleteCardTarget] = useState<FlashcardItem | null>(null);
  const [activeCitation, setActiveCitation] = useState<ActiveCitationTarget | null>(null);

  const deck = deckQuery.data;
  const readyDocs = useMemo(() => docsQuery.data?.items ?? [], [docsQuery.data?.items]);
  const otherDecks = allDecksQuery.data?.items ?? [];

  if (deckQuery.isLoading) {
    return <LoadingState label="Loading flashcard deck..." />;
  }

  if (deckQuery.isError || !deck) {
    return (
      <div className="space-y-4">
        <Link
          to="/flashcards"
          className="inline-flex items-center gap-1.5 text-sm font-medium text-ink-secondary hover:text-ink"
        >
          <ArrowLeft className="h-4 w-4" aria-hidden="true" />
          Back to Flashcards
        </Link>
        <ErrorState
          title="Flashcard deck unavailable"
          message={
            deckQuery.error instanceof Error
              ? deckQuery.error.message
              : 'This deck could not be found.'
          }
          onRetry={() => void deckQuery.refetch()}
        />
      </div>
    );
  }

  const openRenameDialog = () => {
    setRenameValue(deck.title);
    setRenameOpen(true);
  };

  const handleRenameSubmit = async (e: FormEvent) => {
    e.preventDefault();
    const cleaned = renameValue.trim();
    if (!cleaned) return;
    try {
      await updateDeckMutation.mutateAsync({ title: cleaned });
      setRenameOpen(false);
      pushToast({ title: 'Deck renamed', tone: 'success' });
    } catch (err) {
      pushToast({
        title: 'Rename failed',
        description: err instanceof Error ? err.message : 'Could not rename deck.',
        tone: 'error',
      });
    }
  };

  const openGenerateDialog = () => {
    const initialDocs = deck.documents
      .map((d) => d.id)
      .filter((docId) => readyDocs.some((rd) => rd.id === docId));
    const firstReadyDoc = readyDocs[0];
    setGenDocIds(
      initialDocs.length > 0 ? initialDocs : firstReadyDoc ? [firstReadyDoc.id] : []
    );
    setGenError(null);
    setGenerateOpen(true);
  };

  const handleGenerateMore = async (e: FormEvent) => {
    e.preventDefault();
    setGenError(null);
    if (genDocIds.length === 0) {
      setGenError('Select at least one Ready PDF.');
      return;
    }
    try {
      await generateMoreMutation.mutateAsync({
        document_ids: genDocIds,
        card_count: genCount,
        client_request_id: crypto.randomUUID(),
      });
      setGenerateOpen(false);
      pushToast({
        title: 'Generating additional cards',
        description: `Queued ${genCount} new cards from selected PDFs.`,
        tone: 'success',
      });
    } catch (err) {
      setGenError(err instanceof Error ? err.message : 'Generation request failed.');
    }
  };

  const handleAddCard = async (e: FormEvent) => {
    e.preventDefault();
    if (!newFront.trim() || !newBack.trim()) return;
    try {
      await addCardMutation.mutateAsync({
        front_text: newFront.trim(),
        back_text: newBack.trim(),
      });
      setNewFront('');
      setNewBack('');
      setAddOpen(false);
      pushToast({ title: 'Flashcard added', tone: 'success' });
    } catch (err) {
      pushToast({
        title: 'Could not add card',
        description: err instanceof Error ? err.message : 'Failed to create flashcard.',
        tone: 'error',
      });
    }
  };

  const openEditCard = (card: FlashcardItem) => {
    setEditTarget(card);
    setEditFront(card.front_text);
    setEditBack(card.back_text);
    setEditDeckId(card.deck_id);
  };

  const handleSaveCard = async (e: FormEvent) => {
    e.preventDefault();
    if (!editTarget || !editFront.trim() || !editBack.trim()) return;
    try {
      await updateCardMutation.mutateAsync({
        cardId: editTarget.id,
        front_text: editFront.trim(),
        back_text: editBack.trim(),
        deck_id: editDeckId !== editTarget.deck_id ? editDeckId : undefined,
      });
      setEditTarget(null);
      pushToast({
        title: editDeckId !== editTarget.deck_id ? 'Card moved and updated' : 'Card updated',
        description: 'Review schedule preserved.',
        tone: 'success',
      });
    } catch (err) {
      pushToast({
        title: 'Update failed',
        description: err instanceof Error ? err.message : 'Could not update card.',
        tone: 'error',
      });
    }
  };

  const handleDeleteCard = async () => {
    if (!deleteCardTarget) return;
    try {
      await deleteCardMutation.mutateAsync(deleteCardTarget.id);
      setDeleteCardTarget(null);
      pushToast({ title: 'Card deleted', tone: 'success' });
    } catch (err) {
      pushToast({
        title: 'Delete failed',
        description: err instanceof Error ? err.message : 'Could not delete card.',
        tone: 'error',
      });
    }
  };

  const handleDeleteDeck = async () => {
    try {
      await deleteDeckMutation.mutateAsync(deck.id);
      pushToast({ title: 'Deck deleted', tone: 'success' });
      navigate('/flashcards');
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
      <div>
        <Link
          to="/flashcards"
          className="inline-flex items-center gap-1.5 text-sm font-medium text-ink-secondary hover:text-ink"
        >
          <ArrowLeft className="h-4 w-4" aria-hidden="true" />
          Back to Flashcards
        </Link>
      </div>

      <PageHeader
        title={deck.title}
        description={`${deck.card_count} card${deck.card_count === 1 ? '' : 's'} · ${deck.due_count} due now · ${deck.reviewed_count} reviewed`}
        badge={
          deck.generation_status === 'generating' ? (
            <Badge variant="warning" className="gap-1">
              <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />
              Generating cards...
            </Badge>
          ) : deck.generation_status === 'failed' ? (
            <Badge variant="danger">Generation failed</Badge>
          ) : (
            <Badge variant="neutral">Deck</Badge>
          )
        }
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="outline" size="sm" onClick={openRenameDialog}>
              <Edit3 className="h-3.5 w-3.5" aria-hidden="true" />
              Rename
            </Button>
            <Button variant="outline" size="sm" onClick={() => setAddOpen(true)}>
              <Plus className="h-3.5 w-3.5" aria-hidden="true" />
              Add Card
            </Button>
            <Button
              variant="outline"
              size="sm"
              onClick={openGenerateDialog}
              disabled={deck.generation_status === 'generating'}
            >
              <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
              Generate AI Cards
            </Button>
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
                  {deck.due_count > 0 ? `Study Due (${deck.due_count})` : 'Practice All'}
                </Button>
              </Link>
            ) : null}
            <Button
              variant="ghost"
              size="sm"
              onClick={() => setDeleteDeckOpen(true)}
              className="text-red-600 hover:bg-red-50 hover:text-red-700"
            >
              <Trash2 className="h-4 w-4" aria-hidden="true" />
            </Button>
          </div>
        }
      />

      {deck.generation_status === 'generating' ? (
        <div
          role="status"
          className="flex items-center gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900"
        >
          <Loader2 className="h-4 w-4 shrink-0 animate-spin" aria-hidden="true" />
          <span>
            Generating grounded flashcards from your selected PDFs. This page refreshes automatically.
          </span>
        </div>
      ) : null}

      {deck.generation_status === 'failed' && deck.generation_failure_message ? (
        <ErrorState
          title="Flashcard generation did not complete"
          message={deck.generation_failure_message}
          onRetry={openGenerateDialog}
        />
      ) : null}

      {deck.documents.length > 0 ? (
        <div className="flex flex-wrap items-center gap-2 text-xs text-ink-secondary">
          <span className="font-medium text-ink">Linked sources:</span>
          {deck.documents.map((doc) => (
            <Badge key={doc.id} variant="neutral" className="gap-1">
              <FileText className="h-3 w-3" aria-hidden="true" />
              {doc.title}
            </Badge>
          ))}
        </div>
      ) : null}

      <div className={`grid gap-6 ${activeCitation ? 'lg:grid-cols-12' : ''}`}>
        <div className={activeCitation ? 'lg:col-span-7' : ''}>
          <Card>
            <CardHeader>
              <CardTitle>Flashcards ({deck.cards.length})</CardTitle>
              <CardDescription>
                Review source citations, edit content without losing SM-2 history, or move cards between decks.
              </CardDescription>
            </CardHeader>
            <CardContent>
              {deck.cards.length === 0 ? (
                <EmptyState
                  icon={<BookOpen className="h-5 w-5" aria-hidden="true" />}
                  title="No cards in this deck yet"
                  description="Add cards manually or generate grounded flashcards from your Ready PDFs."
                  action={
                    <div className="flex flex-wrap justify-center gap-2">
                      <Button variant="primary" size="sm" onClick={() => setAddOpen(true)}>
                        <Plus className="h-4 w-4" aria-hidden="true" />
                        Add Manual Card
                      </Button>
                      <Button variant="outline" size="sm" onClick={openGenerateDialog}>
                        <Sparkles className="h-4 w-4" aria-hidden="true" />
                        Generate AI Cards
                      </Button>
                    </div>
                  }
                />
              ) : (
                <ul className="space-y-3">
                  {deck.cards.map((card, index) => (
                    <li
                      key={card.id}
                      className="rounded-xl border border-slate-200 bg-surface p-4 space-y-2.5"
                    >
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <span className="rounded-md bg-slate-100 px-2 py-0.5 text-xs font-semibold text-ink-secondary tabular-nums">
                            #{index + 1}
                          </span>
                          <Badge variant={card.source_type === 'ai' ? 'brand' : 'neutral'}>
                            {card.source_type === 'ai' ? 'PDF Grounded' : 'Manual'}
                          </Badge>
                          <Badge variant={card.is_due ? 'warning' : 'success'}>
                            {card.is_due
                              ? 'Due now'
                              : `In ${card.interval_days}d · EF ${card.ease_factor.toFixed(2)}`}
                          </Badge>
                        </div>
                        <div className="flex items-center gap-1">
                          <Button
                            variant="ghost"
                            size="sm"
                            aria-label={`Edit card ${index + 1}`}
                            onClick={() => openEditCard(card)}
                          >
                            <Edit3 className="h-3.5 w-3.5" aria-hidden="true" />
                          </Button>
                          <Button
                            variant="ghost"
                            size="sm"
                            aria-label={`Delete card ${index + 1}`}
                            onClick={() => setDeleteCardTarget(card)}
                            className="text-ink-muted hover:text-red-600"
                          >
                            <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                          </Button>
                        </div>
                      </div>

                      <div className="space-y-1.5">
                        <p className="text-sm font-semibold text-ink">{card.front_text}</p>
                        <p className="text-sm leading-relaxed text-ink-secondary">{card.back_text}</p>
                      </div>

                      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-2 text-xs text-ink-muted">
                        <div className="flex flex-wrap items-center gap-2">
                          {card.page_number ? (
                            card.source_unavailable ? (
                              <span className="rounded-md bg-slate-100 px-2 py-0.5 text-ink-muted">
                                Source unavailable (PDF deleted · p. {card.page_number})
                              </span>
                            ) : (
                              <button
                                type="button"
                                onClick={() =>
                                  setActiveCitation({
                                    documentId: card.document_id,
                                    documentTitle: card.document_title,
                                    pageNumber: card.page_number ?? 1,
                                    snippet: card.snippet,
                                    sourceUnavailable: card.source_unavailable,
                                  })
                                }
                                className="inline-flex items-center gap-1 rounded-md border border-brand-200 bg-brand-50 px-2 py-0.5 font-medium text-brand-700 hover:bg-brand-100"
                              >
                                <FileText className="h-3 w-3" aria-hidden="true" />
                                {card.document_title ?? 'Source PDF'} · p. {card.page_number}
                              </button>
                            )
                          ) : null}
                        </div>
                        <span>
                          Reps: {card.repetitions} · Due {formatDate(card.due_at)}
                        </span>
                      </div>
                    </li>
                  ))}
                </ul>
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

      {/* Rename Deck Dialog */}
      <Dialog
        open={renameOpen}
        onClose={() => setRenameOpen(false)}
        title="Rename Flashcard Deck"
      >
        <form onSubmit={(e) => void handleRenameSubmit(e)} className="mt-4 space-y-4">
          <div className="space-y-1.5">
            <label htmlFor="rename-deck-input" className="block text-sm font-medium text-ink">
              Deck title
            </label>
            <Input
              id="rename-deck-input"
              value={renameValue}
              onChange={(e) => setRenameValue(e.target.value)}
              maxLength={255}
              required
            />
          </div>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => setRenameOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" variant="primary" disabled={updateDeckMutation.isPending}>
              {updateDeckMutation.isPending ? 'Saving...' : 'Save Title'}
            </Button>
          </div>
        </form>
      </Dialog>

      {/* Add Manual Card Dialog */}
      <Dialog
        open={addOpen}
        onClose={() => setAddOpen(false)}
        title="Add Manual Flashcard"
        description="Manual cards do not require PDF citations."
      >
        <form onSubmit={(e) => void handleAddCard(e)} className="mt-4 space-y-4">
          <div className="space-y-1.5">
            <label htmlFor="new-card-front" className="block text-sm font-medium text-ink">
              Front (Question / Prompt)
            </label>
            <textarea
              id="new-card-front"
              rows={3}
              required
              maxLength={2000}
              value={newFront}
              onChange={(e) => setNewFront(e.target.value)}
              placeholder="e.g., What is the rate-limiting enzyme of glycolysis?"
              className="w-full rounded-xl border border-slate-200 bg-surface px-3 py-2 text-sm text-ink placeholder:text-ink-muted focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-500/20"
            />
          </div>
          <div className="space-y-1.5">
            <label htmlFor="new-card-back" className="block text-sm font-medium text-ink">
              Back (Answer)
            </label>
            <textarea
              id="new-card-back"
              rows={4}
              required
              maxLength={4000}
              value={newBack}
              onChange={(e) => setNewBack(e.target.value)}
              placeholder="e.g., Phosphofructokinase-1 (PFK-1), allosterically activated by F2,6BP."
              className="w-full rounded-xl border border-slate-200 bg-surface px-3 py-2 text-sm text-ink placeholder:text-ink-muted focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-500/20"
            />
          </div>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => setAddOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" variant="primary" disabled={addCardMutation.isPending}>
              {addCardMutation.isPending ? 'Adding...' : 'Add Card'}
            </Button>
          </div>
        </form>
      </Dialog>

      {/* Edit / Move Card Dialog */}
      <Dialog
        open={Boolean(editTarget)}
        onClose={() => setEditTarget(null)}
        title="Edit Flashcard"
        description="Your SM-2 spaced repetition interval and review history are preserved."
      >
        <form onSubmit={(e) => void handleSaveCard(e)} className="mt-4 space-y-4">
          <div className="space-y-1.5">
            <label htmlFor="edit-card-front" className="block text-sm font-medium text-ink">
              Front
            </label>
            <textarea
              id="edit-card-front"
              rows={3}
              required
              maxLength={2000}
              value={editFront}
              onChange={(e) => setEditFront(e.target.value)}
              className="w-full rounded-xl border border-slate-200 bg-surface px-3 py-2 text-sm text-ink focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-500/20"
            />
          </div>
          <div className="space-y-1.5">
            <label htmlFor="edit-card-back" className="block text-sm font-medium text-ink">
              Back
            </label>
            <textarea
              id="edit-card-back"
              rows={4}
              required
              maxLength={4000}
              value={editBack}
              onChange={(e) => setEditBack(e.target.value)}
              className="w-full rounded-xl border border-slate-200 bg-surface px-3 py-2 text-sm text-ink focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-500/20"
            />
          </div>
          {otherDecks.length > 1 ? (
            <div className="space-y-1.5">
              <label htmlFor="move-card-deck" className="block text-sm font-medium text-ink">
                Deck
              </label>
              <select
                id="move-card-deck"
                value={editDeckId}
                onChange={(e) => setEditDeckId(e.target.value)}
                className="w-full rounded-xl border border-slate-200 bg-surface px-3 py-2 text-sm text-ink focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-500/20"
              >
                {otherDecks.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.title}
                  </option>
                ))}
              </select>
            </div>
          ) : null}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => setEditTarget(null)}>
              Cancel
            </Button>
            <Button type="submit" variant="primary" disabled={updateCardMutation.isPending}>
              {updateCardMutation.isPending ? 'Saving...' : 'Save Changes'}
            </Button>
          </div>
        </form>
      </Dialog>

      {/* Generate More Cards Dialog */}
      <Dialog
        open={generateOpen}
        onClose={() => setGenerateOpen(false)}
        title="Generate Additional AI Flashcards"
        description="Append new grounded cards from your Ready PDFs into this deck."
      >
        <form onSubmit={(e) => void handleGenerateMore(e)} className="mt-4 space-y-4">
          {readyDocs.length === 0 ? (
            <p className="text-sm text-ink-secondary">
              No Ready PDFs found. Upload and process a PDF in My Documents first.
            </p>
          ) : (
            <div className="max-h-44 space-y-1.5 overflow-y-auto rounded-lg border border-slate-200 p-2">
              {readyDocs.map((doc) => {
                const checked = genDocIds.includes(doc.id);
                return (
                  <label
                    key={doc.id}
                    className="flex cursor-pointer items-center gap-2 rounded-md px-2 py-1.5 text-sm hover:bg-slate-50"
                  >
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={() =>
                        setGenDocIds((prev) =>
                          prev.includes(doc.id)
                            ? prev.filter((x) => x !== doc.id)
                            : [...prev, doc.id]
                        )
                      }
                      className="h-4 w-4 rounded border-slate-300 text-brand-600 focus:ring-brand-500"
                    />
                    <span className="truncate font-medium text-ink">{doc.title}</span>
                  </label>
                );
              })}
            </div>
          )}
          <div className="space-y-1.5">
            <label htmlFor="gen-more-count" className="block text-sm font-medium text-ink">
              Cards to generate (1–30)
            </label>
            <Input
              id="gen-more-count"
              type="number"
              min={1}
              max={30}
              value={genCount}
              onChange={(e) => setGenCount(Number(e.target.value) || 1)}
            />
          </div>
          {genError ? (
            <p role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700">
              {genError}
            </p>
          ) : null}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => setGenerateOpen(false)}>
              Cancel
            </Button>
            <Button
              type="submit"
              variant="primary"
              disabled={generateMoreMutation.isPending || readyDocs.length === 0}
            >
              {generateMoreMutation.isPending ? 'Generating...' : 'Generate Cards'}
            </Button>
          </div>
        </form>
      </Dialog>

      {/* Delete Card Confirmation */}
      <Dialog
        open={Boolean(deleteCardTarget)}
        onClose={() => setDeleteCardTarget(null)}
        title="Delete Flashcard?"
        description="This removes the flashcard and its review history permanently."
      >
        <div className="mt-5 flex justify-end gap-2">
          <Button variant="outline" onClick={() => setDeleteCardTarget(null)}>
            Cancel
          </Button>
          <Button
            variant="danger"
            disabled={deleteCardMutation.isPending}
            onClick={() => void handleDeleteCard()}
          >
            {deleteCardMutation.isPending ? 'Deleting...' : 'Delete Card'}
          </Button>
        </div>
      </Dialog>

      {/* Delete Deck Confirmation */}
      <Dialog
        open={deleteDeckOpen}
        onClose={() => setDeleteDeckOpen(false)}
        title="Delete Flashcard Deck?"
        description={`Delete "${deck.title}"? Source PDFs in My Documents will not be affected.`}
      >
        <div className="mt-5 flex justify-end gap-2">
          <Button variant="outline" onClick={() => setDeleteDeckOpen(false)}>
            Cancel
          </Button>
          <Button
            variant="danger"
            disabled={deleteDeckMutation.isPending}
            onClick={() => void handleDeleteDeck()}
          >
            {deleteDeckMutation.isPending ? 'Deleting...' : 'Delete Deck'}
          </Button>
        </div>
      </Dialog>
    </div>
  );
}
