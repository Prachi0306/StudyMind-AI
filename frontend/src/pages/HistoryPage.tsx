import { Clock, ExternalLink, FileText, MessageSquarePlus, Search, Trash2 } from 'lucide-react';
import { useState } from 'react';
import { Link } from 'react-router-dom';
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
import { ApiClientError } from '@/lib/api/client';
import {
  useConversationsQuery,
  useDeleteConversationMutation,
} from '@/lib/api/conversations';
import type { ConversationSummary } from '@/lib/api/types';

export function HistoryPage() {
  const { pushToast } = useToast();
  const [search, setSearch] = useState('');
  const [timeframe, setTimeframe] = useState<'all' | '7d' | '30d'>('all');
  const [deletingConv, setDeletingConv] = useState<ConversationSummary | null>(null);

  const days = timeframe === '7d' ? 7 : timeframe === '30d' ? 30 : undefined;
  const historyQuery = useConversationsQuery({ search, days, limit: 50 });
  const deleteMutation = useDeleteConversationMutation();

  const items = historyQuery.data?.items ?? [];
  const total = historyQuery.data?.total ?? 0;

  const confirmDelete = async () => {
    if (!deletingConv) return;
    try {
      await deleteMutation.mutateAsync(deletingConv.id);
      pushToast({
        title: 'Conversation deleted',
        description: `"${deletingConv.title}" was deleted. Your source PDFs remain intact.`,
        tone: 'success',
      });
      setDeletingConv(null);
    } catch (err) {
      pushToast({
        title: 'Delete failed',
        description:
          err instanceof ApiClientError ? err.message : 'Unable to delete conversation.',
        tone: 'error',
      });
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="History"
        description="Reopen past study conversations or delete threads without affecting source PDFs."
        badge={<Badge variant="brand">PostgreSQL History</Badge>}
        actions={
          <Link to="/chat/new">
            <Button variant="primary" size="sm">
              <MessageSquarePlus className="h-4 w-4" aria-hidden="true" />
              New Study Chat
            </Button>
          </Link>
        }
      />

      <Card>
        <CardHeader className="gap-4 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <CardTitle>Conversation History</CardTitle>
            <CardDescription>
              {total} saved conversation{total === 1 ? '' : 's'}.
            </CardDescription>
          </div>

          <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
            <div className="relative">
              <Search
                className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink-muted"
                aria-hidden="true"
              />
              <Input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search conversations..."
                aria-label="Search conversation history"
                className="pl-8 sm:w-60"
              />
            </div>

            <label htmlFor="history-timeframe" className="sr-only">
              Filter by timeframe
            </label>
            <select
              id="history-timeframe"
              value={timeframe}
              onChange={(e) => setTimeframe(e.target.value as 'all' | '7d' | '30d')}
              className="h-9 rounded-lg border border-slate-200 bg-surface px-3 text-sm text-ink shadow-sm"
            >
              <option value="all">All time</option>
              <option value="7d">Last 7 days</option>
              <option value="30d">Last 30 days</option>
            </select>
          </div>
        </CardHeader>

        <CardContent>
          {historyQuery.isLoading ? (
            <LoadingState label="Loading conversation history..." />
          ) : historyQuery.isError ? (
            <ErrorState
              title="Could not load history"
              message={
                historyQuery.error instanceof Error
                  ? historyQuery.error.message
                  : 'Unable to reach the StudyMind AI API.'
              }
              onRetry={() => void historyQuery.refetch()}
            />
          ) : items.length === 0 ? (
            <EmptyState
              icon={<Clock className="h-5 w-5" aria-hidden="true" />}
              title={search ? 'No matching conversations' : 'No conversation history yet'}
              description="Start a multi-PDF study chat to ask grounded questions and revisit answers with page citations."
              action={
                <Link to="/chat/new">
                  <Button variant="outline" size="sm">
                    Start Study Chat
                  </Button>
                </Link>
              }
            />
          ) : (
            <ul className="divide-y divide-slate-200 rounded-xl border border-slate-200">
              {items.map((conv) => (
                <li
                  key={conv.id}
                  className="flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between"
                >
                  <div className="min-w-0 flex-1 space-y-1.5">
                    <div className="flex flex-wrap items-center gap-2">
                      <Link
                        to={`/chat/${conv.id}`}
                        className="truncate text-sm font-semibold text-ink hover:text-brand-600"
                      >
                        {conv.title}
                      </Link>
                      <Badge variant="neutral">
                        {conv.message_count} message{conv.message_count === 1 ? '' : 's'}
                      </Badge>
                    </div>

                    {conv.last_message_preview ? (
                      <p className="truncate text-xs text-ink-secondary">
                        {conv.last_message_preview}
                      </p>
                    ) : null}

                    <div className="flex flex-wrap items-center gap-1.5">
                      {conv.documents.map((doc) => (
                        <Badge
                          key={doc.id}
                          variant={doc.is_deleted ? 'warning' : 'neutral'}
                          className="text-[11px]"
                        >
                          <FileText className="h-3 w-3" aria-hidden="true" />
                          {doc.title}
                        </Badge>
                      ))}
                    </div>
                  </div>

                  <div className="flex shrink-0 flex-wrap items-center gap-2">
                    <Link to={`/chat/${conv.id}`}>
                      <Button variant="outline" size="sm">
                        Open chat
                        <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                      </Button>
                    </Link>

                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => setDeletingConv(conv)}
                      aria-label={`Delete ${conv.title}`}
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
            disabled={deleteMutation.isPending}
            onClick={() => void confirmDelete()}
          >
            {deleteMutation.isPending ? 'Deleting...' : 'Delete permanently'}
          </Button>
        </div>
      </Dialog>
    </div>
  );
}
