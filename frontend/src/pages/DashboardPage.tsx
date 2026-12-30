import {
  ArrowRight,
  BookOpenCheck,
  FileText,
  Layers,
  MessageSquareText,
  ShieldCheck,
  Upload,
} from 'lucide-react';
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
import { EmptyState } from '@/components/ui/EmptyState';
import { ErrorState } from '@/components/ui/ErrorState';
import { LoadingState } from '@/components/ui/LoadingState';
import { PageHeader } from '@/components/ui/PageHeader';
import { useConversationsQuery } from '@/lib/api/conversations';
import { useDocumentsQuery } from '@/lib/api/documents';
import { useFlashcardProgressQuery } from '@/lib/api/flashcards';
import { useQuizzesQuery } from '@/lib/api/quizzes';
import { useSystemStatus } from '@/lib/api/system';
import { useAuth } from '@/lib/auth/useAuth';
import { formatBytes } from '@/lib/format';

export function DashboardPage() {
  const { user } = useAuth();
  const { data, isLoading, isError, error, refetch, isWakingUp } = useSystemStatus();
  const docsQuery = useDocumentsQuery({ limit: 3 });
  const conversationsQuery = useConversationsQuery({ limit: 3 });
  const quizzesQuery = useQuizzesQuery({ limit: 3 });
  const flashcardProgressQuery = useFlashcardProgressQuery();

  const maxSizeLabel = data ? formatBytes(data.limits.max_upload_bytes) : '10 MB';
  const maxPages = data?.limits.max_pdf_pages ?? 100;
  const maxDocs = data?.limits.max_documents_per_user ?? 10;

  return (
    <div className="space-y-6">
      <PageHeader
        title="Welcome to StudyMind AI"
        description={
          user
            ? `Signed in as ${user.email}. Grounded PDF Q&A, page-level citations, and MCQ practice.`
            : 'Your workspace for grounded PDF Q&A, page-level citations, and targeted MCQ practice.'
        }
        badge={<Badge variant="brand">{data?.milestone ?? 'M2 Authentication'}</Badge>}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Link to="/documents">
              <Button variant="primary">
                <Upload className="h-4 w-4" aria-hidden="true" />
                Upload Study PDF
              </Button>
            </Link>
            <Link to="/chat/new">
              <Button variant="outline">
                <MessageSquareText className="h-4 w-4" aria-hidden="true" />
                AI Chat
              </Button>
            </Link>
          </div>
        }
      />

      {isLoading ? (
        <LoadingState
          label="Checking backend workspace status..."
          isWakingUp={isWakingUp}
        />
      ) : isError ? (
        <ErrorState
          title="Backend connection unavailable"
          message={
            error instanceof Error
              ? error.message
              : 'Could not reach the FastAPI service.'
          }
          onRetry={() => void refetch()}
        />
      ) : null}

      <section aria-label="Workspace overview" className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Documents in Library</CardDescription>
            <CardTitle className="text-2xl tabular-nums">
              {docsQuery.data?.total ?? 0} / {maxDocs}
            </CardTitle>
          </CardHeader>
          <CardContent>
            <p className="text-xs text-ink-muted">
              Up to {maxSizeLabel} and {maxPages} pages per PDF.
            </p>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Saved Conversations</CardDescription>
            <CardTitle className="text-2xl tabular-nums">
              {conversationsQuery.data?.total ?? 0}
            </CardTitle>
          </CardHeader>
          <CardContent>
            <p className="text-xs text-ink-muted">
              Multi-PDF grounded chat &amp; citation history active.
            </p>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Generated Quizzes</CardDescription>
            <CardTitle className="text-2xl tabular-nums">
              {quizzesQuery.data?.total ?? 0}
            </CardTitle>
          </CardHeader>
          <CardContent>
            <p className="text-xs text-ink-muted">
              Easy, Medium &amp; Hard grounded MCQ quizzes active.
            </p>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Flashcards Due</CardDescription>
            <CardTitle className="text-2xl tabular-nums">
              {flashcardProgressQuery.data?.due_today ?? 0}
            </CardTitle>
          </CardHeader>
          <CardContent className="flex items-center justify-between gap-2">
            <p className="text-xs text-ink-muted">
              {flashcardProgressQuery.data?.total_cards ?? 0} total across{' '}
              {flashcardProgressQuery.data?.total_decks ?? 0} decks.
            </p>
            <Link
              to={
                (flashcardProgressQuery.data?.due_today ?? 0) > 0
                  ? '/flashcards/study'
                  : '/flashcards'
              }
              className="inline-flex shrink-0 items-center gap-1 text-xs font-semibold text-brand-600 hover:text-brand-700"
            >
              <Layers className="h-3.5 w-3.5" aria-hidden="true" />
              Study
            </Link>
          </CardContent>
        </Card>
      </section>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader className="flex flex-row items-center justify-between gap-2">
            <div>
              <CardTitle>Document Overview</CardTitle>
              <CardDescription>
                Uploaded PDFs, extraction status, and vector readiness.
              </CardDescription>
            </div>
            <Link
              to="/documents"
              className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap text-xs font-semibold text-brand-600 hover:text-brand-700"
            >
              Open library
              <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
            </Link>
          </CardHeader>
          <CardContent>
            {docsQuery.data?.items && docsQuery.data.items.length > 0 ? (
              <ul className="divide-y divide-slate-200 rounded-xl border border-slate-200">
                {docsQuery.data.items.map((doc) => (
                  <li
                    key={doc.id}
                    className="flex items-center justify-between gap-3 px-3.5 py-2.5 text-sm"
                  >
                    <span className="truncate font-medium text-ink">{doc.title}</span>
                    <Badge
                      variant={
                        doc.status === 'ready'
                          ? 'success'
                          : doc.status === 'processing'
                            ? 'warning'
                            : 'danger'
                      }
                    >
                      {doc.status}
                    </Badge>
                  </li>
                ))}
              </ul>
            ) : (
              <EmptyState
                icon={<FileText className="h-5 w-5" aria-hidden="true" />}
                title="No documents uploaded yet"
                description="Upload lecture notes or textbook chapters to extract pages and index them."
                action={
                  <Link to="/documents">
                    <Button variant="outline" size="sm">
                      Go to My Documents
                    </Button>
                  </Link>
                }
              />
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex flex-row items-center justify-between gap-2">
            <div>
              <CardTitle>Recent Conversations</CardTitle>
              <CardDescription>
                Resume previous multi-PDF study sessions and citations.
              </CardDescription>
            </div>
            <Link
              to="/history"
              className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap text-xs font-semibold text-brand-600 hover:text-brand-700"
            >
              View history
              <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
            </Link>
          </CardHeader>
          <CardContent>
            {conversationsQuery.data?.items && conversationsQuery.data.items.length > 0 ? (
              <ul className="divide-y divide-slate-200 rounded-xl border border-slate-200">
                {conversationsQuery.data.items.map((conv) => (
                  <li
                    key={conv.id}
                    className="flex items-center justify-between gap-3 px-3.5 py-2.5 text-sm"
                  >
                    <Link
                      to={`/chat/${conv.id}`}
                      className="truncate font-medium text-ink hover:text-brand-600"
                    >
                      {conv.title}
                    </Link>
                    <Badge variant="neutral">
                      {conv.documents.length} PDF{conv.documents.length === 1 ? '' : 's'}
                    </Badge>
                  </li>
                ))}
              </ul>
            ) : (
              <EmptyState
                icon={<MessageSquareText className="h-5 w-5" aria-hidden="true" />}
                title="No conversations yet"
                description="Select one or more Ready PDFs to ask questions grounded in your own study material."
                action={
                  <Link to="/chat/new">
                    <Button variant="outline" size="sm">
                      Start Study Chat
                    </Button>
                  </Link>
                }
              />
            )}
          </CardContent>
        </Card>
      </div>

      <div className="grid gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader className="flex flex-row items-center justify-between gap-2">
            <div>
              <CardTitle>Quiz Overview</CardTitle>
              <CardDescription>
                Practice retrieval with source-backed MCQ assessments.
              </CardDescription>
            </div>
            <Link
              to="/quizzes"
              className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap text-xs font-semibold text-brand-600 hover:text-brand-700"
            >
              Quiz Center
              <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
            </Link>
          </CardHeader>
          <CardContent>
            {quizzesQuery.data?.items && quizzesQuery.data.items.length > 0 ? (
              <ul className="divide-y divide-slate-200 rounded-xl border border-slate-200">
                {quizzesQuery.data.items.map((quiz) => (
                  <li
                    key={quiz.id}
                    className="flex items-center justify-between gap-3 px-3.5 py-2.5 text-sm"
                  >
                    <Link
                      to={`/quizzes/${quiz.id}`}
                      className="truncate font-medium text-ink hover:text-brand-600"
                    >
                      {quiz.title}
                    </Link>
                    <Badge
                      variant={
                        quiz.status === 'ready'
                          ? 'success'
                          : quiz.status === 'generating'
                            ? 'warning'
                            : 'danger'
                      }
                    >
                      {quiz.difficulty} ·{' '}
                      {quiz.latest_score_percentage !== null
                        ? `${quiz.latest_score_percentage}%`
                        : quiz.status}
                    </Badge>
                  </li>
                ))}
              </ul>
            ) : (
              <EmptyState
                icon={<BookOpenCheck className="h-5 w-5" aria-hidden="true" />}
                title="No quizzes generated yet"
                description="Generate Easy, Medium, or Hard MCQ quizzes across selected documents and review explanations with page citations."
                action={
                  <Link to="/quizzes/new">
                    <Button variant="outline" size="sm">
                      Open Quiz Builder
                    </Button>
                  </Link>
                }
              />
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <ShieldCheck className="h-4 w-4 text-brand-600" aria-hidden="true" />
              Workspace Capabilities
            </CardTitle>
            <CardDescription>Verified active modules</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3 text-xs text-ink-secondary">
            <p className="leading-relaxed">
              Multi-PDF RAG retrieval, grounded page citations, and conversation history run
              over PostgreSQL chunks and Qdrant filters.
            </p>
            <ul className="space-y-1.5 text-ink">
              <li className="flex items-center justify-between">
                <span>Auth &amp; sessions</span>
                <Badge variant="success">Active</Badge>
              </li>
              <li className="flex items-center justify-between">
                <span>PDF upload &amp; ingestion</span>
                <Badge variant="success">Active</Badge>
              </li>
              <li className="flex items-center justify-between">
                <span>Grounded RAG &amp; citations</span>
                <Badge variant="success">Active</Badge>
              </li>
              <li className="flex items-center justify-between">
                <span>MCQ Quiz engine</span>
                <Badge variant="success">Active</Badge>
              </li>
              <li className="flex items-center justify-between">
                <span>SM-2 Flashcards</span>
                <Badge variant="success">Active</Badge>
              </li>
            </ul>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
