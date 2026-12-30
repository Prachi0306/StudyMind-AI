import { QueryClientProvider } from '@tanstack/react-query';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { ProtectedRoute, PublicOnlyRoute } from '@/components/auth/RouteGuards';
import { AppShell } from '@/components/layout/AppShell';
import { ToastProvider } from '@/components/ui/Toast';
import { AuthProvider } from '@/lib/auth/AuthContext';
import { createAppQueryClient } from '@/lib/queryClient';
import { ChatWorkspacePage } from '@/pages/ChatWorkspacePage';
import { DashboardPage } from '@/pages/DashboardPage';
import { DocumentsPage } from '@/pages/DocumentsPage';
import { FlashcardDeckPage } from '@/pages/FlashcardDeckPage';
import { FlashcardsPage } from '@/pages/FlashcardsPage';
import { FlashcardStudyPage } from '@/pages/FlashcardStudyPage';
import { HistoryPage } from '@/pages/HistoryPage';
import { LoginPage } from '@/pages/LoginPage';
import { NotFoundPage } from '@/pages/NotFoundPage';
import { QuizAttemptPage } from '@/pages/QuizAttemptPage';
import { QuizCenterPage } from '@/pages/QuizCenterPage';
import { SettingsPage } from '@/pages/SettingsPage';
import { SignupPage } from '@/pages/SignupPage';

export function AppRoutes() {
  return (
    <Routes>
      <Route element={<PublicOnlyRoute />}>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/signup" element={<SignupPage />} />
      </Route>

      <Route element={<ProtectedRoute />}>
        <Route element={<AppShell />}>
          <Route path="/" element={<DashboardPage />} />
          <Route path="/documents" element={<DocumentsPage />} />
          <Route path="/documents/:id" element={<DocumentsPage />} />
          <Route path="/chat" element={<Navigate to="/chat/new" replace />} />
          <Route path="/chat/new" element={<ChatWorkspacePage />} />
          <Route path="/chat/:id" element={<ChatWorkspacePage />} />
          <Route path="/quizzes" element={<QuizCenterPage />} />
          <Route path="/quizzes/new" element={<QuizCenterPage />} />
          <Route path="/quizzes/:id" element={<QuizCenterPage />} />
          <Route path="/attempts/:id" element={<QuizAttemptPage />} />
          <Route path="/flashcards" element={<FlashcardsPage />} />
          <Route path="/flashcards/study" element={<FlashcardStudyPage />} />
          <Route path="/flashcards/decks/:id" element={<FlashcardDeckPage />} />
          <Route path="/flashcards/decks/:id/study" element={<FlashcardStudyPage />} />
          <Route path="/history" element={<HistoryPage />} />
          <Route path="/settings" element={<SettingsPage />} />
          <Route path="*" element={<NotFoundPage />} />
        </Route>
      </Route>
    </Routes>
  );
}

export function App() {
  const queryClient = createAppQueryClient();

  return (
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <AuthProvider>
          <BrowserRouter>
            <AppRoutes />
          </BrowserRouter>
        </AuthProvider>
      </ToastProvider>
    </QueryClientProvider>
  );
}

export default App;
