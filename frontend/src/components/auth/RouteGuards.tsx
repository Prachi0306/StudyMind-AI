import { Navigate, Outlet, useLocation } from 'react-router-dom';
import { BrandMark } from '@/components/layout/BrandMark';
import { LoadingState } from '@/components/ui/LoadingState';
import { useAuth } from '@/lib/auth/useAuth';

interface LocationState {
  from?: {
    pathname?: string;
    search?: string;
  };
}

function SessionCheckingScreen({ isWakingUp }: { isWakingUp: boolean }) {
  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-canvas px-4">
      <div className="w-full max-w-sm space-y-5">
        <div className="flex justify-center">
          <BrandMark />
        </div>
        <LoadingState
          variant="spinner"
          label="Verifying your StudyMind AI session..."
          isWakingUp={isWakingUp}
        />
      </div>
    </div>
  );
}

export function ProtectedRoute() {
  const { status, isWakingUp, explicitLogout } = useAuth();
  const location = useLocation();

  if (status === 'checking') {
    return <SessionCheckingScreen isWakingUp={isWakingUp} />;
  }

  if (status === 'unauthenticated') {
    return (
      <Navigate
        to="/login"
        state={explicitLogout ? undefined : { from: location }}
        replace
      />
    );
  }

  return <Outlet />;
}

export function PublicOnlyRoute() {
  const { status, isWakingUp } = useAuth();
  const location = useLocation();

  if (status === 'checking') {
    return <SessionCheckingScreen isWakingUp={isWakingUp} />;
  }

  if (status === 'authenticated') {
    const state = location.state as LocationState | null;
    const targetPath = state?.from?.pathname
      ? `${state.from.pathname}${state.from.search ?? ''}`
      : '/';
    return <Navigate to={targetPath} replace />;
  }

  return <Outlet />;
}
