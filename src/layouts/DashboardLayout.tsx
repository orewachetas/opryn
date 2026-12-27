import { useEffect, useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { LayoutDashboard, Folder, Rocket, Activity, Settings, BookOpen, LogOut, GitBranch } from 'lucide-react';
import { cn } from '../lib/utils';
import { devLogin, getAuthProviders, getMe, logout, type User } from '../lib/api';

export default function DashboardLayout({ children }: { children: React.ReactNode }) {
  const location = useLocation();
  const [user, setUser] = useState<User | null>(null);
  const [authChecked, setAuthChecked] = useState(false);
  const [email, setEmail] = useState('dev@opryn.dev');
  const [username, setUsername] = useState('developer');
  const [authError, setAuthError] = useState<string | null>(null);
  const [signingIn, setSigningIn] = useState(false);
  const [githubConfigured, setGithubConfigured] = useState(true);

  useEffect(() => {
    Promise.all([getMe(), getAuthProviders()]).then(([u, providers]) => {
      setUser(u);
      setGithubConfigured(providers.github_configured);
      setAuthChecked(true);
    });
  }, []);

  const handleDevLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setAuthError(null);
    setSigningIn(true);
    try {
      const loggedIn = await devLogin(email, username);
      setUser(loggedIn);
    } catch (err) {
      setAuthError(err instanceof Error ? err.message : 'Sign-in failed');
    } finally {
      setSigningIn(false);
    }
  };

  const handleLogout = async () => {
    await logout();
    setUser(null);
  };

  const navItems = [
    { name: 'Overview', path: '/dashboard', icon: LayoutDashboard },
    { name: 'New Project', path: '/new', icon: Rocket },
    { name: 'Projects', path: '/dashboard', icon: Folder },
    { name: 'Usage', path: '#', icon: Activity },
    { name: 'Logs', path: '#', icon: BookOpen },
    { name: 'Settings', path: '#', icon: Settings },
  ];

  if (!authChecked) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-background text-muted-foreground text-sm">
        Checking session...
      </div>
    );
  }

  if (!user) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-background text-foreground p-6">
        <div className="w-full max-w-md bg-card border border-border/50 rounded-xl p-8 space-y-6">
          <div>
            <Link to="/" className="text-lg font-bold tracking-tight">OPRYN</Link>
            <h1 className="text-2xl font-bold mt-3">Sign in to Control Plane</h1>
            <p className="text-sm text-muted-foreground mt-1">
              Authenticate to manage projects, sandboxes, and *.opryn.dev domains.
            </p>
          </div>

          {githubConfigured ? (
            <a
              href="/api/auth/github/login"
              className="w-full flex items-center justify-center gap-2 bg-primary text-primary-foreground px-4 py-2.5 rounded-md text-sm font-medium hover:bg-primary/90 transition-colors"
            >
              <GitBranch className="w-4 h-4" />
              Continue with GitHub
            </a>
          ) : (
            <div className="border border-border/60 bg-muted/30 rounded-md p-3 text-xs text-muted-foreground">
              GitHub OAuth is not configured yet (add <code className="text-foreground">GITHUB_CLIENT_ID</code> &amp;{' '}
              <code className="text-foreground">GITHUB_CLIENT_SECRET</code> to <code className="text-foreground">backend/.env</code>).
              Use Local Dev Sign-In below.
            </div>
          )}

          <div className="relative flex py-2 items-center">
            <div className="flex-grow border-t border-border/60" />
            <span className="flex-shrink mx-3 text-xs text-muted-foreground uppercase">Development Sign-In</span>
            <div className="flex-grow border-t border-border/60" />
          </div>

          <form onSubmit={handleDevLogin} className="space-y-4">
            <div>
              <label className="block text-xs font-medium text-muted-foreground mb-1">Email</label>
              <input
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
                className="w-full bg-background border border-border rounded-md px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-muted-foreground mb-1">Username</label>
              <input
                type="text"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                required
                className="w-full bg-background border border-border rounded-md px-3 py-2 text-sm"
              />
            </div>
            {authError && <p className="text-xs text-red-400">{authError}</p>}
            <button
              type="submit"
              disabled={signingIn}
              className="w-full bg-secondary text-secondary-foreground border border-border px-4 py-2 rounded-md text-sm font-medium hover:bg-muted transition-colors disabled:opacity-50"
            >
              {signingIn ? 'Signing in...' : 'Sign in (Local Dev)'}
            </button>
          </form>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen flex bg-background text-foreground">
      <aside className="w-64 border-r border-border/40 bg-card hidden md:flex flex-col h-screen sticky top-0">
        <div className="h-16 flex items-center px-6 border-b border-border/40">
          <Link to="/" className="flex items-center gap-2 font-bold text-xl tracking-tight">
            <div className="w-8 h-8 bg-primary rounded-md flex items-center justify-center text-primary-foreground">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" className="w-5 h-5">
                <path strokeLinecap="round" strokeLinejoin="round" d="M13 10V3L4 14h7v7l9-11h-7z" />
              </svg>
            </div>
            OPRYN
          </Link>
        </div>
        <nav className="flex-1 p-4 space-y-1">
          {navItems.map((item) => (
            <Link
              key={item.name}
              to={item.path}
              className={cn(
                "flex items-center gap-3 px-3 py-2 rounded-md text-sm font-medium transition-colors",
                location.pathname === item.path && item.path !== '#'
                  ? "bg-primary/10 text-primary"
                  : "text-muted-foreground hover:text-foreground hover:bg-muted/50"
              )}
            >
              <item.icon className="w-4 h-4" />
              {item.name}
            </Link>
          ))}
        </nav>
        <div className="p-4 border-t border-border/40 flex items-center justify-between">
          <div className="flex items-center gap-3 px-2 py-1 min-w-0">
            <div className="w-8 h-8 rounded-full bg-muted flex items-center justify-center text-sm font-bold shrink-0">
              {user.username.charAt(0).toUpperCase()}
            </div>
            <div className="flex flex-col min-w-0">
              <span className="text-sm font-medium truncate">{user.username}</span>
              <span className="text-xs text-muted-foreground truncate">{user.email}</span>
            </div>
          </div>
          <button
            onClick={handleLogout}
            title="Sign out"
            className="p-2 text-muted-foreground hover:text-foreground transition-colors"
          >
            <LogOut className="w-4 h-4" />
          </button>
        </div>
      </aside>

      <main className="flex-1 flex flex-col min-h-screen">
        <header className="h-16 flex items-center justify-between px-8 border-b border-border/40 md:hidden bg-card sticky top-0 z-10">
          <Link to="/" className="flex items-center gap-2 font-bold text-xl tracking-tight">
            OPRYN
          </Link>
          <button onClick={handleLogout} className="text-xs text-muted-foreground hover:text-foreground">
            Sign out
          </button>
        </header>
        <div className="flex-1 p-8">
          {children}
        </div>
      </main>
    </div>
  );
}
