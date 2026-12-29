import { useEffect, useRef, useState, type ReactNode } from 'react';
import { cn } from '@/lib/cn';

export interface DropdownItem {
  id: string;
  label: string;
  description?: string;
  icon?: ReactNode;
  disabled?: boolean;
  onSelect?: () => void;
}

export interface DropdownMenuProps {
  trigger: (props: { open: boolean; toggle: () => void }) => ReactNode;
  items: DropdownItem[];
  align?: 'left' | 'right';
  label: string;
}

export function DropdownMenu({
  trigger,
  items,
  align = 'right',
  label,
}: DropdownMenuProps) {
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;

    const handlePointerDown = (event: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setOpen(false);
      }
    };

    document.addEventListener('mousedown', handlePointerDown);
    window.addEventListener('keydown', handleKeyDown);
    return () => {
      document.removeEventListener('mousedown', handlePointerDown);
      window.removeEventListener('keydown', handleKeyDown);
    };
  }, [open]);

  return (
    <div ref={containerRef} className="relative inline-block">
      {trigger({ open, toggle: () => setOpen((prev) => !prev) })}
      {open ? (
        <div
          role="menu"
          aria-label={label}
          className={cn(
            'absolute z-40 mt-2 w-64 rounded-xl border border-slate-200 bg-surface p-1.5 shadow-elevated',
            align === 'right' ? 'right-0' : 'left-0'
          )}
        >
          {items.map((item) => (
            <button
              key={item.id}
              type="button"
              role="menuitem"
              disabled={item.disabled}
              onClick={() => {
                if (item.disabled) return;
                item.onSelect?.();
                setOpen(false);
              }}
              className={cn(
                'flex w-full items-start gap-2.5 rounded-lg px-3 py-2 text-left text-sm transition-colors',
                item.disabled
                  ? 'cursor-not-allowed opacity-60'
                  : 'hover:bg-slate-100 text-ink'
              )}
            >
              {item.icon ? <span className="mt-0.5 shrink-0 text-ink-muted">{item.icon}</span> : null}
              <span className="flex flex-col">
                <span className="font-medium text-ink">{item.label}</span>
                {item.description ? (
                  <span className="text-xs text-ink-muted">{item.description}</span>
                ) : null}
              </span>
            </button>
          ))}
        </div>
      ) : null}
    </div>
  );
}
