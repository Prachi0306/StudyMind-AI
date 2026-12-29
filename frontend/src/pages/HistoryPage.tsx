import { Clock, Search } from 'lucide-react';
import { useState } from 'react';
import { Badge } from '@/components/ui/Badge';
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/Card';
import { EmptyState } from '@/components/ui/EmptyState';
import { ErrorState } from '@/components/ui/ErrorState';
import { Input } from '@/components/ui/Input';
import { LoadingState } from '@/components/ui/LoadingState';
import { PageHeader } from '@/components/ui/PageHeader';
import { useSystemStatus } from '@/lib/api/system';

export function HistoryPage() {
  const { isLoading, isError, error, refetch, isWakingUp } = useSystemStatus();
  const [search, setSearch] = useState('');
  const [timeframe, setTimeframe] = useState<'all' | '7d' | '30d'>('all');

  return (
    <div className="space-y-6">
      <PageHeader
        title="History"
        description="Reopen past study conversations or delete threads without affecting source PDFs."
        badge={<Badge variant="neutral">Persistence in M6–M7</Badge>}
      />

      <Card>
        <CardHeader className="gap-4 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <CardTitle>Conversation History</CardTitle>
            <CardDescription>0 saved conversations.</CardDescription>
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
          {isLoading ? (
            <LoadingState label="Loading conversation history..." isWakingUp={isWakingUp} />
          ) : isError ? (
            <ErrorState
              title="Could not load history"
              message={
                error instanceof Error
                  ? error.message
                  : 'Unable to reach the StudyMind AI API.'
              }
              onRetry={() => void refetch()}
            />
          ) : (
            <EmptyState
              icon={<Clock className="h-5 w-5" aria-hidden="true" />}
              title={search ? 'No matching conversations' : 'No conversation history yet'}
              description="Your study conversations and page-level citations will be listed here once multi-PDF chat is enabled in Milestone 6."
            />
          )}
        </CardContent>
      </Card>
    </div>
  );
}
