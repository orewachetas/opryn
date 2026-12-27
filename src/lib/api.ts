export type ProjectStatus =
  | 'QUEUED'
  | 'ANALYZING'
  | 'BUILDING'
  | 'REPAIRING'
  | 'VERIFYING'
  | 'DEPLOYING'
  | 'LIVE'
  | 'STOPPED'
  | 'SUSPENDED'
  | 'AWAITING_APPROVAL'
  | 'FAILED'
  | 'CANCELLED';

export type User = {
  id: string;
  email: string;
  username: string;
  avatar_url?: string | null;
  created_at: string;
};

export type Project = {
  id: string;
  name: string;
  slug: string;
  source_type: 'github' | 'zip';
  runtime: string;
  framework: string;
  package_manager?: string | null;
  build_command?: string | null;
  start_command?: string | null;
  port: number;
  status: ProjectStatus;
  url?: string | null;
  last_deployment?: string | null;
  created_at: string;
};

export type AnalysisResult = {
  runtime: string;
  framework: string;
  package_manager?: string | null;
  build_command?: string | null;
  start_command?: string | null;
  port: number;
  detected_env_keys: string[];
  has_dockerfile: boolean;
  warnings: string[];
};

export type DomainCheck = {
  subdomain: string;
  hostname: string;
  available: boolean;
  reason?: string | null;
};

export type EnvVar = {
  id: string;
  key: string;
  masked_value: string;
  scope: 'runtime' | 'build';
  updated_at: string;
};

export type DeploymentLog = {
  id: string;
  stream: 'build' | 'runtime' | 'repair' | 'verify';
  level: string;
  message: string;
  created_at: string;
};

export type Patch = {
  id: string;
  file_path: string;
  diff: string;
  explanation: string;
  approved: boolean;
  applied: boolean;
};

export type RepairAttempt = {
  id: string;
  attempt_number: number;
  error_description: string;
  root_cause: string;
  classification: string;
  status: string;
  verification_result?: string | null;
  confidence: number;
  patches: Patch[];
};

export type Deployment = {
  id: string;
  project_id: string;
  version: number;
  status: ProjectStatus;
  commit_sha?: string | null;
  image_digest?: string | null;
  verification_stage: string;
  error_summary?: string | null;
  started_at?: string | null;
  finished_at?: string | null;
  created_at: string;
};

export type DeploymentDetail = Deployment & {
  logs: DeploymentLog[];
  repair_attempts: RepairAttempt[];
};

const API_BASE = import.meta.env.VITE_API_URL ?? '';

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (!(init.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  const controller = new AbortController();
  const timeoutId = window.setTimeout(() => controller.abort(), 5000);
  try {
    const resp = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers,
      credentials: 'include',
      signal: init.signal ?? controller.signal,
    });
    if (!resp.ok) {
      const body = await resp.json().catch(() => ({ detail: resp.statusText }));
      throw new Error(body.detail || `Request failed (${resp.status})`);
    }
    if (resp.status === 204) {
      return undefined as T;
    }
    return resp.json() as Promise<T>;
  } finally {
    window.clearTimeout(timeoutId);
  }
}

export type GitHubRepo = {
  id: number;
  name: string;
  full_name: string;
  private: boolean;
  default_branch: string;
  language?: string | null;
  updated_at?: string | null;
  html_url: string;
};

export async function listGithubRepos(): Promise<GitHubRepo[]> {
  return request<GitHubRepo[]>('/api/github/repos');
}

export async function getAuthProviders(): Promise<{ github_configured: boolean; dev_login_enabled: boolean }> {
  try {
    return await request<{ github_configured: boolean; dev_login_enabled: boolean }>('/api/auth/providers');
  } catch {
    return { github_configured: false, dev_login_enabled: true };
  }
}

export async function getMe(): Promise<User | null> {
  try {
    return await request<User>('/api/auth/me');
  } catch {
    return null;
  }
}

