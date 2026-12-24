import React, { useState } from "react";
import { Navigate, useNavigate } from "react-router-dom";
import { Button } from "@/components/ui/Button";
import { Input } from "@/components/ui/Input";
import { ErrorState } from "@/components/ui/StatePanels";
import { useAuth } from "@/features/auth/AuthContext";
import { ApiError } from "@/types/api";

export const LoginPage: React.FC = () => {
  const { isAuthenticated, login, register } = useAuth();
  const navigate = useNavigate();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [identity, setIdentity] = useState("");
  const [email, setEmail] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [isUnavailable, setIsUnavailable] = useState(false);

  if (isAuthenticated) {
    return <Navigate to="/" replace />;
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);
    setIsUnavailable(false);
    setSubmitting(true);
    try {
      if (mode === "login") {
        await login(identity, password);
      } else {
        await register(email, username, password);
      }
      navigate("/", { replace: true });
    } catch (err) {
      if (err instanceof ApiError) {
        setErrorMsg(err.message);
        setIsUnavailable(err.isNetworkError);
      } else {
        setErrorMsg("Authentication failed.");
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="min-h-screen bg-[#050504] flex items-center justify-center p-4">
      <div className="w-full max-w-md terminal-panel shadow-2xl overflow-hidden animate-panel-enter">
        <div className="terminal-copper-surface rounded-none px-6 py-5 border-b border-white/[0.08] flex items-center gap-3">
          <div className="h-9 w-9 rounded-xl bg-gradient-to-br from-[#2dd48f] to-[#0f766e] flex items-center justify-center text-[#090807]">
            <svg viewBox="0 0 24 24" className="w-5 h-5" fill="currentColor">
              <path d="M12 2L14.8 7.6L21 6.5L16.5 11.5L21 16.5L14.8 15.4L12 21L9.2 15.4L3 16.5L7.5 11.5L3 6.5L9.2 7.6L12 2Z" />
            </svg>
          </div>
          <div>
            <h1 className="text-sm font-semibold tracking-wider uppercase text-white">
              STOCK PRO — IFI Terminal
            </h1>
            <p className="text-xs text-[#e7d8cc]/80">Institutional Flow Intelligence</p>
          </div>
        </div>

        <form onSubmit={handleSubmit} className="p-6 space-y-4">
          <div className="flex rounded-full bg-[#0d0c0a] p-1 border border-white/[0.06]">
            <button
              type="button"
              onClick={() => {
                setMode("login");
                setErrorMsg(null);
              }}
              className={`flex-1 py-1.5 text-xs font-medium rounded-full transition-colors ${
                mode === "login" ? "bg-[#ea7c3f] text-white" : "text-[#8c857e] hover:text-white"
              }`}
            >
              Sign In
            </button>
            <button
              type="button"
              onClick={() => {
                setMode("register");
                setErrorMsg(null);
              }}
              className={`flex-1 py-1.5 text-xs font-medium rounded-full transition-colors ${
                mode === "register" ? "bg-[#ea7c3f] text-white" : "text-[#8c857e] hover:text-white"
              }`}
            >
              Register
            </button>
          </div>

          {errorMsg && <ErrorState message={errorMsg} isUnavailable={isUnavailable} />}

          {mode === "login" ? (
            <Input
              label="Username or Email"
              value={identity}
              onChange={(e) => setIdentity(e.target.value)}
              placeholder="analyst@ifi.local"
              required
              autoComplete="username"
            />
          ) : (
            <>
              <Input
                label="Email"
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="analyst@ifi.local"
                required
                autoComplete="email"
              />
              <Input
                label="Username"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                placeholder="analyst_01"
                required
                minLength={3}
                autoComplete="username"
              />
            </>
          )}

          <Input
            label="Password"
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder="••••••••"
            required
            minLength={8}
            autoComplete={mode === "login" ? "current-password" : "new-password"}
          />

          <Button type="submit" disabled={submitting} className="w-full rounded-full">
            {submitting
              ? "Authenticating..."
              : mode === "login"
                ? "Sign In to Terminal"
                : "Create Account (VIEWER)"}
          </Button>
        </form>
      </div>
    </div>
  );
};
