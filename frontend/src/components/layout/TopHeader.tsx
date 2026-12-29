import { ChevronDown, Menu, ShieldCheck, UserCircle2 } from 'lucide-react';
import { useLocation, useNavigate } from 'react-router-dom';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { DropdownMenu } from '@/components/ui/DropdownMenu';
import { NAV_ITEMS } from './navigation';

interface TopHeaderProps {
  onOpenMobileNav: () => void;
  mobileNavOpen: boolean;
  isConnected: boolean;
  isLoading: boolean;
  isWakingUp: boolean;
}

export function TopHeader({
  onOpenMobileNav,
  mobileNavOpen,
  isConnected,
  isLoading,
  isWakingUp,
}: TopHeaderProps) {
  const location = useLocation();
  const navigate = useNavigate();

  const currentItem = NAV_ITEMS.find((item) =>
    item.matchPrefix
      ? location.pathname.startsWith(item.matchPrefix)
      : location.pathname === item.to
  );

  const pageLabel = currentItem?.label ?? 'Workspace';

  return (
    <header className="sticky top-0 z-30 flex h-16 items-center justify-between border-b border-slate-200/90 bg-surface/95 px-4 backdrop-blur-sm sm:px-6">
      <div className="flex items-center gap-3">
        <Button
          variant="outline"
          size="icon"
          onClick={onOpenMobileNav}
          aria-label="Open navigation menu"
          aria-expanded={mobileNavOpen}
          aria-controls="mobile-navigation-drawer"
          className="lg:hidden"
        >
          <Menu className="h-4 w-4" />
        </Button>

        <div className="flex items-center gap-2">
          <span className="text-xs font-medium text-ink-muted hidden sm:inline">
            StudyMind AI
          </span>
          <span className="text-xs text-slate-300 hidden sm:inline" aria-hidden="true">
            /
          </span>
          <span className="text-sm font-semibold text-ink">{pageLabel}</span>
        </div>
      </div>

      <div className="flex items-center gap-2.5 sm:gap-3">
        {isWakingUp ? (
          <Badge variant="warning" title="Backend is waking up">
            <span className="h-1.5 w-1.5 rounded-full bg-amber-500 animate-pulse" />
            <span className="hidden sm:inline">Server waking up</span>
            <span className="sm:hidden">Waking</span>
          </Badge>
        ) : isLoading ? (
          <Badge variant="neutral">
            <span className="h-1.5 w-1.5 rounded-full bg-slate-400" />
            <span className="hidden sm:inline">Checking API</span>
            <span className="sm:hidden">API…</span>
          </Badge>
        ) : isConnected ? (
          <Badge variant="success">
            <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
            <span className="hidden sm:inline">API Connected</span>
            <span className="sm:hidden">Online</span>
          </Badge>
        ) : (
          <Badge variant="danger">
            <span className="h-1.5 w-1.5 rounded-full bg-rose-500" />
            <span className="hidden sm:inline">API Offline</span>
            <span className="sm:hidden">Offline</span>
          </Badge>
        )}

        <DropdownMenu
          label="Account preview menu"
          trigger={({ open, toggle }) => (
            <button
              type="button"
              onClick={toggle}
              aria-expanded={open}
              aria-haspopup="menu"
              className="inline-flex h-9 items-center gap-2 rounded-lg border border-slate-200 bg-surface px-2.5 text-sm font-medium text-ink transition-colors hover:bg-slate-50"
            >
              <UserCircle2 className="h-4 w-4 text-ink-muted" aria-hidden="true" />
              <span className="hidden sm:inline">Student Preview</span>
              <ChevronDown className="h-3.5 w-3.5 text-ink-muted" aria-hidden="true" />
            </button>
          )}
          items={[
            {
              id: 'auth-status',
              label: 'Authentication (M2)',
              description: 'Argon2id + HttpOnly refresh tokens activate in Milestone 2.',
              icon: <ShieldCheck className="h-4 w-4" />,
              disabled: true,
            },
            {
              id: 'settings-link',
              label: 'Workspace & Limits',
              description: 'Inspect V1 limits and backend health.',
              onSelect: () => navigate('/settings'),
            },
          ]}
        />
      </div>
    </header>
  );
}
