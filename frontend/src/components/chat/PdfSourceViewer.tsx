import { AlertTriangle, BookOpen, ExternalLink, FileText, RefreshCw } from 'lucide-react';
import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { EmptyState } from '@/components/ui/EmptyState';
import { fetchAuthorizedBlob } from '@/lib/api/client';

export interface ActiveCitationTarget {
  documentId: string | null;
  documentTitle: string | null;
  pageNumber: number;
  snippet: string | null;
  sourceUnavailable: boolean;
}

interface PdfSourceViewerProps {
  target: ActiveCitationTarget | null;
  showOpenInDocumentsLink?: boolean;
}

export function PdfSourceViewer({
  target,
  showOpenInDocumentsLink = true,
}: PdfSourceViewerProps) {
  const [blobUrl, setBlobUrl] = useState<string | null>(null);
  const [loadedDocId, setLoadedDocId] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [reloadTick, setReloadTick] = useState(0);

  const documentId = target?.sourceUnavailable ? null : (target?.documentId ?? null);

  useEffect(() => {
    if (!documentId) {
      setLoadedDocId(null);
      setLoadError(null);
      setLoading(false);
      setBlobUrl((prev) => {
        if (prev) URL.revokeObjectURL(prev);
        return null;
      });
      return;
    }

    const controller = new AbortController();
    let createdUrl: string | null = null;
    setLoading(true);
    setLoadError(null);

    fetchAuthorizedBlob(`/v1/documents/${documentId}/file`, {
      signal: controller.signal,
    })
      .then((blob) => {
        if (controller.signal.aborted) return;
        createdUrl = URL.createObjectURL(blob);
        setBlobUrl((prev) => {
          if (prev) URL.revokeObjectURL(prev);
          return createdUrl;
        });
        setLoadedDocId(documentId);
      })
      .catch((err) => {
        if (controller.signal.aborted) return;
        setLoadError(
          err instanceof Error ? err.message : 'Unable to load the cited PDF document.'
        );
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      });

    return () => {
      controller.abort();
      if (createdUrl) {
        URL.revokeObjectURL(createdUrl);
      }
    };
  }, [documentId, reloadTick]);

  if (!target) {
    return (
      <div className="flex flex-1 items-center justify-center py-8">
        <EmptyState
          icon={<BookOpen className="h-5 w-5" aria-hidden="true" />}
          title="No citation selected"
          description="Select any citation badge under an assistant response to inspect the excerpt and open that PDF at the cited physical page."
        />
      </div>
    );
  }

  if (target.sourceUnavailable || !target.documentId) {
    return (
      <div className="space-y-3 rounded-xl border border-amber-200 bg-amber-50/70 p-4">
        <div className="flex items-start gap-2.5">
          <AlertTriangle
            className="mt-0.5 h-4 w-4 shrink-0 text-amber-600"
            aria-hidden="true"
          />
          <div>
            <p className="text-sm font-semibold text-ink">Source document deleted</p>
            <p className="mt-1 text-xs leading-relaxed text-ink-secondary">
              The original PDF for page {target.pageNumber} was deleted, so its excerpt
              and file preview are no longer available.
            </p>
          </div>
        </div>
      </div>
    );
  }

  const pageUrl =
    blobUrl && loadedDocId === target.documentId
      ? `${blobUrl}#page=${target.pageNumber}`
      : null;

  return (
    <div className="flex h-full min-h-0 flex-col gap-3">
      <div className="rounded-xl border border-slate-200 bg-slate-50/80 p-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex min-w-0 items-center gap-2">
            <FileText className="h-4 w-4 shrink-0 text-brand-600" aria-hidden="true" />
            <span className="truncate text-xs font-semibold text-ink">
              {target.documentTitle ?? 'Study Document'}
            </span>
          </div>
          <Badge variant="brand">Page {target.pageNumber}</Badge>
        </div>

        {target.snippet ? (
          <blockquote className="mt-2 rounded-lg border border-slate-200/80 bg-surface p-2.5 text-xs leading-relaxed text-ink-secondary">
            “{target.snippet}”
          </blockquote>
        ) : null}

        <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2">
          {showOpenInDocumentsLink ? (
            <Link
              to={`/documents/${target.documentId}?page=${target.pageNumber}`}
              className="inline-flex items-center gap-1 text-xs font-medium text-brand-600 hover:text-brand-700"
            >
              Open in Library (p. {target.pageNumber})
              <ExternalLink className="h-3 w-3" aria-hidden="true" />
            </Link>
          ) : (
            <span className="text-[11px] text-ink-muted">
              Physical PDF page {target.pageNumber}
            </span>
          )}

          {pageUrl ? (
            <a
              href={pageUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1 text-xs font-medium text-ink-secondary hover:text-ink"
            >
              Open tab
              <ExternalLink className="h-3 w-3" aria-hidden="true" />
            </a>
          ) : null}
        </div>
      </div>

      <div className="flex-1 min-h-[340px] overflow-hidden rounded-xl border border-slate-200 bg-slate-100">
        {loading ? (
          <div className="flex h-full min-h-[340px] items-center justify-center p-4 text-xs text-ink-secondary">
            Loading PDF at page {target.pageNumber}...
          </div>
        ) : loadError ? (
          <div className="flex h-full min-h-[340px] flex-col items-center justify-center gap-3 p-4 text-center">
            <p className="text-xs font-medium text-rose-700">{loadError}</p>
            <Button
              variant="outline"
              size="sm"
              onClick={() => setReloadTick((n) => n + 1)}
            >
              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
              Retry PDF Load
            </Button>
          </div>
        ) : pageUrl ? (
          <iframe
            key={`${target.documentId}-${target.pageNumber}`}
            title={`${target.documentTitle ?? 'Study Document'} - Page ${target.pageNumber}`}
            src={pageUrl}
            className="h-full min-h-[340px] w-full border-0 bg-white"
          />
        ) : null}
      </div>
    </div>
  );
}
