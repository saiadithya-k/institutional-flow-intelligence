import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import {
  apiRequest,
  getStoredRefreshToken,
  setAuthTokens,
  setSessionExpiredHandler,
} from "@/services/apiClient";
import { ApiError, TokenPairResponse, UserProfile } from "@/types/api";

interface AuthContextValue {
  user: UserProfile | null;
  isLoading: boolean;
  isAuthenticated: boolean;
  /** The server refused us because nobody is logged in. Stays false when the server cannot be reached. */
  needsLogin: boolean;
  login: (identity: string, password: string) => Promise<void>;
  register: (email: string, username: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  hasPermission: (perm?: string) => boolean;
  reducedMotion: boolean;
  toggleReducedMotion: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export const AuthProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [user, setUser] = useState<UserProfile | null>(null);
  const [needsLogin, setNeedsLogin] = useState<boolean>(false);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [reducedMotion, setReducedMotion] = useState<boolean>(() => {
    try {
      return localStorage.getItem("ifi_reduced_motion") === "1";
    } catch {
      return false;
    }
  });

  const toggleReducedMotion = useCallback(() => {
    setReducedMotion((prev) => {
      const next = !prev;
      try {
        localStorage.setItem("ifi_reduced_motion", next ? "1" : "0");
      } catch {
        // ignore
      }
      return next;
    });
  }, []);

  const fetchMe = useCallback(async () => {
    const profile = await apiRequest<UserProfile>("/auth/me");
    setUser(profile);
    setNeedsLogin(false);
  }, []);

  useEffect(() => {
    setSessionExpiredHandler(() => {
      setUser(null);
      setNeedsLogin(true);
    });
    return () => setSessionExpiredHandler(null);
  }, []);

  useEffect(() => {
    let active = true;
    (async () => {
      const rt = getStoredRefreshToken();
      try {
        if (rt) {
          const pair = await apiRequest<TokenPairResponse>("/auth/refresh", {
            method: "POST",
            body: { refresh_token: rt },
            skipAuth: true,
          });
          setAuthTokens(pair);
        }
        const profile = await apiRequest<UserProfile>("/auth/me");
        if (active) setUser(profile);
      } catch (err) {
        const refused = err instanceof ApiError && err.status === 401;
        // Keep the saved session when the server is only unreachable, for example while it restarts.
        if (refused) setAuthTokens(null);
        if (active) {
          setUser(null);
          setNeedsLogin(refused);
        }
      } finally {
        if (active) setIsLoading(false);
      }
    })();
    return () => {
      active = false;
    };
  }, []);

  const login = useCallback(
    async (identity: string, password: string) => {
      const pair = await apiRequest<TokenPairResponse>("/auth/login", {
        method: "POST",
        body: { identity, password },
        skipAuth: true,
      });
      setAuthTokens(pair);
      await fetchMe();
    },
    [fetchMe]
  );

  const register = useCallback(
    async (email: string, username: string, password: string) => {
      await apiRequest<UserProfile>("/auth/register", {
        method: "POST",
        body: { email, username, password },
        skipAuth: true,
      });
      await login(username, password);
    },
    [login]
  );

  const logout = useCallback(async () => {
    try {
      await apiRequest("/auth/logout", { method: "POST" });
    } catch {
      // clear local session even if server unreachable
    } finally {
      setAuthTokens(null);
      setUser(null);
      setNeedsLogin(true);
    }
  }, []);

  const hasPermission = useCallback(
    (perm?: string) => {
      if (!perm) return true;
      if (!user) return false;
      if (user.is_super_admin) return true;
      return Array.isArray(user.permissions) && user.permissions.includes(perm);
    },
    [user]
  );

  return (
    <AuthContext.Provider
      value={{
        user,
        isLoading,
        isAuthenticated: Boolean(user),
        needsLogin,
        login,
        register,
        logout,
        hasPermission,
        reducedMotion,
        toggleReducedMotion,
      }}
    >
      <div className={reducedMotion ? "reduce-motion w-full h-full" : "w-full h-full"}>{children}</div>
    </AuthContext.Provider>
  );
};

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used within AuthProvider");
  }
  return ctx;
}
