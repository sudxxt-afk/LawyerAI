import { useEffect, lazy, Suspense } from 'react'
import { Routes, Route, Navigate, Outlet, useLocation } from 'react-router-dom'
import { AuthProvider, useAuth } from './auth'
import { Header, AppLayout } from './components/ui'
import Landing from './pages/Landing'
import { Login, Register, Forgot, Reset } from './pages/Auth'
import { Privacy, Terms, Offer, NotFound } from './pages/Legal'
const Dashboard = lazy(() => import('./pages/Dashboard'))
const ChatPage = lazy(() => import('./pages/ChatPage'))
const ContractsPage = lazy(() => import('./pages/Contracts').then((m) => ({ default: m.Contracts })))
const CategoryPage = lazy(() => import('./pages/Contracts').then((m) => ({ default: m.CategoryPage })))
const Constructor = lazy(() => import('./pages/Constructor'))
const Review = lazy(() => import('./pages/Review'))
const Documents = lazy(() => import('./pages/Documents'))
const Cases = lazy(() => import('./pages/Cases'))
const Library = lazy(() => import('./pages/Library'))
const Deadlines = lazy(() => import('./pages/Deadlines'))
const Interest395 = lazy(() => import('./pages/Interest395'))
const SalaryDelay = lazy(() => import('./pages/SalaryDelay'))
const ZppPenalty = lazy(() => import('./pages/ZppPenalty'))
const Indexation208 = lazy(() => import('./pages/Indexation208'))
const LimitationPeriod = lazy(() => import('./pages/LimitationPeriod'))
const Alimony = lazy(() => import('./pages/Alimony'))
const PricingPage = lazy(() => import('./pages/Pricing').then((m) => ({ default: m.Pricing })))
const BillingPage = lazy(() => import('./pages/Pricing').then((m) => ({ default: m.Billing })))
const Settings = lazy(() => import('./pages/Settings'))
const Admin = lazy(() => import('./pages/Admin'))
const Gosposhlina = lazy(() => import('./pages/Gosposhlina'))

function PageLoading() {
  return <div className="page"><div className="card" style={{ height: 120, marginBottom: '1rem' }} /><div className="card" style={{ height: 200 }} /><p className="muted">Загрузка страницы…</p></div>
}

function RequireAuth() {
  const { user, loading } = useAuth()
  const loc = useLocation()
  if (loading) return <div className="container page"><p className="muted">Загрузка…</p></div>
  if (!user) return <Navigate to="/login" state={{ from: loc.pathname }} replace />
  return (
    <>
      <Header />
      <AppLayout><Outlet /></AppLayout>
    </>
  )
}

function RequireAdmin() {
  const { user, loading } = useAuth()
  if (loading) return <div className="container page"><p className="muted">Загрузка…</p></div>
  if (!user) return <Navigate to="/login" replace />
  if (!user.is_admin) return <Navigate to="/app" replace />
  return (
    <>
      <Header />
      <AppLayout><Outlet /></AppLayout>
    </>
  )
}

function App() {
  useEffect(() => {
    const fs = localStorage.getItem('lawyerai_fontsize')
    if (fs) document.documentElement.style.setProperty('--font-size', `${fs}px`)
  }, [])
  return (
    <AuthProvider>
      <Routes>
        <Route path="/" element={<Landing />} />
        <Route path="/login" element={<Login />} />
        <Route path="/register" element={<Register />} />
        <Route path="/forgot" element={<Forgot />} />
        <Route path="/reset" element={<Reset />} />
        <Route path="/pricing" element={<><Header /><Suspense fallback={<div className="container page"><p className="muted">Загрузка…</p></div>}><PricingPage /></Suspense></>} />
        <Route path="/privacy" element={<Privacy />} />
        <Route path="/terms" element={<Terms />} />
        <Route path="/offer" element={<Offer />} />

        <Route element={<RequireAuth />}>
          <Route path="/app" element={<Suspense fallback={<PageLoading />}><Dashboard /></Suspense>} />
          <Route path="/app/lawyer" element={<Suspense fallback={<PageLoading />}><ChatPage mode="lawyer" /></Suspense>} />
          <Route path="/app/chat" element={<Suspense fallback={<PageLoading />}><ChatPage mode="general" /></Suspense>} />
          <Route path="/app/contracts" element={<Suspense fallback={<PageLoading />}><ContractsPage /></Suspense>} />
          <Route path="/app/contracts/category/:category" element={<Suspense fallback={<PageLoading />}><CategoryPage /></Suspense>} />
          <Route path="/app/contracts/:slug" element={<Suspense fallback={<PageLoading />}><Constructor /></Suspense>} />
          <Route path="/app/review" element={<Suspense fallback={<PageLoading />}><Review /></Suspense>} />
          <Route path="/app/gosposhlina" element={<Suspense fallback={<PageLoading />}><Gosposhlina /></Suspense>} />
          <Route path="/app/documents" element={<Suspense fallback={<PageLoading />}><Documents /></Suspense>} />
          <Route path="/app/cases" element={<Suspense fallback={<PageLoading />}><Cases /></Suspense>} />
          <Route path="/app/library" element={<Suspense fallback={<PageLoading />}><Library /></Suspense>} />
          <Route path="/app/deadlines" element={<Suspense fallback={<PageLoading />}><Deadlines /></Suspense>} />
          <Route path="/app/interest-395" element={<Suspense fallback={<PageLoading />}><Interest395 /></Suspense>} />
          <Route path="/app/salary-delay" element={<Suspense fallback={<PageLoading />}><SalaryDelay /></Suspense>} />
          <Route path="/app/zpp-penalty" element={<Suspense fallback={<PageLoading />}><ZppPenalty /></Suspense>} />
          <Route path="/app/indexation-208" element={<Suspense fallback={<PageLoading />}><Indexation208 /></Suspense>} />
          <Route path="/app/limitation-period" element={<Suspense fallback={<PageLoading />}><LimitationPeriod /></Suspense>} />
          <Route path="/app/alimony" element={<Suspense fallback={<PageLoading />}><Alimony /></Suspense>} />
          <Route path="/app/billing" element={<Suspense fallback={<PageLoading />}><BillingPage /></Suspense>} />
          <Route path="/app/settings" element={<Navigate to="/app/settings/profile" replace />} />
          <Route path="/app/settings/:tab" element={<Suspense fallback={<PageLoading />}><Settings /></Suspense>} />
        </Route>

        <Route element={<RequireAdmin />}>
          <Route path="/admin" element={<Navigate to="/admin/stats" replace />} />
          <Route path="/admin/:section" element={<Suspense fallback={<PageLoading />}><Admin /></Suspense>} />
        </Route>

        <Route path="*" element={<NotFound />} />
      </Routes>
    </AuthProvider>
  )
}

export default App
