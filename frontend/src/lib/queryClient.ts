import { QueryClient } from '@tanstack/react-query';

export function createAppQueryClient(options?: { retry?: boolean | number }): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        retry: options?.retry ?? 1,
        refetchOnWindowFocus: false,
      },
    },
  });
}

