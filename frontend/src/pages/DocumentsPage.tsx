import {
  AlertTriangle,
  ArrowLeft,
  BookOpen,
  CheckCircle2,
  FileText,
  FileUp,
  Loader2,
  Pencil,
  RefreshCw,
  Search,
  Trash2,
} from 'lucide-react';
import { useRef, useState, type ChangeEvent, type DragEvent, type FormEvent } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { PdfSourceViewer } from '@/components/chat/PdfSourceViewer';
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
import { Label } from '@/components/ui/Label';
import { LoadingState } from '@/components/ui/LoadingState';
import { PageHeader } from '@/components/ui/PageHeader';
import { useToast } from '@/components/ui/useToast';
import { ApiClientError } from '@/lib/api/client';
import {
  useDeleteDocumentMutation,
  useDocumentsQuery,
  useRenameDocumentMutation,
  useRetryDocumentMutation,
  useUploadDocumentMutation,
} from '@/lib/api/documents';
import { useSystemStatus } from '@/lib/api/system';
import type { DocumentItem, DocumentStatus } from '@/lib/api/types';
import { cn } from '@/lib/cn';
import { formatBytes } from '@/lib/format';

type StatusFilter = 'all' | DocumentStatus;

function renderStatusBadge(status: DocumentStatus) {
  if (status === 'ready') {
    return (
      <Badge variant="success">
        <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
        Ready
      </Badge>
    );
  }
  if (status === 'processing') {
    return (
      <Badge variant="warning">
        <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
        Processing
      </Badge>
    );
  }
  return (
    <Badge variant="danger">
      <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
      Failed
    </Badge>
  );
}

