import { ChevronDown, LogOut, Menu, Settings, UserCircle2 } from 'lucide-react';
import { useLocation, useNavigate } from 'react-router-dom';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { DropdownMenu } from '@/components/ui/DropdownMenu';
import { useAuth } from '@/lib/auth/useAuth';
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
  const { user, logout } = useAuth();

  const handleLogout = async () => {
    await logout();
    navigate('/login', { replace: true });
  };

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
          label="Account menu"
          trigger={({ open, toggle }) => (
            <button
              type="button"
              onClick={toggle}
              aria-label={user?.email ? `Account menu for ${user.email}` : 'Account menu'}
              aria-expanded={open}
              aria-haspopup="menu"
              className="inline-flex h-9 max-w-[200px] items-center gap-2 rounded-lg border border-slate-200 bg-surface px-2.5 text-sm font-medium text-ink transition-colors hover:bg-slate-50"
            >
              <UserCircle2 className="h-4 w-4 shrink-0 text-ink-muted" aria-hidden="true" />
              <span className="hidden truncate sm:inline">
                {user?.email ?? 'Account'}
              </span>
              <ChevronDown className="h-3.5 w-3.5 shrink-0 text-ink-muted" aria-hidden="true" />
            </button>
          )}
          items={[
            {
              id: 'account-identity',
              label: user?.email ?? 'Signed in',
              description: 'Active session (in-memory JWT + rotating cookie)',
              icon: <UserCircle2 className="h-4 w-4" />,
              disabled: true,
            },
            {
              id: 'settings-link',
              label: 'Account & Limits',
              description: 'Inspect session details, V1 limits, and API health.',
              icon: <Settings className="h-4 w-4" />,
              onSelect: () => navigate('/settings'),
            },
            {
              id: 'logout-action',
              label: 'Sign out',
              description: 'Revoke session and clear cookies.',
              icon: <LogOut className="h-4 w-4" />,
              onSelect: () => void handleLogout(),
            },
          ]}
        />
      </div>
    </header>
  );
}
