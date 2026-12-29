import { Loader2 } from 'lucide-react';
import { cn } from '@/lib/cn';
import { Skeleton } from './Skeleton';

export interface LoadingStateProps {
  label?: string;
  coldStartMessage?: string;
  isWakingUp?: boolean;
  variant?: 'skeleton' | 'spinner';
  className?: string;
}

export function LoadingState({
  label = 'Loading workspace data...',
  coldStartMessage = 'Server is waking up. Cold starts on free hosting can take up to 30 seconds.',
  isWakingUp = false,
  variant = 'skeleton',
  className,
}: LoadingStateProps) {
  return (
    <div
      role="status"
      aria-live="polite"
      className={cn('space-y-3 rounded-xl border border-slate-200 bg-surface p-5', className)}
    >
      {variant === 'spinner' ? (
        <div className="flex items-center gap-2.5 text-sm text-ink-secondary">
          <Loader2 className="h-4 w-4 animate-spin text-brand-600" />
          <span>{label}</span>
        </div>
      ) : (
        <div className="space-y-3">
          <span className="sr-only">{label}</span>
          <Skeleton className="h-4 w-1/3" />
          <Skeleton className="h-10 w-full" />
          <Skeleton className="h-10 w-5/6" />
        </div>
      )}
      {isWakingUp ? (
        <p className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
          {coldStartMessage}
        </p>
      ) : null}
    </div>
  );
}
