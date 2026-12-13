import { type FormEvent, useState } from "react";
import { Navigate, useNavigate } from "react-router-dom";
import { auth } from "../../api/client";
import { useAuth } from "../../app/auth";
import { ErrorNote } from "../../components/ui";

export function LoginPage() {
  const { user, setupRequired, ready } = useAuth();
  const nav = useNavigate();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  if (ready && setupRequired) return <Navigate to="/setup" replace />;
  if (user) return <Navigate to="/" replace />;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await auth.login(username, password);
      nav("/");
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="auth-screen">
      <form className="auth-card" onSubmit={submit}>
        <h1>◆ Unified Trading Platform</h1>
        <p className="muted">Sign in to continue</p>
        <label>Username<input autoFocus value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" /></label>
        <label>Password<input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" /></label>
        <ErrorNote error={error} />
        <button className="primary" disabled={busy || !username || !password}>{busy ? "Signing in…" : "Sign in"}</button>
      </form>
    </div>
  );
}

export function SetupPage() {
  const { user, setupRequired, ready } = useAuth();
  const nav = useNavigate();
  const [form, setForm] = useState({ username: "admin", display_name: "", password: "", confirm: "" });
  const [error, setError] = useState<unknown>(null);
  if (ready && !setupRequired) return <Navigate to={user ? "/" : "/login"} replace />;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (form.password !== form.confirm) {
      setError("Passwords do not match");
      return;
    }
    try {
      await auth.setup(form.username, form.password, form.display_name);
      nav("/");
    } catch (err) {
      setError(err);
    }
  };
  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) => setForm({ ...form, [k]: e.target.value });

  return (
    <div className="auth-screen">
      <form className="auth-card" onSubmit={submit}>
        <h1>First-run setup</h1>
        <p className="muted">Create the administrator account. You can add traders and viewers later under Settings → Users &amp; Roles.</p>
        <label>Username<input value={form.username} onChange={set("username")} /></label>
        <label>Display name<input value={form.display_name} onChange={set("display_name")} /></label>
        <label>Password (min 10 characters)<input type="password" value={form.password} onChange={set("password")} autoComplete="new-password" /></label>
        <label>Confirm password<input type="password" value={form.confirm} onChange={set("confirm")} autoComplete="new-password" /></label>
        <ErrorNote error={error} />
        <button className="primary" disabled={!form.username || form.password.length < 10}>Create administrator</button>
      </form>
    </div>
  );
}
