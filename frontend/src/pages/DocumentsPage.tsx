import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  FileText,
  FileUp,
  Search,
} from 'lucide-react';
import { useRef, useState, type ChangeEvent, type DragEvent } from 'react';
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
import { Input } from '@/components/ui/Input';
import { LoadingState } from '@/components/ui/LoadingState';
import { PageHeader } from '@/components/ui/PageHeader';
import { useToast } from '@/components/ui/useToast';
import { useSystemStatus } from '@/lib/api/system';
import { cn } from '@/lib/cn';
import { formatBytes } from '@/lib/format';

type StatusFilter = 'all' | 'ready' | 'processing' | 'failed';

export function DocumentsPage() {
  const { data, isLoading, isError, error, refetch, isWakingUp } = useSystemStatus();
  const { pushToast } = useToast();
  const fileInputRef = useRef<HTMLInputElement>(null);

  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all');
  const [searchQuery, setSearchQuery] = useState('');
  const [isDragging, setIsDragging] = useState(false);
  const [selectedNotice, setSelectedNotice] = useState<{
    filename: string;
    size: number;
    valid: boolean;
    reason: string;
  } | null>(null);

  const maxUploadBytes = data?.limits.max_upload_bytes ?? 10 * 1024 * 1024;
  const maxPages = data?.limits.max_pdf_pages ?? 100;

  const inspectSelectedFile = (file: File) => {
    const isPdf =
      file.type === 'application/pdf' || file.name.toLowerCase().endsWith('.pdf');
    if (!isPdf) {
      setSelectedNotice({
        filename: file.name,
        size: file.size,
        valid: false,
        reason: 'Only PDF files are accepted by StudyMind AI.',
      });
      pushToast({
        title: 'Unsupported file type',
        description: 'Select a text-based PDF document.',
        tone: 'error',
      });
      return;
    }

    if (file.size > maxUploadBytes) {
      setSelectedNotice({
        filename: file.name,
        size: file.size,
        valid: false,
        reason: `File exceeds the ${formatBytes(maxUploadBytes)} upload limit.`,
      });
      pushToast({
        title: 'File too large',
        description: `Maximum permitted size is ${formatBytes(maxUploadBytes)}.`,
        tone: 'error',
      });
      return;
    }

    setSelectedNotice({
      filename: file.name,
      size: file.size,
      valid: true,
      reason:
        'Client-side validation passed. Server upload & durable PDF ingestion activate in Milestone 3 (no file was uploaded).',
    });
    pushToast({
      title: 'Upload activates in Milestone 3',
      description: `${file.name} was validated locally; server storage is not active in M1.`,
      tone: 'info',
    });
  };

  const handleFileChange = (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (file) {
      inspectSelectedFile(file);
    }
    event.target.value = '';
  };

  const handleDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    setIsDragging(false);
    const file = event.dataTransfer.files?.[0];
    if (file) {
      inspectSelectedFile(file);
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="My Documents"
        description="Upload study PDFs, monitor extraction progress, and manage your indexed library."
        badge={<Badge variant="neutral">PDF Upload in M3</Badge>}
        actions={
          <Button variant="primary" onClick={() => fileInputRef.current?.click()}>
            <FileUp className="h-4 w-4" aria-hidden="true" />
            Select PDF
          </Button>
        }
      />

      <Card>
        <CardHeader>
          <CardTitle>Upload Study PDF</CardTitle>
          <CardDescription>
            Text-based PDFs up to {formatBytes(maxUploadBytes)} and {maxPages} pages.
            Scanned/encrypted PDFs are rejected server-side.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <div
            onDragOver={(e) => {
              e.preventDefault();
              setIsDragging(true);
            }}
            onDragLeave={() => setIsDragging(false)}
            onDrop={handleDrop}
            className={cn(
              'flex flex-col items-center justify-center rounded-xl border-2 border-dashed px-6 py-9 text-center transition-colors',
              isDragging
                ? 'border-brand-600 bg-brand-50/60'
                : 'border-slate-200 bg-slate-50/50 hover:border-slate-300'
            )}
          >
            <input
              ref={fileInputRef}
              id="pdf-upload-input"
              type="file"
              accept="application/pdf,.pdf"
              onChange={handleFileChange}
              className="sr-only"
              aria-label="Select a PDF file to validate"
            />
            <div className="mb-3 flex h-11 w-11 items-center justify-center rounded-xl border border-slate-200 bg-surface text-brand-600 shadow-sm">
              <FileUp className="h-5 w-5" aria-hidden="true" />
            </div>
            <p className="text-sm font-semibold text-ink">
              Drop a PDF here, or{' '}
              <button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                className="text-brand-600 underline-offset-4 hover:underline"
              >
                browse files
              </button>
            </p>
            <p className="mt-1 text-xs text-ink-muted">
              Max {formatBytes(maxUploadBytes)} · Max {maxPages} pages · Private per-user
              storage (M3)
            </p>
          </div>

          {selectedNotice ? (
            <div
              role="status"
              className={cn(
                'mt-4 flex items-start gap-3 rounded-xl border p-3.5 text-sm',
                selectedNotice.valid
                  ? 'border-brand-100 bg-brand-50/60 text-ink'
                  : 'border-rose-200 bg-rose-50/70 text-ink'
              )}
            >
              {selectedNotice.valid ? (
                <CheckCircle2
                  className="mt-0.5 h-4 w-4 shrink-0 text-brand-600"
                  aria-hidden="true"
                />
              ) : (
                <AlertTriangle
                  className="mt-0.5 h-4 w-4 shrink-0 text-rose-600"
                  aria-hidden="true"
                />
              )}
              <div className="min-w-0 flex-1">
                <p className="truncate font-medium">
                  {selectedNotice.filename} ({formatBytes(selectedNotice.size)})
                </p>
                <p className="mt-0.5 text-xs text-ink-secondary">
                  {selectedNotice.reason}
                </p>
              </div>
            </div>
          ) : null}
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="gap-4 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <CardTitle>Document Library</CardTitle>
            <CardDescription>
              0 documents stored. Search and status filters are ready for M3.
            </CardDescription>
          </div>

          <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
            <div className="relative">
              <Search
                className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink-muted"
                aria-hidden="true"
              />
              <Input
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Filter by title..."
                aria-label="Filter documents by title"
                className="pl-8 sm:w-52"
              />
            </div>

            <div
              role="group"
              aria-label="Filter documents by status"
              className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-0.5"
            >
              {(['all', 'ready', 'processing', 'failed'] as const).map((tab) => (
                <button
                  key={tab}
                  type="button"
                  onClick={() => setStatusFilter(tab)}
                  className={cn(
                    'rounded-md px-2.5 py-1 text-xs font-medium capitalize transition-colors',
                    statusFilter === tab
                      ? 'bg-surface text-ink shadow-sm'
                      : 'text-ink-secondary hover:text-ink'
                  )}
                >
                  {tab}
                </button>
              ))}
            </div>
          </div>
        </CardHeader>

        <CardContent>
          {isLoading ? (
            <LoadingState
              label="Loading document library..."
              isWakingUp={isWakingUp}
            />
          ) : isError ? (
            <ErrorState
              title="Could not load documents"
              message={
                error instanceof Error
                  ? error.message
                  : 'Unable to reach the StudyMind AI API.'
              }
              onRetry={() => void refetch()}
            />
          ) : (
            <EmptyState
              icon={<FileText className="h-5 w-5" aria-hidden="true" />}
              title={
                searchQuery || statusFilter !== 'all'
                  ? 'No matching documents'
                  : 'Your document library is empty'
              }
              description="Once PDF ingestion is enabled in Milestone 3, uploaded documents will appear here with Processing, Ready, and Failed states."
            />
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <CardTitle>Document Status Lifecycle (Design System Reference)</CardTitle>
              <CardDescription>
                Visual specification for M3–M4 document states. Illustrative layout only,
                not live user records.
              </CardDescription>
            </div>
            <Badge variant="neutral">Design Reference</Badge>
          </div>
        </CardHeader>
        <CardContent>
          <div className="divide-y divide-slate-200 rounded-xl border border-slate-200 bg-surface">
            <div className="flex flex-col gap-2 p-4 sm:flex-row sm:items-center sm:justify-between">
              <div className="flex items-center gap-3">
                <Clock className="h-4 w-4 shrink-0 text-amber-600" aria-hidden="true" />
                <div>
                  <p className="text-sm font-medium text-ink">
                    Processing state variant
                  </p>
                  <p className="text-xs text-ink-muted">
                    Extracting pages in isolated subprocess &amp; verifying Qdrant IDs.
                  </p>
                </div>
              </div>
              <Badge variant="warning">Processing</Badge>
            </div>

            <div className="flex flex-col gap-2 p-4 sm:flex-row sm:items-center sm:justify-between">
              <div className="flex items-center gap-3">
                <CheckCircle2
                  className="h-4 w-4 shrink-0 text-emerald-600"
                  aria-hidden="true"
                />
                <div>
                  <p className="text-sm font-medium text-ink">Ready state variant</p>
                  <p className="text-xs text-ink-muted">
                    Full Qdrant point-ID set verified; eligible for Chat &amp; Quizzes.
                  </p>
                </div>
              </div>
              <Badge variant="success">Ready</Badge>
            </div>

            <div className="flex flex-col gap-2 p-4 sm:flex-row sm:items-center sm:justify-between">
              <div className="flex items-center gap-3">
                <AlertTriangle
                  className="h-4 w-4 shrink-0 text-rose-600"
                  aria-hidden="true"
                />
                <div>
                  <p className="text-sm font-medium text-ink">Failed state variant</p>
                  <p className="text-xs text-ink-muted">
                    Displays stable failure code (e.g. scanned/encrypted PDF) and retry.
                  </p>
                </div>
              </div>
              <Badge variant="danger">Failed</Badge>
            </div>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
