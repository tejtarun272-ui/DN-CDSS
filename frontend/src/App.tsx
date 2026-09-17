/**
 * Router and query-client configuration.
 *
 * Retry policy is deliberate: a 4xx (bad input, not found) must never be retried,
 * because retrying cannot change the outcome and would double the load of a failed
 * analysis. Dependency failures and transport errors are retried once.
 */

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Navigate, Route, Routes } from 'react-router-dom';

import { AppShell } from '@/components/AppShell';
import { MetaProvider } from '@/components/MetaProvider';
import { EmptyState } from '@/components/States';
import { ApiError } from '@/lib/api';
import { AuthProvider } from '@/lib/auth';
import { AboutPage } from '@/pages/AboutPage';
import { AnalysisPage } from '@/pages/AnalysisPage';
import { AssessmentPage } from '@/pages/AssessmentPage';
import { CarePage } from '@/pages/CarePage';
import { DashboardPage } from '@/pages/DashboardPage';
import { EvidencePage } from '@/pages/EvidencePage';
import { HistoryPage } from '@/pages/HistoryPage';
import { HomePage } from '@/pages/HomePage';
import { CohortPage } from '@/pages/CohortPage';
import { LanguageSupportPage } from '@/pages/LanguageSupportPage';
import { LoginPage } from '@/pages/LoginPage';
import { ModelInfoPage } from '@/pages/ModelInfoPage';

export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 15_000,
        refetchOnWindowFocus: false,
        retry: (failureCount, error) => {
          if (error instanceof ApiError && error.status >= 400 && error.status < 500) {
            return false;
          }
          return failureCount < 1;
        },
      },
      mutations: {
        // Analysis is expensive; never silently retry it.
        retry: false,
      },
    },
  });
}

const queryClient = createQueryClient();

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      {/* Inside the query client on purpose: the provider reads sign-in
          capabilities through React Query, so the login page and the header share
          one cached answer instead of each asking the server. */}
      <AuthProvider>
      <MetaProvider>
        <Routes>
          <Route element={<AppShell />}>
            <Route index element={<HomePage />} />
            <Route path="assessment" element={<AssessmentPage />} />
            <Route path="analysis/:id" element={<AnalysisPage />} />
            <Route path="history" element={<HistoryPage />} />
            <Route path="evidence" element={<EvidencePage />} />
            <Route path="dashboard" element={<DashboardPage />} />
            <Route path="model" element={<ModelInfoPage />} />
            <Route path="languages" element={<LanguageSupportPage />} />
            <Route path="cohort" element={<CohortPage />} />
            <Route path="care" element={<CarePage />} />
            <Route path="about" element={<AboutPage />} />
            {/* Not in the primary navigation: it is reached from the account
                control, and only when the server has sign-in enabled. The route
                exists unconditionally so a direct visit gets the honest
                "not enabled here" panel instead of a 404. */}
            <Route path="login" element={<LoginPage />} />
            {/* Legacy/alias paths kept so bookmarks do not break. */}
            <Route path="analysis" element={<Navigate to="/assessment" replace />} />
            <Route
              path="*"
              element={
                <EmptyState
                  title="Page not found"
                  description="The address you followed does not match any page in this application."
                />
              }
            />
          </Route>
        </Routes>
      </MetaProvider>
      </AuthProvider>
    </QueryClientProvider>
  );
}
