import { useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { Card } from "../components/common";
import { api, ApiError } from "../services/api";

export function Login() {
  const [params] = useSearchParams();
  const nav = useNavigate();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string>();
  const next = params.get("next");
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(undefined);
    try {
      await api.login(email, password, mode === "register");
      nav(next && next.startsWith("/") && !next.startsWith("//") ? next : "/dashboards");
    } catch (err) { setError(err instanceof ApiError ? err.message : "Sign-in failed"); }
  };
  return (
    <div className="page narrow">
      <Card title={mode === "login" ? "Sign in" : "Create an account"}>
        <p className="muted">An account lets you save dashboards. Exploring and downloading data needs no account.</p>
        <form onSubmit={submit} className="stack">
          <label>E-mail<input type="email" required autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} /></label>
          <label>Password<input type="password" required minLength={mode === "register" ? 10 : 1}
                                autoComplete={mode === "login" ? "current-password" : "new-password"} value={password} onChange={(e) => setPassword(e.target.value)} />
            {mode === "register" && <span className="muted small">At least 10 characters.</span>}</label>
          {error && <p className="error" role="alert">{error}</p>}
          <button className="btn" type="submit">{mode === "login" ? "Sign in" : "Create account"}</button>
        </form>
        <button className="link" onClick={() => setMode(mode === "login" ? "register" : "login")}>
          {mode === "login" ? "No account? Create one" : "Have an account? Sign in"}</button>
      </Card>
    </div>
  );
}
