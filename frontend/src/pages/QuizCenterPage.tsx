import { BookOpenCheck, FileText, Sparkles } from 'lucide-react';
import { useState } from 'react';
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
import { Label } from '@/components/ui/Label';
import { LoadingState } from '@/components/ui/LoadingState';
import { PageHeader } from '@/components/ui/PageHeader';
import { Tooltip } from '@/components/ui/Tooltip';
import { useSystemStatus } from '@/lib/api/system';
import { cn } from '@/lib/cn';

type Difficulty = 'easy' | 'medium' | 'hard';

const DIFFICULTIES: { id: Difficulty; label: string; summary: string }[] = [
  { id: 'easy', label: 'Easy', summary: 'Recall & core definitions' },
  { id: 'medium', label: 'Medium', summary: 'Conceptual explanations' },
  { id: 'hard', label: 'Hard', summary: 'Cross-passage synthesis' },
];

export function QuizCenterPage() {
  const { data, isLoading, isError, error, refetch, isWakingUp } = useSystemStatus();
  const [difficulty, setDifficulty] = useState<Difficulty>('medium');
  const [questionCount, setQuestionCount] = useState(10);

  const maxQuestions = data?.limits.max_quiz_questions ?? 30;
  const maxSelectedDocs = data?.limits.max_selected_docs ?? 5;

  return (
    <div className="space-y-6">
      <PageHeader
        title="Quiz Center"
        description="Generate source-grounded MCQ quizzes across Easy, Medium, and Hard difficulty levels."
        badge={<Badge variant="neutral">Quiz Engine in M8</Badge>}
      />

      {isLoading ? (
        <LoadingState label="Loading Quiz Center..." isWakingUp={isWakingUp} />
      ) : isError ? (
        <ErrorState
          title="Quiz Center unavailable"
          message={
            error instanceof Error
              ? error.message
              : 'Unable to reach the FastAPI backend.'
          }
          onRetry={() => void refetch()}
        />
      ) : (
        <div className="grid gap-6 lg:grid-cols-5">
          <Card className="lg:col-span-2">
            <CardHeader>
              <CardTitle>Create MCQ Quiz</CardTitle>
              <CardDescription>
                Configure difficulty, question count, and source PDFs.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-5">
              <div className="space-y-2">
                <Label>Difficulty</Label>
                <div
                  role="radiogroup"
                  aria-label="Quiz difficulty"
                  className="grid gap-2"
                >
                  {DIFFICULTIES.map((level) => {
                    const selected = difficulty === level.id;
                    return (
                      <button
                        key={level.id}
                        type="button"
                        role="radio"
                        aria-checked={selected}
                        onClick={() => setDifficulty(level.id)}
                        className={cn(
                          'flex items-center justify-between rounded-xl border px-3.5 py-2.5 text-left transition-colors',
                          selected
                            ? 'border-brand-600 bg-brand-50/70'
                            : 'border-slate-200 bg-surface hover:bg-slate-50'
                        )}
                      >
                        <div>
                          <p className="text-sm font-semibold text-ink">{level.label}</p>
                          <p className="text-xs text-ink-secondary">{level.summary}</p>
                        </div>
                        <span
                          className={cn(
                            'h-4 w-4 rounded-full border-2',
                            selected
                              ? 'border-brand-600 bg-brand-600'
                              : 'border-slate-300 bg-surface'
                          )}
                          aria-hidden="true"
                        />
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="quiz-question-count">
                  Question Count (1–{maxQuestions})
                </Label>
                <Input
                  id="quiz-question-count"
                  type="number"
                  min={1}
                  max={maxQuestions}
                  value={questionCount}
                  onChange={(e) => {
                    const next = Number(e.target.value);
                    if (!Number.isNaN(next)) {
                      setQuestionCount(Math.min(maxQuestions, Math.max(1, next)));
                    }
                  }}
                />
              </div>

              <div className="space-y-1.5">
                <Label>Selected Documents (0 / {maxSelectedDocs})</Label>
                <div className="flex items-center gap-2.5 rounded-xl border border-dashed border-slate-200 bg-slate-50/70 p-3 text-xs text-ink-secondary">
                  <FileText className="h-4 w-4 shrink-0 text-ink-muted" aria-hidden="true" />
                  <span>
                    Ready PDF selection unlocks once document ingestion (M3–M4) is active.
                  </span>
                </div>
              </div>

              <Tooltip content="Quiz generation activates in Milestone 8" className="w-full">
                <Button disabled className="w-full">
                  <Sparkles className="h-4 w-4" aria-hidden="true" />
                  Generate Quiz (M8)
                </Button>
              </Tooltip>
            </CardContent>
          </Card>

          <Card className="lg:col-span-3">
            <CardHeader>
              <CardTitle>Quiz History &amp; Attempts</CardTitle>
              <CardDescription>
                Completed scores, answer explanations, and page references.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <EmptyState
                icon={<BookOpenCheck className="h-5 w-5" aria-hidden="true" />}
                title="No quizzes generated yet"
                description="Once Milestone 8 ships, generated quizzes and immutable attempt reviews will appear here. Answer keys stay hidden until submission."
              />
            </CardContent>
          </Card>
        </div>
      )}
    </div>
  );
}
