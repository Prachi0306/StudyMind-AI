import { LogOut, X } from 'lucide-react';
import { useEffect } from 'react';
import { NavLink, useLocation, useNavigate } from 'react-router-dom';
import { Button } from '@/components/ui/Button';
import { useAuth } from '@/lib/auth/useAuth';
import { cn } from '@/lib/cn';
import { BrandMark } from './BrandMark';
import { NAV_ITEMS } from './navigation';

interface MobileNavProps {
  open: boolean;
  onClose: () => void;
  milestoneLabel: string;
}

export function MobileNav({ open, onClose, milestoneLabel }: MobileNavProps) {
  const location = useLocation();
  const navigate = useNavigate();
  const { user, logout } = useAuth();

  const handleLogout = async () => {
    onClose();
    await logout();
    navigate('/login', { replace: true });
  };

  useEffect(() => {
    if (!open) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        onClose();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div
      id="mobile-navigation-drawer"
      role="dialog"
      aria-modal="true"
      aria-label="Mobile navigation"
      className="fixed inset-0 z-50 flex lg:hidden"
    >
      <div
        className="fixed inset-0 bg-slate-900/40 backdrop-blur-[1px]"
        onClick={onClose}
        aria-hidden="true"
      />
      <div className="relative z-10 flex w-72 max-w-[85vw] flex-col bg-surface shadow-elevated">
        <div className="flex h-16 items-center justify-between border-b border-slate-200 px-4">
          <BrandMark />
          <Button
            variant="ghost"
            size="icon"
            onClick={onClose}
            aria-label="Close navigation menu"
          >
            <X className="h-4 w-4" />
          </Button>
        </div>

        <nav aria-label="Mobile primary navigation" className="flex-1 space-y-1 p-3">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const isActive = item.matchPrefix
              ? location.pathname.startsWith(item.matchPrefix)
              : location.pathname === item.to;

            return (
              <NavLink
                key={item.to}
                to={item.to}
                onClick={onClose}
                aria-current={isActive ? 'page' : undefined}
                className={cn(
                  'flex min-h-[44px] items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-colors',
                  isActive
                    ? 'bg-brand-50 text-brand-700'
                    : 'text-ink-secondary hover:bg-slate-100 hover:text-ink'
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

        <div className="space-y-3 border-t border-slate-200 p-4">
          {user ? (
            <div className="space-y-2">
              <p className="truncate text-xs font-medium text-ink" title={user.email}>
                {user.email}
              </p>
              <Button
                variant="outline"
                size="sm"
                onClick={() => void handleLogout()}
                className="min-h-[40px] w-full justify-start"
              >
                <LogOut className="h-4 w-4" aria-hidden="true" />
                Sign out
              </Button>
            </div>
          ) : null}
          <div>
            <p className="text-xs font-semibold text-ink">{milestoneLabel}</p>
            <p className="mt-0.5 text-xs text-ink-secondary">
              PDF ingestion, RAG chat, and quizzes activate in Milestones 3–8.
            </p>
          </div>
        </div>
      </div>
    </div>
  );
}
