import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { apiRequest } from './client';
import type { ReadinessStatus, SystemStatus } from './types';

export function fetchSystemStatus(onColdStart?: () => void): Promise<SystemStatus> {
  return apiRequest<SystemStatus>('/v1/system/status', { onColdStart });
}

export function fetchBackendReadiness(): Promise<ReadinessStatus> {
  return apiRequest<ReadinessStatus>('/v1/health/ready');
}

export function useSystemStatus() {
  const [isWakingUp, setIsWakingUp] = useState(false);

  const query = useQuery({
    queryKey: ['system', 'status'],
    queryFn: async () => {
      setIsWakingUp(false);
      try {
        return await fetchSystemStatus(() => setIsWakingUp(true));
      } finally {
        setIsWakingUp(false);
      }
    },
    staleTime: 30_000,
  });

  return {
    ...query,
    isWakingUp: isWakingUp && query.isFetching,
  };
}
