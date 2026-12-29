import { useState, type ReactNode } from 'react';
import { Outlet } from 'react-router-dom';
import { useSystemStatus } from '@/lib/api/system';
import { MobileNav } from './MobileNav';
import { Sidebar } from './Sidebar';
import { TopHeader } from './TopHeader';

interface AppShellProps {
  children?: ReactNode;
}

export function AppShell({ children }: AppShellProps) {
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const { data, isLoading, isError, isWakingUp } = useSystemStatus();

  const milestoneLabel = data?.milestone ?? 'M2 Authentication';
  const isConnected = Boolean(data) && !isError;

  return (
    <div className="flex min-h-screen bg-canvas text-ink">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-50 focus:rounded-lg focus:bg-brand-600 focus:px-4 focus:py-2 focus:text-sm focus:font-medium focus:text-white"
      >
        Skip to content
      </a>

      <Sidebar milestoneLabel={milestoneLabel} />
      <MobileNav
        open={mobileNavOpen}
        onClose={() => setMobileNavOpen(false)}
        milestoneLabel={milestoneLabel}
      />

      <div className="flex min-w-0 flex-1 flex-col">
        <TopHeader
          onOpenMobileNav={() => setMobileNavOpen(true)}
          mobileNavOpen={mobileNavOpen}
          isConnected={isConnected}
          isLoading={isLoading}
          isWakingUp={isWakingUp}
        />

        <main id="main-content" className="flex-1 px-4 py-6 sm:px-6 lg:px-8">
          <div className="mx-auto w-full max-w-6xl">{children ?? <Outlet />}</div>
        </main>
      </div>
    </div>
  );
}
