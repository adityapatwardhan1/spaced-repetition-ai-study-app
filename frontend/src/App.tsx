import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { Navigate, Route, Routes } from 'react-router-dom'

import { Layout } from '@/components/Layout'
import { SessionPlayer } from '@/routes/SessionPlayer'
import { SessionResults } from '@/routes/SessionResults'
import { StudySetDetail } from '@/routes/StudySetDetail'
import { StudySetList } from '@/routes/StudySetList'
import { ThemeProvider } from '@/themes'

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 10_000,
      retry: 1,
      refetchOnWindowFocus: false,
    },
  },
})

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <ThemeProvider>
        <Routes>
          <Route element={<Layout />}>
            <Route path="/" element={<StudySetList />} />
            <Route path="/sets/:id" element={<StudySetDetail />} />
            <Route path="/sessions/:id" element={<SessionPlayer />} />
            <Route path="/sessions/:id/results" element={<SessionResults />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Route>
        </Routes>
      </ThemeProvider>
    </QueryClientProvider>
  )
}
