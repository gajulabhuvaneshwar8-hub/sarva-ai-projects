import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from "react";
import type { Session, User } from "@supabase/supabase-js";
import { isSupabaseConfigured, supabase } from "../services/supabase";
import { fetchCurrentProfile } from "../services/api";
import type { UserProfileResponse } from "../types/api";

interface AuthResult {
  error: string | null;
  requiresEmailConfirmation?: boolean;
}

interface AuthContextValue {
  isConfigured: boolean;
  loading: boolean;
  isPasswordRecovery: boolean;
  session: Session | null;
  user: User | null;
  accessToken: string | null;
  profile: UserProfileResponse | null;
  profileError: string | null;
  signUp: (params: {
    email: string;
    password: string;
    fullName: string;
  }) => Promise<AuthResult>;
  signIn: (params: { email: string; password: string }) => Promise<AuthResult>;
  signOut: () => Promise<AuthResult>;
  requestPasswordReset: (email: string) => Promise<AuthResult>;
  updatePassword: (newPassword: string) => Promise<AuthResult>;
  refreshProfile: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

const UNCONFIGURED_ERROR =
  "Supabase authentication is not configured. Set VITE_SUPABASE_URL and VITE_SUPABASE_ANON_KEY in frontend/.env.";

function mapAuthError(rawMessage: string): string {
  const lower = rawMessage.toLowerCase();
  if (lower.includes("invalid login credentials")) {
    return "Incorrect email or password. Please check your credentials and try again.";
  }
  if (lower.includes("email not confirmed")) {
    return "Your email address has not been confirmed yet. Check your inbox for the verification link.";
  }
  if (lower.includes("user already registered") || lower.includes("already been registered")) {
    return "An account with this email already exists. Try signing in or resetting your password.";
  }
  if (lower.includes("rate limit") || lower.includes("too many requests")) {
    return "Too many authentication attempts. Please wait a moment and try again.";
  }
  if (lower.includes("failed to fetch") || lower.includes("network")) {
    return "Unable to reach the authentication service. Check your internet connection and retry.";
  }
  if (lower.includes("jwt expired") || lower.includes("session expired")) {
    return "Your session has expired. Please sign in again.";
  }
  return rawMessage;
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<Session | null>(null);
  const [loading, setLoading] = useState<boolean>(isSupabaseConfigured);
  const [isPasswordRecovery, setIsPasswordRecovery] = useState<boolean>(false);
  const [profile, setProfile] = useState<UserProfileResponse | null>(null);
  const [profileError, setProfileError] = useState<string | null>(null);

  const accessToken = session?.access_token ?? null;
  const user = session?.user ?? null;

  const refreshProfile = useCallback(async () => {
    if (!accessToken) {
      setProfile(null);
      setProfileError(null);
      return;
    }
    try {
      setProfileError(null);
      const data = await fetchCurrentProfile(accessToken);
      setProfile(data);
    } catch (err) {
      setProfile(null);
      setProfileError(
        err instanceof Error
          ? err.message
          : "Unable to sync user profile from backend API."
      );
    }
  }, [accessToken]);

  useEffect(() => {
    if (!supabase) {
      setLoading(false);
      return;
    }

    let active = true;

    supabase.auth
      .getSession()
      .then(({ data, error }) => {
        if (!active) return;
        if (error) {
          console.error("Failed to read auth session:", error.message);
          setSession(null);
        } else {
          setSession(data.session ?? null);
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    const {
      data: { subscription },
    } = supabase.auth.onAuthStateChange((event, nextSession) => {
      if (!active) return;
      if (event === "PASSWORD_RECOVERY") {
        setIsPasswordRecovery(true);
      } else if (event === "SIGNED_OUT") {
        setIsPasswordRecovery(false);
      }
      setSession(nextSession);
      if (!nextSession) {
        setProfile(null);
        setProfileError(null);
      }
    });

    return () => {
      active = false;
      subscription.unsubscribe();
    };
  }, []);

  useEffect(() => {
    if (accessToken) {
      void refreshProfile();
    }
  }, [accessToken, refreshProfile]);

  const signUp = useCallback(
    async ({
      email,
      password,
      fullName,
    }: {
      email: string;
      password: string;
      fullName: string;
    }): Promise<AuthResult> => {
      if (!supabase) return { error: UNCONFIGURED_ERROR };
      const { data, error } = await supabase.auth.signUp({
        email: email.trim(),
        password,
        options: {
          data: { full_name: fullName.trim() },
          emailRedirectTo: `${window.location.origin}/login`,
        },
      });
      if (error) return { error: mapAuthError(error.message) };
      // When email confirmation is enabled, Supabase returns a user with empty identities
      // instead of an error for duplicate email sign-ups to prevent account enumeration.
      if (data.user && Array.isArray(data.user.identities) && data.user.identities.length === 0) {
        return {
          error:
            "An account with this email may already exist. Try signing in or using Forgot password.",
        };
      }
      const requiresEmailConfirmation = !data.session;
      return { error: null, requiresEmailConfirmation };
    },
    []
  );

  const signIn = useCallback(
    async ({ email, password }: { email: string; password: string }): Promise<AuthResult> => {
      if (!supabase) return { error: UNCONFIGURED_ERROR };
      const { error } = await supabase.auth.signInWithPassword({
        email: email.trim(),
        password,
      });
      if (error) return { error: mapAuthError(error.message) };
      return { error: null };
    },
    []
  );

  const signOut = useCallback(async (): Promise<AuthResult> => {
    if (!supabase) return { error: UNCONFIGURED_ERROR };
    const { error } = await supabase.auth.signOut();
    if (error) return { error: mapAuthError(error.message) };
    setSession(null);
    setProfile(null);
    setIsPasswordRecovery(false);
    return { error: null };
  }, []);

  const requestPasswordReset = useCallback(async (email: string): Promise<AuthResult> => {
    if (!supabase) return { error: UNCONFIGURED_ERROR };
    const { error } = await supabase.auth.resetPasswordForEmail(email.trim(), {
      redirectTo: `${window.location.origin}/reset-password`,
    });
    if (error) return { error: mapAuthError(error.message) };
    return { error: null };
  }, []);

  const updatePassword = useCallback(async (newPassword: string): Promise<AuthResult> => {
    if (!supabase) return { error: UNCONFIGURED_ERROR };
    const { error } = await supabase.auth.updateUser({ password: newPassword });
    if (error) return { error: mapAuthError(error.message) };
    setIsPasswordRecovery(false);
    return { error: null };
  }, []);

  return (
    <AuthContext.Provider
      value={{
        isConfigured: isSupabaseConfigured,
        loading,
        isPasswordRecovery,
        session,
        user,
        accessToken,
        profile,
        profileError,
        signUp,
        signIn,
        signOut,
        requestPasswordReset,
        updatePassword,
        refreshProfile,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
