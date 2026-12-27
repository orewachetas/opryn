import DashboardLayout from '../layouts/DashboardLayout';
import { useState, useRef, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { GitBranch, Upload, CheckCircle, Loader2, AlertCircle, Lock, Globe, Search } from 'lucide-react';
import {
  analyzeZip,
  checkDomain,
  createProject,
  listGithubRepos,
  triggerDeployment,
  uploadProjectZip,
  upsertEnvVar,
  type DomainCheck,
  type GitHubRepo,
} from '../lib/api';
import { cn } from '../lib/utils';

export default function NewProjectPage() {
  const navigate = useNavigate();
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const [step, setStep] = useState<1 | 2 | 3 | 4>(1);
  const [sourceType, setSourceType] = useState<'github' | 'zip'>('zip');
  const [selectedZip, setSelectedZip] = useState<File | null>(null);
  const [repoFullName, setRepoFullName] = useState('');
  const [branch, setBranch] = useState('main');
  const [showGithubForm, setShowGithubForm] = useState(false);
  const [repos, setRepos] = useState<GitHubRepo[]>([]);
  const [reposLoading, setReposLoading] = useState(true);
  const [reposError, setReposError] = useState<string | null>(null);
  const [repoSearch, setRepoSearch] = useState('');

  useEffect(() => {
    let active = true;
    listGithubRepos()
      .then((list) => {
        if (active) setRepos(list);
      })
      .catch((err) => {
        if (active) setReposError(err instanceof Error ? err.message : null);
      })
      .finally(() => {
        if (active) setReposLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const [name, setName] = useState('');
  const [subdomain, setSubdomain] = useState('');
  const [domainCheck, setDomainCheck] = useState<DomainCheck | null>(null);
  const [runtime, setRuntime] = useState('Python 3.12');
  const [framework, setFramework] = useState('FastAPI');
  const [packageManager, setPackageManager] = useState<string | null>(null);
  const [buildCommand, setBuildCommand] = useState('');
  const [startCommand, setStartCommand] = useState('');
  const [port, setPort] = useState('8000');
  const [detectedEnvKeys, setDetectedEnvKeys] = useState<string[]>([]);
  const [envValues, setEnvValues] = useState<Record<string, string>>({});
  const [warnings, setWarnings] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);

  const handleZipSelected = async (file: File) => {
    setError(null);
    setSourceType('zip');
    setSelectedZip(file);
    const baseName = file.name.replace(/\.zip$/i, '');
    setName(baseName);
    setStep(2);
    try {
      const analysis = await analyzeZip(file);
      setRuntime(analysis.runtime);
      setFramework(analysis.framework);
      setPackageManager(analysis.package_manager ?? null);
      setBuildCommand(analysis.build_command ?? '');
      setStartCommand(analysis.start_command ?? '');
      setPort(String(analysis.port || 8000));
      setDetectedEnvKeys(analysis.detected_env_keys);
      setWarnings(analysis.warnings);

      const check = await checkDomain(baseName);
      setSubdomain(check.subdomain);
      setDomainCheck(check);
      setStep(3);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'ZIP analysis failed');
      setStep(1);
    }
  };

  const handleSelectGithubRepo = async (repo: GitHubRepo) => {
    setError(null);
    setSourceType('github');
    setRepoFullName(repo.full_name);
    setBranch(repo.default_branch || 'main');
    setName(repo.name);
    setRuntime('unknown');
    setFramework('unknown');
    setBuildCommand('');
    setStartCommand('');
    const check = await checkDomain(repo.name);
    setSubdomain(check.subdomain);
    setDomainCheck(check);
    setStep(3);
  };

  const handleGithubImport = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSourceType('github');
    const repoName = repoFullName.split('/').pop() || 'my-app';
    setName(repoName);
    setRuntime('unknown');
    setFramework('unknown');
    setBuildCommand('');
    setStartCommand('');
    const check = await checkDomain(repoName);
    setSubdomain(check.subdomain);
    setDomainCheck(check);
    setStep(3);
  };

  const handleSubdomainBlur = async () => {
    if (!subdomain.trim()) return;
    try {
      const res = await checkDomain(subdomain);
      setSubdomain(res.subdomain);
      setDomainCheck(res);
    } catch {
      // ignore transient check errors
    }
  };

  const handleDeploy = async () => {
    setError(null);
    setStep(4);
    try {
      const project = await createProject({
        name: name.trim() || 'Untitled Project',
        subdomain: subdomain.trim() || undefined,
        source_type: sourceType,
        runtime,
        framework,
        package_manager: packageManager,
        build_command: buildCommand || null,
        start_command: startCommand || null,
        port: Number(port) || 8000,
        repo_full_name: sourceType === 'github' ? repoFullName : undefined,
        branch,
      });

      for (const [k, v] of Object.entries(envValues)) {
        if (v.trim()) {
          await upsertEnvVar(project.id, k, v.trim(), 'runtime');
        }
      }

      if (sourceType === 'zip' && selectedZip) {
        await uploadProjectZip(project.id, selectedZip);
      }

      await triggerDeployment(project.id);
      navigate(`/project/${project.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to create project');
      setStep(3);
    }
  };

  const steps = [
    { num: 1, title: 'Import' },
    { num: 2, title: 'Analyze' },
    { num: 3, title: 'Configure' },
    { num: 4, title: 'Deploy' },
  ];

  return (
    <DashboardLayout>
      <div className="max-w-4xl mx-auto">
        <div className="mb-10">
          <h1 className="text-3xl font-bold tracking-tight mb-2">Deploy new project</h1>
          <p className="text-muted-foreground">Import a GitHub repository or upload a ZIP archive for autonomous analysis.</p>
        </div>

        <div className="flex items-center mb-12">
          {steps.map((s, i) => (
            <div key={s.num} className="flex items-center">
              <div
                className={cn(
                  'w-8 h-8 rounded-full flex items-center justify-center text-sm font-bold border transition-colors',
                  step === s.num
                    ? 'bg-primary text-primary-foreground border-primary'
                    : step > s.num
                      ? 'bg-primary/20 text-primary border-primary'
                      : 'bg-card border-border text-muted-foreground',
                )}
              >
                {step > s.num ? <CheckCircle className="w-5 h-5" /> : s.num}
              </div>
              <span className={cn('ml-3 text-sm font-medium', step >= s.num ? 'text-foreground' : 'text-muted-foreground')}>
                {s.title}
              </span>
              {i < steps.length - 1 && <div className="w-12 sm:w-24 h-px bg-border mx-4" />}
            </div>
          ))}
        </div>

        {error && (
          <div className="mb-6 border border-red-500/30 bg-red-500/10 text-red-400 rounded-lg p-4 text-sm flex items-center gap-2">
            <AlertCircle className="w-4 h-4 shrink-0" />
            {error}
          </div>
        )}

        <div className="bg-card border border-border/50 rounded-xl p-8 min-h-[400px]">
          {step === 1 && (
            <div className="space-y-6">
              <h2 className="text-xl font-semibold mb-6">Import project</h2>
              <input
                ref={fileInputRef}
                type="file"
                accept=".zip"
                className="hidden"
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) handleZipSelected(f);
                }}
              />
              <div className="grid md:grid-cols-2 gap-4">
                <button
                  onClick={() => setShowGithubForm((prev) => !prev)}
                  className="flex flex-col items-center justify-center gap-3 p-6 border border-border rounded-lg hover:border-primary/50 hover:bg-muted/30 transition-all"
                >
                  <GitBranch className="w-7 h-7" />
                  <span className="font-medium">Import from GitHub</span>
                  <span className="text-xs text-muted-foreground text-center">Select any repository from your GitHub account</span>
                </button>
                <button
                  onClick={() => fileInputRef.current?.click()}
                  className="flex flex-col items-center justify-center gap-3 p-6 border border-border rounded-lg hover:border-primary/50 hover:bg-muted/30 transition-all"
                >
                  <Upload className="w-7 h-7" />
                  <span className="font-medium">Upload ZIP</span>
                  <span className="text-xs text-muted-foreground text-center">Upload local source code for real stack analysis</span>
                </button>
              </div>

              {reposLoading ? (
                <div className="flex items-center gap-2 text-xs text-muted-foreground py-4">
                  <Loader2 className="w-4 h-4 animate-spin" /> Loading your GitHub repositories...
                </div>
              ) : repos.length > 0 ? (
                <div className="border border-border/60 rounded-lg p-4 space-y-3 bg-background/40">
                  <div className="flex items-center justify-between gap-3">
                    <h3 className="text-sm font-medium">Your GitHub Repositories</h3>
                    <div className="relative w-64">
                      <Search className="w-3.5 h-3.5 text-muted-foreground absolute left-3 top-1/2 -translate-y-1/2" />
                      <input
                        type="text"
                        placeholder="Search repositories..."
                        value={repoSearch}
                        onChange={(e) => setRepoSearch(e.target.value)}
                        className="w-full bg-background border border-border rounded-md pl-8 pr-3 py-1.5 text-xs"
                      />
                    </div>
                  </div>
                  <div className="divide-y divide-border/50 max-h-72 overflow-y-auto">
                    {repos
                      .filter((r) => r.full_name.toLowerCase().includes(repoSearch.toLowerCase()))
                      .map((repo) => (
                        <div key={repo.id} className="py-2.5 flex items-center justify-between gap-4">
                          <div className="min-w-0">
                            <div className="flex items-center gap-2">
                              {repo.private ? (
                                <Lock className="w-3.5 h-3.5 text-muted-foreground shrink-0" />
                              ) : (
                                <Globe className="w-3.5 h-3.5 text-muted-foreground shrink-0" />
                              )}
                              <span className="text-sm font-medium truncate">{repo.full_name}</span>
                              {repo.language && (
                                <span className="text-[10px] px-2 py-0.5 rounded-full bg-muted text-muted-foreground">
                                  {repo.language}
                                </span>
                              )}
                            </div>
                            <div className="text-xs text-muted-foreground ml-5">
                              Branch: <span className="font-mono">{repo.default_branch}</span>
                            </div>
                          </div>
                          <button
                            onClick={() => handleSelectGithubRepo(repo)}
                            className="bg-primary text-primary-foreground px-3 py-1.5 rounded-md text-xs font-medium hover:bg-primary/90 shrink-0"
                          >
                            Import
                          </button>
                        </div>
                      ))}
                  </div>
                </div>
              ) : (
                reposError && showGithubForm && (
                  <p className="text-xs text-muted-foreground">{reposError}</p>
                )
              )}

              {showGithubForm && (
                <form onSubmit={handleGithubImport} className="mt-6 border border-border/60 rounded-lg p-6 space-y-4 bg-background/50">
                  <div className="grid md:grid-cols-3 gap-4">
                    <div className="md:col-span-2">
                      <label className="block text-sm font-medium mb-1">Repository (owner/repo)</label>
                      <input
                        type="text"
                        required
                        placeholder="acme/backend-api"
                        value={repoFullName}
                        onChange={(e) => setRepoFullName(e.target.value)}
                        className="w-full bg-background border border-border rounded-md px-3 py-2 text-sm"
                      />
                    </div>
                    <div>
                      <label className="block text-sm font-medium mb-1">Branch</label>
                      <input
                        type="text"
                        required
                        value={branch}
                        onChange={(e) => setBranch(e.target.value)}
                        className="w-full bg-background border border-border rounded-md px-3 py-2 text-sm"
                      />
                    </div>
                  </div>
                  <div className="flex justify-end">
                    <button type="submit" className="bg-primary text-primary-foreground px-4 py-2 rounded-md text-sm font-medium">
                      Continue
                    </button>
                  </div>
                </form>
              )}
            </div>
          )}

          {step === 2 && (
            <div className="flex flex-col items-center justify-center py-16">
              <Loader2 className="w-12 h-12 text-primary animate-spin mb-4" />
              <p className="text-sm text-muted-foreground">Extracting archive safely & analyzing runtime, frameworks, and env keys...</p>
            </div>
          )}

          {step === 3 && (
            <div>
              <h2 className="text-xl font-semibold mb-6">Deployment configuration</h2>

              {warnings.length > 0 && (
                <div className="bg-yellow-500/10 border border-yellow-500/30 rounded-lg p-4 mb-6 text-sm text-yellow-300">
                  {warnings.map((w, idx) => (
                    <div key={idx}>{w}</div>
                  ))}
                </div>
              )}

              <div className="space-y-6 max-w-2xl">
                <div className="grid md:grid-cols-2 gap-4">
                  <div>
                    <label className="block text-sm font-medium mb-2">Project Name</label>
                    <input
                      type="text"
                      value={name}
                      onChange={(e) => setName(e.target.value)}
                      className="w-full bg-background border border-border rounded-md px-3 py-2 text-sm"
                    />
                  </div>
                  <div>
                    <label className="block text-sm font-medium mb-2">OPRYN Subdomain</label>
                    <div className="flex items-center">
                      <input
                        type="text"
                        value={subdomain}
                        onChange={(e) => setSubdomain(e.target.value)}
                        onBlur={handleSubdomainBlur}
                        className="w-full bg-background border border-border rounded-l-md px-3 py-2 text-sm font-mono"
                      />
                      <span className="bg-muted border border-l-0 border-border rounded-r-md px-3 py-2 text-sm text-muted-foreground font-mono">
                        .opryn.dev
                      </span>
                    </div>
                    {domainCheck && (
                      <p className={`text-xs mt-1 ${domainCheck.available ? 'text-green-400' : 'text-red-400'}`}>
                        {domainCheck.available ? `${domainCheck.hostname} is available` : domainCheck.reason}
                      </p>
                    )}
                  </div>
                </div>

                <div className="grid md:grid-cols-2 gap-4">
                  <div>
                    <label className="block text-sm font-medium mb-2">Runtime</label>
                    <input
                      type="text"
                      value={runtime}
                      onChange={(e) => setRuntime(e.target.value)}
                      className="w-full bg-background border border-border rounded-md px-3 py-2 text-sm"
                    />
                  </div>
                  <div>
                    <label className="block text-sm font-medium mb-2">Framework</label>
                    <input
                      type="text"
                      value={framework}
                      onChange={(e) => setFramework(e.target.value)}
                      className="w-full bg-background border border-border rounded-md px-3 py-2 text-sm"
                    />
                  </div>
                </div>

                <div>
                  <label className="block text-sm font-medium mb-2">Build Command</label>
                  <input
                    type="text"
                    value={buildCommand}
                    onChange={(e) => setBuildCommand(e.target.value)}
                    className="w-full bg-background border border-border rounded-md px-3 py-2 text-sm font-mono"
                  />
                </div>

                <div className="grid grid-cols-3 gap-4">
                  <div className="col-span-2">
                    <label className="block text-sm font-medium mb-2">Start Command</label>
                    <input
                      type="text"
                      value={startCommand}
                      onChange={(e) => setStartCommand(e.target.value)}
                      className="w-full bg-background border border-border rounded-md px-3 py-2 text-sm font-mono"
                    />
                  </div>
                  <div>
                    <label className="block text-sm font-medium mb-2">Port</label>
                    <input
                      type="number"
                      value={port}
                      onChange={(e) => setPort(e.target.value)}
                      className="w-full bg-background border border-border rounded-md px-3 py-2 text-sm"
                    />
                  </div>
                </div>

                {detectedEnvKeys.length > 0 && (
                  <div className="border-t border-border/50 pt-4 space-y-3">
                    <h3 className="text-sm font-medium">Detected Environment Variables (encrypted at rest)</h3>
                    {detectedEnvKeys.map((k) => (
                      <div key={k} className="grid grid-cols-3 gap-3 items-center">
                        <span className="font-mono text-xs text-muted-foreground truncate">{k}</span>
                        <input
                          type="password"
                          placeholder="Enter secret value (optional)"
                          value={envValues[k] ?? ''}
                          onChange={(e) => setEnvValues((prev) => ({ ...prev, [k]: e.target.value }))}
                          className="col-span-2 bg-background border border-border rounded-md px-3 py-1.5 text-sm font-mono"
                        />
                      </div>
                    ))}
                  </div>
                )}

                <div className="pt-4 flex justify-end">
                  <button
                    onClick={handleDeploy}
                    className="bg-primary text-primary-foreground px-6 py-2 rounded-md font-medium hover:bg-primary/90 transition-colors"
                  >
                    Create & Queue Deployment
                  </button>
                </div>
              </div>
            </div>
          )}

          {step === 4 && (
            <div className="flex flex-col items-center justify-center py-20">
              <Loader2 className="w-12 h-12 text-primary animate-spin mb-4" />
              <h2 className="text-xl font-semibold">Creating project & queuing deployment...</h2>
            </div>
          )}
        </div>
      </div>
    </DashboardLayout>
  );
}
