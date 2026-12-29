import { LogOut, RefreshCw, Server, Shield } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/Card';
import { ErrorState } from '@/components/ui/ErrorState';
import { LoadingState } from '@/components/ui/LoadingState';
import { PageHeader } from '@/components/ui/PageHeader';
import { useToast } from '@/components/ui/useToast';
import { useSystemStatus } from '@/lib/api/system';
import { useAuth } from '@/lib/auth/useAuth';
import { formatBytes } from '@/lib/format';

export function SettingsPage() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const { data, isLoading, isError, error, refetch, isFetching, isWakingUp } =
    useSystemStatus();
  const { pushToast } = useToast();

  const handleSignOut = async () => {
    await logout();
    navigate('/login', { replace: true });
  };

  const handleRefreshStatus = async () => {
    const result = await refetch();
    if (result.isSuccess) {
      pushToast({
        title: 'Backend status refreshed',
        description: `Database is ${result.data.database}.`,
        tone: 'success',
      });
    } else {
      pushToast({
        title: 'Backend check failed',
        description: 'Verify that the FastAPI service is running.',
        tone: 'error',
      });
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Settings"
        description="Inspect backend connectivity, V1 product limits, and milestone security readiness."
        actions={
          <Button
            variant="outline"
            onClick={() => void handleRefreshStatus()}
            disabled={isFetching}
          >
            <RefreshCw
              className={`h-4 w-4 ${isFetching ? 'animate-spin' : ''}`}
              aria-hidden="true"
            />
            Refresh Status
          </Button>
        }
      />

      {isLoading ? (
        <LoadingState label="Checking backend settings..." isWakingUp={isWakingUp} />
      ) : isError ? (
        <ErrorState
          title="Backend status check failed"
          message={
            error instanceof Error
              ? error.message
              : 'Unable to reach /api/v1/system/status.'
          }
          onRetry={() => void handleRefreshStatus()}
        />
      ) : data ? (
        <div className="grid gap-6 lg:grid-cols-2">
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <Server className="h-4 w-4 text-brand-600" aria-hidden="true" />
                Backend &amp; Database Connectivity
              </CardTitle>
              <CardDescription>
                Live response from <code>/api/v1/system/status</code>.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-3 text-sm">
              <div className="flex items-center justify-between border-b border-slate-100 pb-2.5">
                <span className="text-ink-secondary">Service</span>
                <span className="font-medium text-ink">
                  {data.service} v{data.version}
                </span>
              </div>
              <div className="flex items-center justify-between border-b border-slate-100 pb-2.5">
                <span className="text-ink-secondary">Environment</span>
                <Badge variant="neutral">{data.environment}</Badge>
              </div>
              <div className="flex items-center justify-between border-b border-slate-100 pb-2.5">
                <span className="text-ink-secondary">Database</span>
                <Badge variant={data.database === 'ok' ? 'success' : 'danger'}>
                  {data.database === 'ok' ? 'Connected' : 'Unavailable'}
                </Badge>
              </div>
              <div className="flex items-center justify-between">
                <span className="text-ink-secondary">AI Provider Kill Switch</span>
                <Badge variant={data.capabilities.ai_enabled ? 'success' : 'neutral'}>
                  {data.capabilities.ai_enabled ? 'Enabled' : 'Disabled (M1/Gate Open)'}
                </Badge>
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <Shield className="h-4 w-4 text-brand-600" aria-hidden="true" />
                Account &amp; Session
              </CardTitle>
              <CardDescription>
                Authenticated identity from <code>/api/v1/auth/me</code>.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-3 text-sm">
              <div className="flex items-center justify-between gap-3 border-b border-slate-100 pb-2.5">
                <span className="text-ink-secondary">Email</span>
                <span className="truncate font-medium text-ink">{user?.email}</span>
              </div>
              <div className="flex items-center justify-between gap-3 border-b border-slate-100 pb-2.5">
                <span className="text-ink-secondary">Session Model</span>
                <Badge variant="success">Rotating Cookie + In-Memory JWT</Badge>
              </div>
              <div className="flex items-center justify-between gap-3 pb-1">
                <span className="text-ink-secondary">User ID</span>
                <code className="truncate font-mono text-xs text-ink-muted">
                  {user?.id}
                </code>
              </div>
              <Button
                variant="outline"
                size="sm"
                onClick={() => void handleSignOut()}
                className="mt-2"
              >
                <LogOut className="h-4 w-4" aria-hidden="true" />
                Sign out
              </Button>
            </CardContent>
          </Card>

          <Card className="lg:col-span-2">
            <CardHeader>
              <CardTitle>Server-Enforced V1 Limits</CardTitle>
              <CardDescription>
                Authoritative product limits read directly from the backend configuration.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <dl className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5">
                  <dt className="text-xs text-ink-muted">Max PDF Size</dt>
                  <dd className="mt-1 text-base font-semibold text-ink tabular-nums">
                    {formatBytes(data.limits.max_upload_bytes)}
                  </dd>
                </div>
                <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5">
                  <dt className="text-xs text-ink-muted">Max Pages / PDF</dt>
                  <dd className="mt-1 text-base font-semibold text-ink tabular-nums">
                    {data.limits.max_pdf_pages} pages
                  </dd>
                </div>
                <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5">
                  <dt className="text-xs text-ink-muted">Library Cap / User</dt>
                  <dd className="mt-1 text-base font-semibold text-ink tabular-nums">
                    {data.limits.max_documents_per_user} PDFs
                  </dd>
                </div>
                <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5">
                  <dt className="text-xs text-ink-muted">Max Selected / Chat</dt>
                  <dd className="mt-1 text-base font-semibold text-ink tabular-nums">
                    {data.limits.max_selected_docs} PDFs
                  </dd>
                </div>
                <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5">
                  <dt className="text-xs text-ink-muted">Question Length</dt>
                  <dd className="mt-1 text-base font-semibold text-ink tabular-nums">
                    {data.limits.max_question_chars} chars
                  </dd>
                </div>
                <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5">
                  <dt className="text-xs text-ink-muted">Daily Questions</dt>
                  <dd className="mt-1 text-base font-semibold text-ink tabular-nums">
                    {data.limits.daily_question_limit} / day
                  </dd>
                </div>
                <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5">
                  <dt className="text-xs text-ink-muted">Daily Quizzes</dt>
                  <dd className="mt-1 text-base font-semibold text-ink tabular-nums">
                    {data.limits.daily_quiz_limit} / day
                  </dd>
                </div>
                <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5">
                  <dt className="text-xs text-ink-muted">Max Quiz Questions</dt>
                  <dd className="mt-1 text-base font-semibold text-ink tabular-nums">
                    {data.limits.max_quiz_questions} questions
                  </dd>
                </div>
              </dl>
            </CardContent>
          </Card>
        </div>
      ) : null}
    </div>
  );
}