export async function devLogin(email: string, username: string): Promise<User> {
  return request<User>('/api/auth/dev-login', {
    method: 'POST',
    body: JSON.stringify({ email, username }),
  });
}

export async function logout(): Promise<void> {
  await request<void>('/api/auth/logout', { method: 'POST' });
}

export async function getProjects(): Promise<Project[]> {
  return request<Project[]>('/api/projects');
}

export async function getProject(id: string): Promise<Project> {
  return request<Project>(`/api/projects/${id}`);
}

export async function createProject(data: {
  name: string;
  subdomain?: string;
  source_type?: 'github' | 'zip';
  runtime?: string;
  framework?: string;
  package_manager?: string | null;
  build_command?: string | null;
  start_command?: string | null;
  port?: number;
  repo_full_name?: string;
  branch?: string;
}): Promise<Project> {
  return request<Project>('/api/projects', {
    method: 'POST',
    body: JSON.stringify(data),
  });
}

export async function analyzeZip(file: File): Promise<AnalysisResult> {
  const form = new FormData();
  form.append('file', file);
  return request<AnalysisResult>('/api/projects/analyze-zip', {
    method: 'POST',
    body: form,
  });
}

export async function uploadProjectZip(projectId: string, file: File): Promise<Project> {
  const form = new FormData();
  form.append('file', file);
  return request<Project>(`/api/projects/${projectId}/upload-zip`, {
    method: 'POST',
    body: form,
  });
}

export async function stopProject(projectId: string): Promise<{ status: string; stopped_instances: number }> {
  return request<{ status: string; stopped_instances: number }>(`/api/projects/${projectId}/stop`, {
    method: 'POST',
  });
}

export async function startProject(projectId: string): Promise<{ status: string; port: number }> {
  return request<{ status: string; port: number }>(`/api/projects/${projectId}/start`, {
    method: 'POST',
  });
}

export async function approveRepair(deploymentId: string, repairId: string): Promise<Deployment> {
  return request<Deployment>(`/api/deployments/${deploymentId}/repairs/${repairId}/approve`, {
    method: 'POST',
  });
}

export async function checkDomain(subdomain: string): Promise<DomainCheck> {
  return request<DomainCheck>(`/api/domains/check?subdomain=${encodeURIComponent(subdomain)}`);
}

export async function listEnvVars(projectId: string): Promise<EnvVar[]> {
  return request<EnvVar[]>(`/api/projects/${projectId}/env`);
}

export async function upsertEnvVar(
  projectId: string,
  key: string,
  value: string,
  scope: 'runtime' | 'build' = 'runtime',
): Promise<EnvVar> {
  return request<EnvVar>(`/api/projects/${projectId}/env`, {
    method: 'PUT',
    body: JSON.stringify({ key, value, scope }),
  });
}

export async function deleteEnvVar(projectId: string, key: string): Promise<void> {
  return request<void>(`/api/projects/${projectId}/env/${encodeURIComponent(key)}`, {
    method: 'DELETE',
  });
}

export async function listDeployments(projectId: string): Promise<Deployment[]> {
  return request<Deployment[]>(`/api/projects/${projectId}/deployments`);
}

export async function triggerDeployment(projectId: string): Promise<Deployment> {
  return request<Deployment>(`/api/projects/${projectId}/deployments`, {
    method: 'POST',
  });
}

export async function getDeploymentDetail(deploymentId: string): Promise<DeploymentDetail> {
  return request<DeploymentDetail>(`/api/deployments/${deploymentId}`);
}

export async function cancelDeployment(deploymentId: string): Promise<Deployment> {
  return request<Deployment>(`/api/deployments/${deploymentId}/cancel`, {
    method: 'POST',
  });
}

export async function rollbackDeployment(deploymentId: string): Promise<Deployment> {
  return request<Deployment>(`/api/deployments/${deploymentId}/rollback`, {
    method: 'POST',
  });
}
