import { NavLink, useLocation } from 'react-router-dom';
import { cn } from '@/lib/cn';
import { BrandMark } from './BrandMark';
import { NAV_ITEMS } from './navigation';

interface SidebarProps {
  milestoneLabel: string;
}

export function Sidebar({ milestoneLabel }: SidebarProps) {
  const location = useLocation();

  return (
    <aside
      aria-label="Primary sidebar"
      className="hidden lg:sticky lg:top-0 lg:flex lg:h-screen lg:w-64 lg:shrink-0 lg:flex-col lg:border-r lg:border-slate-200/90 lg:bg-surface"
    >
      <div className="flex h-16 items-center border-b border-slate-200/80 px-5">
        <NavLink to="/" className="rounded-lg focus-visible:ring-offset-2">
          <BrandMark />
        </NavLink>
      </div>

      <nav aria-label="Main navigation" className="flex-1 space-y-1 p-3">
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          const isActive = item.matchPrefix
            ? location.pathname.startsWith(item.matchPrefix)
            : location.pathname === item.to;

          return (
            <NavLink
              key={item.to}
              to={item.to}
              aria-current={isActive ? 'page' : undefined}
              className={cn(
                'flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-colors',
                isActive
                  ? 'bg-brand-50 text-brand-700'
                  : 'text-ink-secondary hover:bg-slate-100/80 hover:text-ink'
              )}
            >
              <Icon
                className={cn(
                  'h-4 w-4 shrink-0',
                  isActive ? 'text-brand-600' : 'text-ink-muted'
                )}
                aria-hidden="true"
              />
              <span>{item.label}</span>
            </NavLink>
          );
        })}
      </nav>

      <div className="border-t border-slate-200/80 p-3">
        <div className="rounded-xl border border-slate-200/90 bg-slate-50/80 p-3">
          <p className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
            Build Stage
          </p>
          <p className="mt-1 text-xs font-semibold text-ink">{milestoneLabel}</p>
          <p className="mt-0.5 text-[11px] leading-relaxed text-ink-secondary">
            Auth, PDF ingestion, grounded RAG chat, quizzes, and SM-2 flashcards are active.
          </p>
        </div>
      </div>
    </aside>
  );
}
