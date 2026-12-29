import {
  ArrowLeft,
  BookOpen,
  FileText,
  MessageSquarePlus,
  MessageSquareText,
  PanelLeft,
  Send,
} from 'lucide-react';
import { useState } from 'react';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Dialog } from '@/components/ui/Dialog';
import { EmptyState } from '@/components/ui/EmptyState';
import { ErrorState } from '@/components/ui/ErrorState';
import { LoadingState } from '@/components/ui/LoadingState';
import { PageHeader } from '@/components/ui/PageHeader';
import { Tooltip } from '@/components/ui/Tooltip';
import { useSystemStatus } from '@/lib/api/system';

export function ChatWorkspacePage() {
  const { data, isLoading, isError, error, refetch, isWakingUp } = useSystemStatus();
  const [questionDraft, setQuestionDraft] = useState('');
  const [mobileConversationsOpen, setMobileConversationsOpen] = useState(false);
  const [mobileSourceOpen, setMobileSourceOpen] = useState(false);
  const [docSelectorOpen, setDocSelectorOpen] = useState(false);

  const maxChars = data?.limits.max_question_chars ?? 2000;
  const maxDocs = data?.limits.max_selected_docs ?? 5;

  return (
    <div className="space-y-5">
      <PageHeader
        title="AI Study Chat"
        description="Ask questions across one or more Ready PDFs with verifiable page citations."
        badge={<Badge variant="neutral">RAG Chat in M6</Badge>}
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

      {isLoading ? (
        <LoadingState
          label="Initializing chat workspace..."
          isWakingUp={isWakingUp}
        />
      ) : isError ? (
        <ErrorState
          title="Chat workspace unavailable"
          message={
            error instanceof Error
              ? error.message
              : 'Unable to connect to the FastAPI backend.'
          }
          onRetry={() => void refetch()}
        />
      ) : (
        <div className="grid min-h-[540px] gap-4 lg:grid-cols-[240px_1fr] xl:grid-cols-[240px_1fr_320px]">
          {/* Desktop conversation sidebar */}
          <aside
            aria-label="Conversations list"
            className="hidden flex-col rounded-xl border border-slate-200 bg-surface p-3 lg:flex"
          >
            <Button
              variant="outline"
              size="sm"
              onClick={() => setDocSelectorOpen(true)}
              className="w-full justify-start"
            >
              <MessageSquarePlus className="h-4 w-4" aria-hidden="true" />
              New Study Chat
            </Button>

            <div className="mt-4 flex-1">
              <p className="px-2 text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
                Recent Chats
              </p>
              <div className="mt-3 rounded-lg border border-dashed border-slate-200 bg-slate-50/70 p-4 text-center">
                <p className="text-xs font-medium text-ink">No conversations yet</p>
                <p className="mt-1 text-[11px] text-ink-muted">
                  Conversations persist in PostgreSQL starting in M6.
                </p>
              </div>
            </div>
          </aside>

          {/* Main chat area */}
          <section
            aria-label="Chat workspace"
            className="flex flex-col rounded-xl border border-slate-200 bg-surface"
          >
            {/* Multi-PDF selection bar */}
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-4 py-3">
              <div className="flex items-center gap-2">
                <FileText className="h-4 w-4 text-ink-muted" aria-hidden="true" />
                <span className="text-xs font-medium text-ink-secondary">
                  Selected PDFs: <strong className="text-ink">0 / {maxDocs}</strong>
                </span>
              </div>
              <Button
                variant="outline"
                size="sm"
                onClick={() => setDocSelectorOpen(true)}
              >
                Select Documents
              </Button>
            </div>

            {/* Message viewport */}
            <div className="flex flex-1 items-center justify-center p-4 sm:p-6">
              <EmptyState
                icon={<MessageSquareText className="h-5 w-5" aria-hidden="true" />}
                title="Grounded PDF Q&A activates in Milestone 6"
                description={`Select up to ${maxDocs} Ready PDFs to ask questions. Answers are constrained to retrieved chunks and decline when evidence is missing.`}
                className="w-full max-w-lg"
              />
            </div>

            {/* Message composer */}
            <form
              onSubmit={(e) => e.preventDefault()}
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
                placeholder="Ask a question grounded in your selected study PDFs (available in M6)..."
                className="w-full resize-none rounded-xl border border-slate-200 bg-surface px-3.5 py-2.5 text-sm text-ink placeholder:text-ink-muted focus-visible:border-brand-600"
              />
              <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2">
                <span className="text-xs text-ink-muted tabular-nums">
                  {questionDraft.length} / {maxChars} characters
                </span>

                <Tooltip content="Chat generation activates in Milestone 6">
                  <Button type="submit" disabled>
                    <Send className="h-3.5 w-3.5" aria-hidden="true" />
                    Send (M6)
                  </Button>
                </Tooltip>
              </div>
            </form>
          </section>

          {/* Desktop citation & PDF viewer placeholder */}
          <aside
            aria-label="Citations and PDF viewer"
            className="hidden flex-col rounded-xl border border-slate-200 bg-surface p-4 xl:flex"
          >
            <div className="flex items-center justify-between border-b border-slate-200 pb-3">
              <h2 className="text-sm font-semibold text-ink">Citations &amp; PDF Source</h2>
              <Badge variant="neutral">Page Viewer</Badge>
            </div>
            <div className="flex flex-1 items-center justify-center py-6">
              <EmptyState
                icon={<BookOpen className="h-5 w-5" aria-hidden="true" />}
                title="No citation selected"
                description="Clicking a citation chip (e.g., p. 14) will open the original PDF directly at that physical page."
              />
            </div>
          </aside>
        </div>
      )}

      {/* Multi-PDF selection modal */}
      <Dialog
        open={docSelectorOpen}
        onClose={() => setDocSelectorOpen(false)}
        title="Select Study Documents"
        description={`Choose up to ${maxDocs} Ready PDFs to scope retrieval for this conversation.`}
      >
        <EmptyState
          icon={<FileText className="h-5 w-5" aria-hidden="true" />}
          title="No Ready PDFs available yet"
          description="Upload and index documents in Milestone 3–4 before scoping multi-PDF conversations."
        />
        <div className="mt-4 flex justify-end">
          <Button variant="outline" onClick={() => setDocSelectorOpen(false)}>
            Close
          </Button>
        </div>
      </Dialog>

      {/* Mobile conversation drawer */}
      <Dialog
        open={mobileConversationsOpen}
        onClose={() => setMobileConversationsOpen(false)}
        title="Conversations"
        description="Your saved multi-PDF study threads."
      >
        <EmptyState
          icon={<MessageSquareText className="h-5 w-5" aria-hidden="true" />}
          title="No conversations yet"
          description="Conversations are persisted in PostgreSQL starting in Milestone 6."
        />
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
            <Badge variant="neutral">PDF Viewer (M6)</Badge>
          </div>
          <div className="flex flex-1 items-center justify-center p-6">
            <EmptyState
              icon={<BookOpen className="h-5 w-5" aria-hidden="true" />}
              title="No citation open"
              description="In Milestone 6, selecting any page citation on mobile opens the PDF viewer full-screen at that exact page."
            />
          </div>
        </div>
      ) : null}
    </div>
  );
}
