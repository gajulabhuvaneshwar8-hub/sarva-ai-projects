import { Suspense, lazy } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { AuthProvider } from "./contexts/AuthContext";
import { ThemeProvider } from "./contexts/ThemeContext";
import { PreferencesProvider } from "./contexts/PreferencesContext";
import { ToastProvider } from "./contexts/ToastContext";
import { WorkspaceProvider } from "./contexts/WorkspaceContext";
import { AppLayout } from "./components/layout/AppLayout";
import { ProtectedRoute } from "./components/auth/ProtectedRoute";
import { LoadingSkeleton } from "./components/common/StateViews";
import Dashboard from "./pages/Dashboard";
import Login from "./pages/Login";
import Register from "./pages/Register";
import ForgotPassword from "./pages/ForgotPassword";
import ResetPassword from "./pages/ResetPassword";

const Chat = lazy(() => import("./pages/Chat"));
const Documents = lazy(() => import("./pages/Documents"));
const StudyAssistant = lazy(() => import("./pages/StudyAssistant"));
const Vision = lazy(() => import("./pages/Vision"));
const Voice = lazy(() => import("./pages/Voice"));
const ExamPrep = lazy(() => import("./pages/ExamPrep"));
const Agriculture = lazy(() => import("./pages/Agriculture"));
const Weather = lazy(() => import("./pages/Weather"));
const DataAnalysis = lazy(() => import("./pages/DataAnalysis"));
const Research = lazy(() => import("./pages/Research"));
const Astrology = lazy(() => import("./pages/Astrology"));
const Coding = lazy(() => import("./pages/Coding"));
const SavedAnswers = lazy(() => import("./pages/SavedAnswers"));
const Settings = lazy(() => import("./pages/Settings"));

function RouteFallback() {
  return (
    <div className="py-6">
      <LoadingSkeleton lines={5} />
    </div>
  );
}

export default function App() {
  return (
    <ThemeProvider>
      <PreferencesProvider>
        <ToastProvider>
          <AuthProvider>
            <WorkspaceProvider>
              <BrowserRouter>
                <AppLayout>
                  <Suspense fallback={<RouteFallback />}>
                    <Routes>
                    {/* Public routes */}
                    <Route path="/" element={<Dashboard />} />
                    <Route path="/login" element={<Login />} />
                    <Route path="/register" element={<Register />} />
                    <Route path="/forgot-password" element={<ForgotPassword />} />
                    <Route path="/reset-password" element={<ResetPassword />} />

                    {/* Protected workspace routes */}
                    <Route
                      path="/chat"
                      element={
                        <ProtectedRoute>
                          <Chat />
                        </ProtectedRoute>
                      }
                    />
                    <Route
                      path="/documents"
                      element={
                        <ProtectedRoute>
                          <Documents />
                        </ProtectedRoute>
                      }
                    />
                    <Route
                      path="/vision"
                      element={
                        <ProtectedRoute>
                          <Vision />
                        </ProtectedRoute>
                      }
                    />
                    <Route
                      path="/voice"
                      element={
                        <ProtectedRoute>
                          <Voice />
                        </ProtectedRoute>
                      }
                    />
                    <Route
                      path="/study"
                      element={
                        <ProtectedRoute>
                          <StudyAssistant />
                        </ProtectedRoute>
                      }
                    />
                    <Route
                      path="/exam-prep"
                      element={
                        <ProtectedRoute>
                          <ExamPrep />
                        </ProtectedRoute>
                      }
                    />
                    <Route
                      path="/agriculture"
                      element={
                        <ProtectedRoute>
                          <Agriculture />
                        </ProtectedRoute>
                      }
                    />
                    <Route
                      path="/weather"
                      element={
                        <ProtectedRoute>
                          <Weather />
                        </ProtectedRoute>
                      }
                    />
                    <Route
                      path="/analytics"
                      element={
                        <ProtectedRoute>
                          <DataAnalysis />
                        </ProtectedRoute>
                      }
                    />
                    <Route
                      path="/research"
                      element={
                        <ProtectedRoute>
                          <Research />
                        </ProtectedRoute>
                      }
                    />
                    <Route
                      path="/astrology"
                      element={
                        <ProtectedRoute>
                          <Astrology />
                        </ProtectedRoute>
                      }
                    />
                    <Route
                      path="/coding"
                      element={
                        <ProtectedRoute>
                          <Coding />
                        </ProtectedRoute>
                      }
                    />
                    <Route
                      path="/saved"
                      element={
                        <ProtectedRoute>
                          <SavedAnswers />
                        </ProtectedRoute>
                      }
                    />
                    <Route
                      path="/settings"
                      element={
                        <ProtectedRoute>
                          <Settings />
                        </ProtectedRoute>
                      }
                    />
                    <Route path="*" element={<Navigate to="/" replace />} />
                    </Routes>
                  </Suspense>
                </AppLayout>
              </BrowserRouter>
            </WorkspaceProvider>
          </AuthProvider>
        </ToastProvider>
      </PreferencesProvider>
    </ThemeProvider>
  );
}
