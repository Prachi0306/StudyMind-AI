import { forwardRef, type InputHTMLAttributes } from 'react';
import { cn } from '@/lib/cn';

export type InputProps = InputHTMLAttributes<HTMLInputElement>;

export const Input = forwardRef<HTMLInputElement, InputProps>(
  ({ className, type = 'text', ...props }, ref) => (
    <input
      ref={ref}
      type={type}
      className={cn(
        'flex h-9 w-full rounded-lg border border-slate-200 bg-surface px-3 py-1.5 text-sm text-ink placeholder:text-ink-muted shadow-sm transition-colors',
        'hover:border-slate-300 focus-visible:border-brand-600 disabled:cursor-not-allowed disabled:bg-slate-50 disabled:text-ink-muted',
        className
      )}
      {...props}
    />
  )
);

Input.displayName = 'Input';
