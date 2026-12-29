import {
  AlertCircle,
  ArrowLeft,
  BookOpen,
  Check,
  FileText,
  Loader2,
  MessageSquarePlus,
  MessageSquareText,
  PanelLeft,
  RefreshCw,
  Send,
  Trash2,
} from 'lucide-react';
import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import {
  PdfSourceViewer,
  type ActiveCitationTarget,
} from '@/components/chat/PdfSourceViewer';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Dialog } from '@/components/ui/Dialog';
import { EmptyState } from '@/components/ui/EmptyState';
import { ErrorState } from '@/components/ui/ErrorState';
import { LoadingState } from '@/components/ui/LoadingState';
import { PageHeader } from '@/components/ui/PageHeader';
import { useToast } from '@/components/ui/useToast';
import { ApiClientError } from '@/lib/api/client';
import {
  useConversationsQuery,
  useConversationQuery,
  useCreateConversationMutation,
  useDeleteConversationMutation,
  useSendMessageMutation,
  useUpdateConversationMutation,
} from '@/lib/api/conversations';
import { useDocumentsQuery } from '@/lib/api/documents';
import { useSystemStatus } from '@/lib/api/system';
import type { CitationItem, ConversationSummary } from '@/lib/api/types';
import { cn } from '@/lib/cn';

function newClientRequestId(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  return `req-${Date.now()}-${Math.random().toString(16).slice(2, 10)}`;
}

function citationToTarget(c: CitationItem): ActiveCitationTarget {
  return {
    documentId: c.document_id,
    documentTitle: c.document_title,
    pageNumber: c.page_number,
    snippet: c.snippet,
    sourceUnavailable: c.source_unavailable,
  };
}

