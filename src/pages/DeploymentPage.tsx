import DashboardLayout from '../layouts/DashboardLayout';
import { useState, useEffect, useCallback } from 'react';
import { useParams, Link } from 'react-router-dom';
import {
  approveRepair,
  cancelDeployment,
  deleteEnvVar,
  getDeploymentDetail,
  getProject,
  listDeployments,
  listEnvVars,
  startProject,
  stopProject,
  triggerDeployment,
  upsertEnvVar,
  type Deployment,
  type DeploymentDetail,
  type EnvVar,
  type Project,
} from '../lib/api';
import { CheckCircle, ExternalLink, Terminal, ArrowLeft, RotateCcw, XCircle, Square, Play, Trash2 } from 'lucide-react';

const ACTIVE_STATUSES = new Set(['QUEUED', 'ANALYZING', 'BUILDING', 'REPAIRING', 'VERIFYING', 'DEPLOYING']);

export default function DeploymentPage() {
  const { id } = useParams<{ id: string }>();
  const [project, setProject] = useState<Project | null>(null);
  const [deployments, setDeployments] = useState<Deployment[]>([]);
  const [detail, setDetail] = useState<DeploymentDetail | null>(null);
  const [envVars, setEnvVars] = useState<EnvVar[]>([]);
  const [newEnvKey, setNewEnvKey] = useState('');
  const [newEnvVal, setNewEnvVal] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    if (!id) return;
    try {
      const [proj, deps, envs] = await Promise.all([getProject(id), listDeployments(id), listEnvVars(id)]);
      setProject(proj);
      setDeployments(deps);
      setEnvVars(envs);
      if (deps.length > 0) {
        const d = await getDeploymentDetail(deps[0].id);
        setDetail(d);
      } else {
        setDetail(null);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load deployment');
    } finally {
      setLoading(false);
    }
  }, [id]);

  useEffect(() => {
    let active = true;
    const run = async () => {
      if (!active) return;
      await refresh();
    };
    void run();
    return () => {
      active = false;
    };
  }, [refresh]);

  useEffect(() => {
    if (!detail || !ACTIVE_STATUSES.has(detail.status)) return;
    const timer = window.setInterval(() => {
      void refresh();
    }, 1500);
    return () => window.clearInterval(timer);
  }, [detail, refresh]);

  const handleRedeploy = async () => {
    if (!id) return;
    await triggerDeployment(id);
    await refresh();
  };

  const handleCancel = async () => {
    if (!detail) return;
    await cancelDeployment(detail.id);
    await refresh();
  };

  const handleStop = async () => {
    if (!id) return;
    await stopProject(id);
    await refresh();
  };

  const handleStart = async () => {
    if (!id) return;
    await startProject(id);
    await refresh();
  };

  if (loading) {
    return (
      <DashboardLayout>
        <div className="animate-pulse space-y-8 max-w-5xl mx-auto">
          <div className="h-20 bg-muted/50 rounded-lg" />
          <div className="grid md:grid-cols-3 gap-6">
            <div className="h-96 bg-muted/50 rounded-lg" />
            <div className="md:col-span-2 h-96 bg-muted/50 rounded-lg" />
          </div>
        </div>
      </DashboardLayout>
    );
  }

  if (error || !project) {
    return (
      <DashboardLayout>
        <div className="max-w-5xl mx-auto text-sm text-red-400">{error || 'Project not found'}</div>
      </DashboardLayout>
    );
  }

  return (
    <DashboardLayout>
      <div className="max-w-5xl mx-auto">
        <Link to="/dashboard" className="flex items-center gap-2 text-sm text-muted-foreground hover:text-foreground mb-6 transition-colors">
          <ArrowLeft className="w-4 h-4" /> Back to Dashboard
        </Link>

        <div className="bg-card border border-border/50 rounded-xl p-6 mb-8 flex flex-col md:flex-row md:items-center justify-between gap-4 shadow-sm">
          <div>
            <div className="flex items-center gap-3 mb-1">
              <h1 className="text-2xl font-bold">{project.name}</h1>
              <span
                className={`text-[10px] px-2 py-1 rounded-full font-bold tracking-wider ${
                  project.status === 'LIVE'
                    ? 'bg-green-500/10 text-green-500'
                    : project.status === 'FAILED'
                      ? 'bg-red-500/10 text-red-400'
                      : 'bg-yellow-500/10 text-yellow-500'
                }`}
              >
                ● {project.status}
              </span>
            </div>
            <div className="text-sm text-muted-foreground flex items-center gap-2">
              <Terminal className="w-4 h-4" /> {project.runtime} {project.framework !== 'unknown' ? `· ${project.framework}` : ''}
            </div>
          </div>
          <div className="flex items-center gap-3 flex-wrap">
            {project.status === 'STOPPED' && (
              <button
                onClick={handleStart}
                className="flex items-center gap-1 bg-green-500/15 text-green-400 border border-green-500/30 px-3 py-2 rounded-md text-sm font-medium hover:bg-green-500/25 transition-colors"
              >
                <Play className="w-3.5 h-3.5" /> Start
              </button>
            )}
            {project.status === 'LIVE' && (
              <a
                href={`http://${project.slug}.localhost:8000/`}
                target="_blank"
                rel="noreferrer"
                className="text-primary hover:underline flex items-center gap-1 font-medium text-sm"
              >
                {project.url?.replace('https://', '') || `${project.slug}.opryn.dev`} <ExternalLink className="w-4 h-4" />
              </a>
            )}
            {detail && ACTIVE_STATUSES.has(detail.status) && (
              <button
                onClick={handleCancel}
                className="flex items-center gap-1 bg-red-500/10 text-red-400 border border-red-500/30 px-3 py-2 rounded-md text-sm font-medium hover:bg-red-500/20"
              >
                <XCircle className="w-4 h-4" /> Cancel
              </button>
            )}
            {project.status === 'STOPPED' && (
              <button
                onClick={handleStart}
                className="flex items-center gap-1 bg-green-500/15 text-green-400 border border-green-500/30 px-3 py-2 rounded-md text-sm font-medium hover:bg-green-500/25 transition-colors"
              >
                <Play className="w-3.5 h-3.5" /> Start
              </button>
            )}
            {project.status === 'LIVE' && (
              <button
                onClick={handleStop}
                className="flex items-center gap-1 bg-secondary text-secondary-foreground border border-border px-3 py-2 rounded-md text-sm font-medium hover:bg-muted transition-colors"
              >
                <Square className="w-3.5 h-3.5" /> Stop
              </button>
            )}
            <button
              onClick={handleRedeploy}
              className="flex items-center gap-1 bg-secondary text-secondary-foreground border border-border px-4 py-2 rounded-md text-sm font-medium hover:bg-muted transition-colors"
            >
              <RotateCcw className="w-4 h-4" /> Redeploy
            </button>
          </div>
        </div>

        {detail?.error_summary && (
          <div className="mb-6 border border-red-500/30 bg-red-500/10 text-red-400 rounded-lg p-4 text-sm break-words overflow-hidden">
            {detail.error_summary}
          </div>
        )}

        <div className="grid md:grid-cols-3 gap-6">
          <div className="bg-card border border-border/50 rounded-xl p-6 shadow-sm">
            <h2 className="text-sm font-bold text-muted-foreground uppercase tracking-wider mb-6">Deployments</h2>
            {deployments.length === 0 ? (
              <p className="text-sm text-muted-foreground">No deployments yet. Click Redeploy to queue one.</p>
            ) : (
              <div className="space-y-3">
                {deployments.map((d) => (
                  <button
                    key={d.id}
                    onClick={() => getDeploymentDetail(d.id).then(setDetail)}
                    className={`w-full text-left p-3 rounded-lg border transition-colors ${
                      detail?.id === d.id ? 'border-primary bg-primary/5' : 'border-border/50 bg-background hover:border-border'
                    }`}
                  >
                    <div className="flex items-center justify-between text-sm font-medium">
                      <span>v{d.version}</span>
                      <span className="text-xs text-muted-foreground">{d.status}</span>
                    </div>
                    <div className="text-xs text-muted-foreground mt-1 flex items-center gap-1">
                      <CheckCircle className="w-3 h-3" /> Verification: {d.verification_stage}
                    </div>
                    {d.image_digest && (
                      <div className="text-[11px] font-mono text-muted-foreground mt-1 truncate">
                        {d.image_digest}
                      </div>
                    )}
                  </button>
                ))}
              </div>
            )}
          </div>

          <div className="md:col-span-2 min-w-0 space-y-6">
            <div className="bg-card border border-border/50 rounded-xl overflow-hidden shadow-sm flex flex-col h-[380px]">
              <div className="border-b border-border/50 px-4 py-3 flex justify-between items-center bg-muted/20">
                <span className="text-sm font-medium text-foreground">
                  {detail ? `Deployment v${detail.version} Logs` : 'Deployment Logs'}
                </span>
                {detail && <span className="text-xs font-mono text-muted-foreground">{detail.status}</span>}
              </div>
              <div className="flex-1 p-4 bg-[#0d1117] font-mono text-xs overflow-auto text-muted-foreground space-y-1">
                {!detail || detail.logs.length === 0 ? (
                  <div>No log entries recorded yet.</div>
                ) : (
                  detail.logs.map((log) => (
                    <div
                      key={log.id}
                      className={log.level === 'error' ? 'text-red-400' : log.level === 'warn' ? 'text-yellow-400' : 'text-slate-300'}
                    >
                      [{log.stream}] {log.message}
                    </div>
                  ))
                )}
              </div>
            </div>

            {detail && detail.repair_attempts.length > 0 && (
              <div className="bg-card border border-border/50 rounded-xl p-6 shadow-sm space-y-4">
                <h2 className="text-sm font-bold text-muted-foreground uppercase tracking-wider">Autonomous AI Repairs</h2>
                {detail.repair_attempts.map((ra) => (
                  <div key={ra.id} className="border border-border/50 rounded-lg p-4 bg-background space-y-2">
                    <div className="flex justify-between items-center text-sm font-medium">
                      <span>
                        Attempt #{ra.attempt_number} · Class {ra.classification} · {Math.round(ra.confidence * 100)}% confidence
                      </span>
                      <span className="text-xs text-muted-foreground">
                        {ra.status} {ra.verification_result ? `(${ra.verification_result})` : ''}
                      </span>
                    </div>
                    <p className="text-xs text-red-400 break-words">{ra.error_description}</p>
                    <p className="text-xs text-muted-foreground break-words">{ra.root_cause}</p>
                    {ra.patches.map((p) => (
                      <div key={p.id} className="space-y-1">
                        <p className="text-xs text-foreground">{p.explanation}</p>
                        <pre className="bg-[#0d1117] p-3 rounded text-xs font-mono overflow-x-auto text-green-300">
                          {p.file_path}
                          {'\n'}
                          {p.diff}
                        </pre>
                      </div>
                    ))}
                    {ra.status === 'AWAITING_APPROVAL' && (
                      <button
                        onClick={async () => {
                          await approveRepair(detail.id, ra.id);
                          await refresh();
                        }}
                        className="mt-2 bg-primary text-primary-foreground px-3 py-1.5 rounded text-xs font-medium"
                      >
                        Approve Patch
                      </button>
                    )}
                  </div>
                ))}
              </div>
            )}

            <div className="bg-card border border-border/50 rounded-xl p-6 shadow-sm space-y-4">
              <h2 className="text-sm font-bold text-muted-foreground uppercase tracking-wider">
                Environment Variables (Encrypted)
              </h2>
              <form
                onSubmit={async (e) => {
                  e.preventDefault();
                  if (!id || !newEnvKey.trim()) return;
                  await upsertEnvVar(id, newEnvKey.trim(), newEnvVal, 'runtime');
                  setNewEnvKey('');
                  setNewEnvVal('');
                  await refresh();
                }}
                className="grid sm:grid-cols-5 gap-2"
              >
                <input
                  type="text"
                  placeholder="KEY_NAME"
                  value={newEnvKey}
                  onChange={(e) => setNewEnvKey(e.target.value)}
                  className="sm:col-span-2 bg-background border border-border rounded-md px-3 py-1.5 text-xs font-mono"
                />
                <input
                  type="password"
                  placeholder="Secret value"
                  value={newEnvVal}
                  onChange={(e) => setNewEnvVal(e.target.value)}
                  className="sm:col-span-2 bg-background border border-border rounded-md px-3 py-1.5 text-xs font-mono"
                />
                <button
                  type="submit"
                  className="bg-primary text-primary-foreground px-3 py-1.5 rounded-md text-xs font-medium hover:bg-primary/90"
                >
                  Save
                </button>
              </form>
              {envVars.length === 0 ? (
                <p className="text-xs text-muted-foreground">No environment variables configured.</p>
              ) : (
                <div className="divide-y divide-border/50">
                  {envVars.map((ev) => (
                    <div key={ev.id} className="py-2 flex items-center justify-between text-xs font-mono">
                      <span className="text-foreground">{ev.key}</span>
                      <div className="flex items-center gap-3">
                        <span className="text-muted-foreground">{ev.masked_value}</span>
                        <button
                          onClick={async () => {
                            if (!id) return;
                            await deleteEnvVar(id, ev.key);
                            await refresh();
                          }}
                          className="text-muted-foreground hover:text-red-400"
                          title="Delete"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>
      </div>
    </DashboardLayout>
  );
}