export function DocumentsPage() {
  const { id: selectedDocId } = useParams<{ id?: string }>();
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const { data: systemData } = useSystemStatus();
  const { pushToast } = useToast();
  const fileInputRef = useRef<HTMLInputElement>(null);

  const requestedPageRaw = Number.parseInt(searchParams.get('page') ?? '1', 10);
  const requestedPage =
    Number.isFinite(requestedPageRaw) && requestedPageRaw >= 1 ? requestedPageRaw : 1;

  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all');
  const [searchQuery, setSearchQuery] = useState('');
  const [isDragging, setIsDragging] = useState(false);
  const [uploadProgress, setUploadProgress] = useState<number | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);

  const [renamingDoc, setRenamingDoc] = useState<DocumentItem | null>(null);
  const [renameValue, setRenameValue] = useState('');
  const [renameError, setRenameError] = useState<string | null>(null);
  const [deletingDoc, setDeletingDoc] = useState<DocumentItem | null>(null);

  const docsQuery = useDocumentsQuery({
    status: statusFilter,
    q: searchQuery,
  });
  const uploadMutation = useUploadDocumentMutation();
  const renameMutation = useRenameDocumentMutation();
  const retryMutation = useRetryDocumentMutation();
  const deleteMutation = useDeleteDocumentMutation();

  const maxUploadBytes = systemData?.limits.max_upload_bytes ?? 10 * 1024 * 1024;
  const maxPages = systemData?.limits.max_pdf_pages ?? 100;
  const maxDocsPerUser = systemData?.limits.max_documents_per_user ?? 10;

  const handleUploadFile = async (file: File) => {
    setUploadError(null);
    const isPdf =
      file.type === 'application/pdf' || file.name.toLowerCase().endsWith('.pdf');
    if (!isPdf) {
      const msg = 'Only PDF files are accepted by StudyMind AI.';
      setUploadError(msg);
      pushToast({ title: 'Invalid file type', description: msg, tone: 'error' });
      return;
    }

    if (file.size === 0) {
      const msg = 'Selected PDF file is empty.';
      setUploadError(msg);
      pushToast({ title: 'Empty file', description: msg, tone: 'error' });
      return;
    }

    if (file.size > maxUploadBytes) {
      const msg = `File exceeds the ${formatBytes(maxUploadBytes)} upload limit.`;
      setUploadError(msg);
      pushToast({ title: 'File too large', description: msg, tone: 'error' });
      return;
    }

    setUploadProgress(0);
    try {
      const created = await uploadMutation.mutateAsync({
        file,
        onProgress: (pct) => setUploadProgress(pct),
      });
      pushToast({
        title: 'PDF uploaded',
        description: `${created.title} is now processing.`,
        tone: 'success',
      });
    } catch (err) {
      const msg =
        err instanceof ApiClientError
          ? err.message
          : 'Unable to upload PDF. Please try again.';
      setUploadError(msg);
      pushToast({ title: 'Upload failed', description: msg, tone: 'error' });
    } finally {
      setUploadProgress(null);
    }
  };

  const handleFileChange = (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (file) {
      void handleUploadFile(file);
    }
    event.target.value = '';
  };

  const handleDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    setIsDragging(false);
    const file = event.dataTransfer.files?.[0];
    if (file) {
      void handleUploadFile(file);
    }
  };

  const openRenameDialog = (doc: DocumentItem) => {
    setRenamingDoc(doc);
    setRenameValue(doc.title);
    setRenameError(null);
  };

  const submitRename = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!renamingDoc) return;
    const trimmed = renameValue.trim();
    if (!trimmed) {
      setRenameError('Document title cannot be empty.');
      return;
    }
    try {
      await renameMutation.mutateAsync({ id: renamingDoc.id, title: trimmed });
      pushToast({ title: 'Document renamed', tone: 'success' });
      setRenamingDoc(null);
    } catch (err) {
      setRenameError(
        err instanceof ApiClientError ? err.message : 'Unable to rename document.'
      );
    }
  };

  const handleRetry = async (doc: DocumentItem) => {
    try {
      await retryMutation.mutateAsync(doc.id);
      pushToast({
        title: 'Processing restarted',
        description: `${doc.title} was re-queued for ingestion.`,
        tone: 'info',
      });
    } catch (err) {
      pushToast({
        title: 'Retry failed',
        description:
          err instanceof ApiClientError ? err.message : 'Unable to retry processing.',
        tone: 'error',
      });
    }
  };

  const confirmDelete = async () => {
    if (!deletingDoc) return;
    try {
      await deleteMutation.mutateAsync(deletingDoc.id);
      pushToast({
        title: 'Document deleted',
        description: `${deletingDoc.title} and its index records were scheduled for purge.`,
        tone: 'success',
      });
      setDeletingDoc(null);
    } catch (err) {
      pushToast({
        title: 'Delete failed',
        description:
          err instanceof ApiClientError ? err.message : 'Unable to delete document.',
        tone: 'error',
      });
    }
  };

  const items = docsQuery.data?.items ?? [];
  const totalCount = docsQuery.data?.total ?? 0;

  return (
    <div className="space-y-6">
      <PageHeader
        title="My Documents"
        description="Upload study PDFs, monitor extraction progress, and manage your indexed library."
        badge={
          <Badge variant="brand">
            {totalCount} / {maxDocsPerUser} PDFs
          </Badge>
        }
        actions={
          <Button
            variant="primary"
            disabled={uploadMutation.isPending}
            onClick={() => fileInputRef.current?.click()}
          >
            <FileUp className="h-4 w-4" aria-hidden="true" />
            Upload PDF
          </Button>
        }
      />

      <Card>
        <CardHeader>
          <CardTitle>Upload Study PDF</CardTitle>
          <CardDescription>
            Text-based PDFs up to {formatBytes(maxUploadBytes)} and {maxPages} pages.
            Scanned or encrypted PDFs are rejected server-side.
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
              'flex flex-col items-center justify-center rounded-xl border-2 border-dashed px-6 py-8 text-center transition-colors',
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
              disabled={uploadMutation.isPending}
              className="sr-only"
              aria-label="Select a PDF file to upload"
            />
            <div className="mb-3 flex h-11 w-11 items-center justify-center rounded-xl border border-slate-200 bg-surface text-brand-600 shadow-sm">
              <FileUp className="h-5 w-5" aria-hidden="true" />
            </div>
            <p className="text-sm font-semibold text-ink">
              Drop a PDF here, or{' '}
              <button
                type="button"
                disabled={uploadMutation.isPending}
                onClick={() => fileInputRef.current?.click()}
                className="text-brand-600 underline-offset-4 hover:underline disabled:opacity-50"
              >
                browse files
              </button>
            </p>
            <p className="mt-1 text-xs text-ink-muted">
              Max {formatBytes(maxUploadBytes)} · Max {maxPages} pages · Private per-user
              storage
            </p>
          </div>

          {uploadProgress !== null ? (
            <div className="mt-4 space-y-1.5">
              <div className="flex items-center justify-between text-xs text-ink-secondary">
                <span>Uploading PDF securely...</span>
                <span className="tabular-nums font-medium">{uploadProgress}%</span>
              </div>
              <div
                role="progressbar"
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={uploadProgress}
                className="h-2 w-full overflow-hidden rounded-full bg-slate-100"
              >
                <div
                  className="h-full bg-brand-600 transition-all duration-150"
                  style={{ width: `${uploadProgress}%` }}
                />
              </div>
            </div>
          ) : null}

          {uploadError ? (
            <div
              role="alert"
              className="mt-4 flex items-start gap-2.5 rounded-xl border border-rose-200 bg-rose-50/70 p-3.5 text-sm text-rose-900"
            >
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" aria-hidden="true" />
              <span>{uploadError}</span>
            </div>
          ) : null}
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="gap-4 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <CardTitle>Document Library</CardTitle>
            <CardDescription>
              {totalCount} {totalCount === 1 ? 'document' : 'documents'} in your workspace.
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
              className="inline-flex flex-wrap rounded-lg border border-slate-200 bg-slate-50 p-0.5"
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
          {docsQuery.isLoading ? (
            <LoadingState label="Loading document library..." />
          ) : docsQuery.isError ? (
            <ErrorState
              title="Could not load documents"
              message={
                docsQuery.error instanceof Error
                  ? docsQuery.error.message
                  : 'Unable to reach the StudyMind AI API.'
              }
              onRetry={() => void docsQuery.refetch()}
            />
          ) : items.length === 0 ? (
            <EmptyState
              icon={<FileText className="h-5 w-5" aria-hidden="true" />}
              title={
                searchQuery || statusFilter !== 'all'
                  ? 'No matching documents'
                  : 'Your document library is empty'
              }
              description={
                searchQuery || statusFilter !== 'all'
                  ? 'Try clearing your search or status filter.'
                  : 'Upload your first study PDF above to extract pages and build its vector index.'
              }
            />
          ) : (
            <ul className="divide-y divide-slate-200 rounded-xl border border-slate-200 bg-surface">
              {items.map((doc) => (
                <li
                  key={doc.id}
                  className="flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between"
                >
                  <div className="min-w-0 flex-1 space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <FileText className="h-4 w-4 shrink-0 text-brand-600" aria-hidden="true" />
                      <span className="truncate text-sm font-semibold text-ink">
                        {doc.title}
                      </span>
                      {renderStatusBadge(doc.status)}
                    </div>

                    <p className="truncate text-xs text-ink-muted">
                      {doc.original_filename} · {formatBytes(doc.size_bytes)}
                      {doc.page_count !== null ? ` · ${doc.page_count} pages` : ''}
                      {doc.status === 'ready' ? ` · ${doc.chunk_count} chunks` : ''}
                    </p>

                    {doc.warning ? (
                      <p className="text-xs text-amber-700">{doc.warning}</p>
                    ) : null}

                    {doc.status === 'failed' && doc.failure_message ? (
                      <p className="text-xs text-rose-700" role="alert">
                        {doc.failure_message}
                      </p>
                    ) : null}
                  </div>

                  <div className="flex shrink-0 flex-wrap items-center gap-2">
                    {doc.status === 'ready' ? (
                      <Link to={`/documents/${doc.id}?page=1`}>
                        <Button
                          variant="outline"
                          size="sm"
                          aria-label={`View ${doc.title}`}
                        >
                          <BookOpen className="h-3.5 w-3.5" aria-hidden="true" />
                          View PDF
                        </Button>
                      </Link>
                    ) : null}

                    {doc.status === 'failed' ? (
                      <Button
                        variant="outline"
                        size="sm"
                        disabled={retryMutation.isPending}
                        onClick={() => void handleRetry(doc)}
                      >
                        <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                        Retry
                      </Button>
                    ) : null}

                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => openRenameDialog(doc)}
                      aria-label={`Rename ${doc.title}`}
                    >
                      <Pencil className="h-3.5 w-3.5" aria-hidden="true" />
                      Rename
                    </Button>

                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => setDeletingDoc(doc)}
                      aria-label={`Delete ${doc.title}`}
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
        open={renamingDoc !== null}
        onClose={() => setRenamingDoc(null)}
        title="Rename document"
        description="Update the display title shown in your library."
      >
        <form onSubmit={(e) => void submitRename(e)} className="space-y-4">
          <div className="space-y-1.5">
            <Label htmlFor="rename-document-input">Document Title</Label>
            <Input
              id="rename-document-input"
              value={renameValue}
              onChange={(e) => setRenameValue(e.target.value)}
              maxLength={255}
              required
            />
            {renameError ? (
              <p className="text-xs text-rose-700">{renameError}</p>
            ) : null}
          </div>

          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setRenamingDoc(null)}>
              Cancel
            </Button>
            <Button type="submit" disabled={renameMutation.isPending}>
              {renameMutation.isPending ? 'Saving...' : 'Save title'}
            </Button>
          </div>
        </form>
      </Dialog>

      <Dialog
        open={deletingDoc !== null}
        onClose={() => setDeletingDoc(null)}
        title="Delete document?"
        description={
          deletingDoc
            ? `Deleting "${deletingDoc.title}" permanently removes the stored PDF, extracted text chunks, and vector records.`
            : undefined
        }
      >
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={() => setDeletingDoc(null)}>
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

      {selectedDocId ? (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Document PDF viewer"
          className="fixed inset-0 z-50 flex flex-col bg-surface"
        >
          <div className="flex h-16 items-center justify-between border-b border-slate-200 px-4 sm:px-6">
            <Button
              variant="ghost"
              size="sm"
              onClick={() => navigate('/documents')}
            >
              <ArrowLeft className="h-4 w-4" aria-hidden="true" />
              Back to My Documents
            </Button>
            <Badge variant="brand">Page {requestedPage}</Badge>
          </div>
          <div className="mx-auto flex w-full max-w-5xl flex-1 flex-col overflow-y-auto p-4 sm:p-6">
            <PdfSourceViewer
              showOpenInDocumentsLink={false}
              target={{
                documentId: selectedDocId,
                documentTitle:
                  docsQuery.data?.items.find((d) => d.id === selectedDocId)?.title ??
                  'Study Document',
                pageNumber: requestedPage,
                snippet: null,
                sourceUnavailable: false,
              }}
            />
          </div>
        </div>
      ) : null}
    </div>
  );
}