export function ChatWorkspacePage() {
  const { id: routeConversationId } = useParams<{ id?: string }>();
  const navigate = useNavigate();
  const { pushToast } = useToast();
  const {
    data: systemData,
    isLoading: statusLoading,
    isError: statusIsError,
    error: statusError,
    refetch: refetchStatus,
    isWakingUp,
  } = useSystemStatus();

  const conversationsQuery = useConversationsQuery({ limit: 50 });
  const detailQuery = useConversationQuery(routeConversationId);
  const readyDocsQuery = useDocumentsQuery({ status: 'ready', limit: 100 });

  const createConversationMutation = useCreateConversationMutation();
  const updateConversationMutation = useUpdateConversationMutation(
    routeConversationId ?? ''
  );
  const deleteConversationMutation = useDeleteConversationMutation();
  const sendMessageMutation = useSendMessageMutation(routeConversationId ?? '');

  const [questionDraft, setQuestionDraft] = useState('');
  const [failedSubmission, setFailedSubmission] = useState<{
    question: string;
    clientRequestId: string;
    error: string;
  } | null>(null);
  const [activeCitation, setActiveCitation] = useState<ActiveCitationTarget | null>(null);
  const [mobileConversationsOpen, setMobileConversationsOpen] = useState(false);
  const [mobileSourceOpen, setMobileSourceOpen] = useState(false);
  const [docSelectorOpen, setDocSelectorOpen] = useState(false);
  const [docSelectorMode, setDocSelectorMode] = useState<'new' | 'edit'>('new');
  const [selectedDocIdsDraft, setSelectedDocIdsDraft] = useState<string[]>([]);
  const [deletingConv, setDeletingConv] = useState<ConversationSummary | null>(null);

  const messageEndRef = useRef<HTMLDivElement>(null);

  const maxChars = systemData?.limits.max_question_chars ?? 2000;
  const maxDocs = systemData?.limits.max_selected_docs ?? 5;
  const readyDocs = readyDocsQuery.data?.items ?? [];
  const activeConversation = detailQuery.data;

  // Reset active citation, failed draft, and mobile drawer when switching conversations
  useEffect(() => {
    setActiveCitation(null);
    setFailedSubmission(null);
    setMobileSourceOpen(false);
  }, [routeConversationId]);

  useEffect(() => {
    if (activeConversation?.messages.length) {
      messageEndRef.current?.scrollIntoView?.({ behavior: 'smooth', block: 'nearest' });
    }
  }, [activeConversation?.messages.length]);

  const openDocumentSelector = () => {
    if (routeConversationId && activeConversation) {
      setDocSelectorMode('edit');
      setSelectedDocIdsDraft(
        activeConversation.documents.filter((d) => !d.is_deleted).map((d) => d.id)
      );
    } else {
      setDocSelectorMode('new');
      setSelectedDocIdsDraft([]);
    }
    setDocSelectorOpen(true);
  };

  const openNewChatSelector = () => {
    setDocSelectorMode('new');
    setSelectedDocIdsDraft([]);
    setMobileConversationsOpen(false);
    setDocSelectorOpen(true);
  };

  const toggleDocSelection = (docId: string) => {
    setSelectedDocIdsDraft((prev) => {
      if (prev.includes(docId)) {
        return prev.filter((item) => item !== docId);
      }
      if (prev.length >= maxDocs) {
        pushToast({
          title: `Maximum ${maxDocs} PDFs allowed`,
          description: `You can select up to ${maxDocs} Ready documents per conversation.`,
          tone: 'error',
        });
        return prev;
      }
      return [...prev, docId];
    });
  };

  const handleSaveDocumentSelection = async () => {
    if (selectedDocIdsDraft.length === 0) return;
    try {
      if (docSelectorMode === 'edit' && routeConversationId && activeConversation) {
        await updateConversationMutation.mutateAsync({
          document_ids: selectedDocIdsDraft,
        });
        pushToast({
          title: 'Documents updated',
          description: 'Conversation retrieval scope updated cleanly.',
          tone: 'success',
        });
        setDocSelectorOpen(false);
      } else {
        const created = await createConversationMutation.mutateAsync({
          document_ids: selectedDocIdsDraft,
        });
        setDocSelectorOpen(false);
        setMobileConversationsOpen(false);
        navigate(`/chat/${created.id}`);
      }
    } catch (err) {
      pushToast({
        title: 'Could not update selected PDFs',
        description:
          err instanceof ApiClientError
            ? err.message
            : 'Please ensure all selected documents are Ready.',
        tone: 'error',
      });
    }
  };

  const submitQuestion = async (questionText: string, requestId: string) => {
    if (!routeConversationId) return;
    setFailedSubmission(null);
    try {
      const response = await sendMessageMutation.mutateAsync({
        question: questionText,
        client_request_id: requestId,
      });
      setQuestionDraft('');
      const firstCitation = response.assistant_message.citations[0];
      if (firstCitation) {
        setActiveCitation(citationToTarget(firstCitation));
      }
    } catch (err) {
      const msg =
        err instanceof ApiClientError
          ? err.message
          : 'Unable to generate an answer right now.';
      setFailedSubmission({
        question: questionText,
        clientRequestId: requestId,
        error: msg,
      });
    }
  };

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const trimmed = questionDraft.trim();
    if (!trimmed || !routeConversationId || sendMessageMutation.isPending) return;
    void submitQuestion(trimmed, newClientRequestId());
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      const trimmed = questionDraft.trim();
      if (trimmed && routeConversationId && !sendMessageMutation.isPending) {
        void submitQuestion(trimmed, newClientRequestId());
      }
    }
  };

  const handleSelectCitation = (citation: CitationItem) => {
    setActiveCitation(citationToTarget(citation));
    if (typeof window !== 'undefined' && window.innerWidth < 1280) {
      setMobileSourceOpen(true);
    }
  };

  const confirmDeleteConversation = async () => {
    if (!deletingConv) return;
    const deletedId = deletingConv.id;
    try {
      await deleteConversationMutation.mutateAsync(deletedId);
      pushToast({
        title: 'Conversation deleted',
        description: `"${deletingConv.title}" was deleted. Your uploaded PDFs were kept.`,
        tone: 'success',
      });
      setDeletingConv(null);
      if (routeConversationId === deletedId) {
        navigate('/chat/new', { replace: true });
      }
    } catch (err) {
      pushToast({
        title: 'Delete failed',
        description:
          err instanceof ApiClientError ? err.message : 'Could not delete conversation.',
        tone: 'error',
      });
    }
  };

  const renderConversationSidebarItems = () => {
    const items = conversationsQuery.data?.items ?? [];
    if (conversationsQuery.isLoading) {
      return (
        <div className="py-4 text-center text-xs text-ink-muted">
          Loading conversations...
        </div>
      );
    }
    if (conversationsQuery.isError) {
      return (
        <div className="rounded-lg border border-rose-200 bg-rose-50/70 p-3 text-xs text-rose-700">
          Failed to load conversations.
        </div>
      );
    }
    if (items.length === 0) {
      return (
        <div className="mt-3 rounded-lg border border-dashed border-slate-200 bg-slate-50/70 p-4 text-center">
          <p className="text-xs font-medium text-ink">No conversations yet</p>
          <p className="mt-1 text-[11px] text-ink-muted">
            Start a new study chat and choose one or more Ready PDFs.
          </p>
        </div>
      );
    }

    return (
      <ul className="mt-2 space-y-1">
        {items.map((conv) => {
          const isActive = conv.id === routeConversationId;
          return (
            <li
              key={conv.id}
              className={cn(
                'group flex items-center justify-between gap-1 rounded-lg border px-2.5 py-2 transition-colors',
                isActive
                  ? 'border-brand-200 bg-brand-50/80 text-brand-800'
                  : 'border-transparent hover:border-slate-200 hover:bg-slate-50'
              )}
            >
              <Link
                to={`/chat/${conv.id}`}
                onClick={() => setMobileConversationsOpen(false)}
                className="min-w-0 flex-1"
              >
                <p className="truncate text-xs font-semibold text-ink">{conv.title}</p>
                <p className="mt-0.5 truncate text-[11px] text-ink-muted">
                  {conv.documents.length} PDF{conv.documents.length === 1 ? '' : 's'} ·{' '}
                  {conv.message_count} msg{conv.message_count === 1 ? '' : 's'}
                </p>
              </Link>
              <Button
                variant="ghost"
                size="icon"
                aria-label={`Delete conversation ${conv.title}`}
                onClick={() => setDeletingConv(conv)}
                className="h-7 w-7 shrink-0 text-ink-muted hover:text-rose-700"
              >
                <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
              </Button>
            </li>
          );
        })}
      </ul>
    );
  };

  return (
    <div className="space-y-5">
      <PageHeader
        title="AI Study Chat"
        description="Ask grounded questions across one or more Ready PDFs with verifiable page citations."
        badge={<Badge variant="brand">Grounded RAG Active</Badge>}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              onClick={() => setMobileConversationsOpen(true)}
              className="lg:hidden"
            >
              <PanelLeft className="h-4 w-4" aria-hidden="true" />
              Conversations
            </Button>
            <Button
              variant="outline"
              size="sm"
              onClick={() => setMobileSourceOpen(true)}
              className="xl:hidden"
            >
              <BookOpen className="h-4 w-4" aria-hidden="true" />
              Citations &amp; PDF
            </Button>
          </div>
        }
      />

      {statusLoading ? (
        <LoadingState
          label="Initializing chat workspace..."
          isWakingUp={isWakingUp}
        />
      ) : statusIsError ? (
        <ErrorState
          title="Chat workspace unavailable"
          message={
            statusError instanceof Error
              ? statusError.message
              : 'Unable to connect to the FastAPI backend.'
          }
          onRetry={() => void refetchStatus()}
        />
      ) : (
        <div className="grid min-h-[580px] gap-4 lg:grid-cols-[250px_1fr] xl:grid-cols-[250px_1fr_360px]">
          {/* Desktop conversation sidebar */}
          <aside
            aria-label="Conversations list"
            className="hidden flex-col rounded-xl border border-slate-200 bg-surface p-3 lg:flex"
          >
            <Button
              variant="primary"
              size="sm"
              onClick={openNewChatSelector}
              className="w-full justify-start"
            >
              <MessageSquarePlus className="h-4 w-4" aria-hidden="true" />
              New Study Chat
            </Button>

            <div className="mt-4 flex-1 overflow-y-auto">
              <p className="px-2 text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
                Saved Conversations
              </p>
              {renderConversationSidebarItems()}
            </div>
          </aside>

          {/* Main chat area */}
          <section
            aria-label="Chat workspace"
            className="flex min-h-[580px] flex-col rounded-xl border border-slate-200 bg-surface"
          >
            {/* Multi-PDF selection bar */}
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-4 py-3">
              <div className="flex min-w-0 flex-wrap items-center gap-2">
                <FileText className="h-4 w-4 shrink-0 text-ink-muted" aria-hidden="true" />
                <span className="text-xs font-medium text-ink-secondary">
                  Selected PDFs:{' '}
                  <strong className="text-ink">
                    {activeConversation ? activeConversation.documents.length : 0} / {maxDocs}
                  </strong>
                </span>
                {activeConversation?.documents.map((doc) => (
                  <Badge
                    key={doc.id}
                    variant={doc.is_deleted ? 'warning' : 'neutral'}
                    className="max-w-[180px] truncate"
                  >
                    {doc.title}
                    {doc.is_deleted ? ' (deleted)' : ''}
                  </Badge>
                ))}
              </div>
              <Button variant="outline" size="sm" onClick={openDocumentSelector}>
                Select Documents
              </Button>
            </div>

            {/* Message viewport */}
            <div className="flex-1 overflow-y-auto p-4 sm:p-5">
              {!routeConversationId ? (
                <div className="flex h-full items-center justify-center">
                  <EmptyState
                    icon={<MessageSquareText className="h-5 w-5" aria-hidden="true" />}
                    title="Start a multi-PDF study conversation"
                    description={`Select 1 to ${maxDocs} Ready PDFs to create a grounded conversation. Answers cite exact source pages and decline when evidence is missing.`}
                    action={
                      <Button variant="primary" onClick={openDocumentSelector}>
                        <MessageSquarePlus className="h-4 w-4" aria-hidden="true" />
                        Select Ready PDFs
                      </Button>
                    }
                    className="w-full max-w-lg"
                  />
                </div>
              ) : detailQuery.isLoading ? (
                <LoadingState label="Loading conversation history..." />
              ) : detailQuery.isError ? (
                <ErrorState
                  title="Could not open conversation"
                  message={
                    detailQuery.error instanceof Error
                      ? detailQuery.error.message
                      : 'This conversation may have been deleted.'
                  }
                  onRetry={() => void detailQuery.refetch()}
                />
              ) : activeConversation && activeConversation.messages.length === 0 ? (
                <div className="flex h-full items-center justify-center">
                  <EmptyState
                    icon={<MessageSquareText className="h-5 w-5" aria-hidden="true" />}
                    title={activeConversation.title}
                    description="Ask your first question below. Retrieval is restricted strictly to the selected documents for this conversation."
                    className="w-full max-w-lg"
                  />
                </div>
              ) : (
                <div className="space-y-4">
                  {activeConversation?.messages.map((msg) => {
                    const isUser = msg.role === 'user';
                    const isRefused = !isUser && msg.status === 'refused';
                    return (
                      <article
                        key={msg.id}
                        aria-label={isUser ? 'Your question' : 'Assistant answer'}
                        className={cn(
                          'flex flex-col gap-2',
                          isUser ? 'items-end' : 'items-start'
                        )}
                      >
                        <div
                          className={cn(
                            'max-w-[90%] rounded-2xl px-4 py-3 text-sm leading-relaxed sm:max-w-[85%]',
                            isUser
                              ? 'bg-brand-600 text-white'
                              : isRefused
                                ? 'border border-amber-200 bg-amber-50/70 text-ink'
                                : 'border border-slate-200 bg-slate-50/90 text-ink'
                          )}
                        >
                          {isRefused ? (
                            <div className="mb-1.5">
                              <Badge variant="warning">Insufficient Evidence</Badge>
                            </div>
                          ) : null}
                          <p className="whitespace-pre-wrap break-words">{msg.content}</p>
                        </div>

                        {!isUser && msg.citations.length > 0 ? (
                          <div
                            aria-label="Verified citations"
                            className="flex max-w-[90%] flex-wrap gap-1.5"
                          >
                            {msg.citations.map((cit) => (
                              <button
                                key={cit.id}
                                type="button"
                                onClick={() => handleSelectCitation(cit)}
                                className={cn(
                                  'inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs font-medium transition-colors',
                                  cit.source_unavailable
                                    ? 'border-amber-200 bg-amber-50 text-amber-800 hover:bg-amber-100'
                                    : 'border-brand-200 bg-brand-50/70 text-brand-700 hover:bg-brand-100'
                                )}
                              >
                                <BookOpen className="h-3 w-3 shrink-0" aria-hidden="true" />
                                <span className="max-w-[160px] truncate">
                                  {cit.document_title ?? 'Source'}
                                </span>
                                <span className="font-semibold">p. {cit.page_number}</span>
                              </button>
                            ))}
                          </div>
                        ) : null}
                      </article>
                    );
                  })}

                  {sendMessageMutation.isPending ? (
                    <div className="flex items-center gap-2 text-xs text-ink-secondary">
                      <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                      Searching selected PDFs and generating a cited answer...
                    </div>
                  ) : null}

                  <div ref={messageEndRef} />
                </div>
              )}
            </div>

            {failedSubmission ? (
              <div
                role="alert"
                className="mx-4 mb-2 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-800"
              >
                <div className="flex items-center gap-2">
                  <AlertCircle className="h-4 w-4 shrink-0 text-rose-600" aria-hidden="true" />
                  <span>{failedSubmission.error}</span>
                </div>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={sendMessageMutation.isPending}
                  onClick={() =>
                    void submitQuestion(
                      failedSubmission.question,
                      failedSubmission.clientRequestId
                    )
                  }
                >
                  <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                  Retry
                </Button>
              </div>
            ) : null}

            {/* Message composer */}
            <form
              onSubmit={handleSubmit}
              className="border-t border-slate-200 bg-slate-50/50 p-3 sm:p-4"
            >
              <label htmlFor="chat-question-input" className="sr-only">
                Ask a question about your selected PDFs
              </label>
              <textarea
                id="chat-question-input"
                rows={3}
                maxLength={maxChars}
                value={questionDraft}
                onChange={(e) => setQuestionDraft(e.target.value)}
                onKeyDown={handleKeyDown}
                disabled={sendMessageMutation.isPending}
                placeholder={
                  routeConversationId
                    ? 'Ask a question grounded in your selected study PDFs...'
                    : 'Select Ready PDFs above to start asking questions...'
                }
                className="w-full resize-none rounded-xl border border-slate-200 bg-surface px-3.5 py-2.5 text-sm text-ink placeholder:text-ink-muted focus-visible:border-brand-600 disabled:opacity-60"
              />
              <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2">
                <span className="text-xs text-ink-muted tabular-nums">
                  {questionDraft.length} / {maxChars} characters
                </span>

                <Button
                  type="submit"
                  disabled={
                    !routeConversationId ||
                    !questionDraft.trim() ||
                    sendMessageMutation.isPending
                  }
                >
                  {sendMessageMutation.isPending ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                  ) : (
                    <Send className="h-3.5 w-3.5" aria-hidden="true" />
                  )}
                  {sendMessageMutation.isPending ? 'Generating...' : 'Send'}
                </Button>
              </div>
            </form>
          </section>

          {/* Desktop citation & PDF viewer */}
          <aside
            aria-label="Citations and PDF viewer"
            className="hidden min-h-[580px] flex-col rounded-xl border border-slate-200 bg-surface p-4 xl:flex"
          >
            <div className="mb-3 flex items-center justify-between border-b border-slate-200 pb-3">
              <h2 className="text-sm font-semibold text-ink">Citations &amp; PDF Source</h2>
              <Badge variant="neutral">Page Viewer</Badge>
            </div>
            {!mobileSourceOpen ? <PdfSourceViewer target={activeCitation} /> : null}
          </aside>
        </div>
      )}

      {/* Multi-PDF selection modal */}
      <Dialog
        open={docSelectorOpen}
        onClose={() => setDocSelectorOpen(false)}
        title="Select Study Documents"
        description={`Choose 1 to ${maxDocs} Ready PDFs to scope retrieval for this conversation.`}
      >
        {readyDocsQuery.isLoading ? (
          <LoadingState label="Loading Ready documents..." />
        ) : readyDocs.length === 0 ? (
          <EmptyState
            icon={<FileText className="h-5 w-5" aria-hidden="true" />}
            title="No Ready PDFs available yet"
            description="Upload a study PDF and wait until extraction & indexing finish before starting a conversation."
            action={
              <Link to="/documents" onClick={() => setDocSelectorOpen(false)}>
                <Button variant="primary" size="sm">
                  Go to My Documents
                </Button>
              </Link>
            }
          />
        ) : (
          <div className="space-y-4">
            <ul className="max-h-72 space-y-2 overflow-y-auto pr-1">
              {readyDocs.map((doc) => {
                const checked = selectedDocIdsDraft.includes(doc.id);
                return (
                  <li key={doc.id}>
                    <button
                      type="button"
                      role="checkbox"
                      aria-checked={checked}
                      onClick={() => toggleDocSelection(doc.id)}
                      className={cn(
                        'flex w-full items-center justify-between gap-3 rounded-xl border px-3.5 py-2.5 text-left transition-colors',
                        checked
                          ? 'border-brand-500 bg-brand-50/70'
                          : 'border-slate-200 bg-surface hover:bg-slate-50'
                      )}
                    >
                      <div className="min-w-0">
                        <p className="truncate text-sm font-medium text-ink">
                          {doc.title}
                        </p>
                        <p className="text-xs text-ink-muted">
                          {doc.page_count ?? '?'} pages · {doc.chunk_count} chunks
                        </p>
                      </div>
                      <span
                        className={cn(
                          'flex h-5 w-5 shrink-0 items-center justify-center rounded border',
                          checked
                            ? 'border-brand-600 bg-brand-600 text-white'
                            : 'border-slate-300 bg-white'
                        )}
                      >
                        {checked ? <Check className="h-3.5 w-3.5" aria-hidden="true" /> : null}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>

            <div className="flex items-center justify-between border-t border-slate-200 pt-3">
              <span className="text-xs text-ink-secondary">
                {selectedDocIdsDraft.length} / {maxDocs} selected
              </span>
              <div className="flex gap-2">
                <Button variant="outline" onClick={() => setDocSelectorOpen(false)}>
                  Cancel
                </Button>
                <Button
                  variant="primary"
                  disabled={
                    selectedDocIdsDraft.length === 0 ||
                    createConversationMutation.isPending ||
                    updateConversationMutation.isPending
                  }
                  onClick={() => void handleSaveDocumentSelection()}
                >
                  {createConversationMutation.isPending ||
                  updateConversationMutation.isPending
                    ? 'Saving...'
                    : docSelectorMode === 'edit'
                      ? 'Update Selection'
                      : 'Start Conversation'}
                </Button>
              </div>
            </div>
          </div>
        )}
      </Dialog>

      {/* Mobile conversation drawer */}
      <Dialog
        open={mobileConversationsOpen}
        onClose={() => setMobileConversationsOpen(false)}
        title="Conversations"
        description="Switch threads or start a new multi-PDF conversation."
      >
        <div className="space-y-3">
          <Button
            variant="primary"
            size="sm"
            onClick={openNewChatSelector}
            className="w-full justify-center"
          >
            <MessageSquarePlus className="h-4 w-4" aria-hidden="true" />
            New Study Chat
          </Button>
          <div className="max-h-80 overflow-y-auto">
            {renderConversationSidebarItems()}
          </div>
        </div>
      </Dialog>

      {/* Narrow-screen full-screen citation/PDF view with back action */}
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
              Back to chat
            </Button>
            <Badge variant="brand">PDF Source</Badge>
          </div>
          <div className="flex flex-1 flex-col overflow-y-auto p-4">
            <PdfSourceViewer target={activeCitation} />
          </div>
        </div>
      ) : null}

      {/* Conversation deletion confirmation */}
      <Dialog
        open={deletingConv !== null}
        onClose={() => setDeletingConv(null)}
        title="Delete conversation?"
        description={
          deletingConv
            ? `Deleting "${deletingConv.title}" removes its messages and citations only. Your uploaded PDFs will not be deleted.`
            : undefined
        }
      >
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={() => setDeletingConv(null)}>
            Cancel
          </Button>
          <Button
            variant="danger"
            disabled={deleteConversationMutation.isPending}
            onClick={() => void confirmDeleteConversation()}
          >
            {deleteConversationMutation.isPending ? 'Deleting...' : 'Delete permanently'}
          </Button>
        </div>
      </Dialog>
    </div>
  );
}
