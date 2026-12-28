import {
  CompareResponse,
  EvaluationRun,
  Project,
  PromptFileMeta,
  PromptVersion,
  TestCaseItem,
} from "../types";

const BASE = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000/api/v1";

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
    ...init,
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(`HTTP ${res.status}: ${text}`);
  }
  return res.json();
}

export const api = {
  health: () =>
    req<{ status: string; provider: string; model: string; default_threshold: number }>("/health"),
  listPromptFiles: () => req<PromptFileMeta[]>("/prompt-files"),
  listProjects: () => req<Project[]>("/projects"),
  createProject: (name: string) =>
    req<Project>("/projects", { method: "POST", body: JSON.stringify({ name }) }),
  listVersions: (projectId: string) =>
    req<PromptVersion[]>(`/projects/${projectId}/prompt-versions`),
  createVersion: (
    projectId: string,
    body: { version_label: string; prompt_text: string; change_note?: string },
  ) =>
    req<PromptVersion>(`/projects/${projectId}/prompt-versions`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  importMarkdown: async (projectId: string, versionLabel: string, file: File): Promise<PromptVersion> => {
    const form = new FormData();
    form.append("file", file);
    const res = await fetch(
      `${BASE}/projects/${projectId}/prompt-versions/import-md?version_label=${encodeURIComponent(versionLabel)}`,
      { method: "POST", body: form },
    );
    if (!res.ok) {
      throw new Error(`HTTP ${res.status}: ${await res.text()}`);
    }
    return res.json();
  },
  getSuite: (projectId: string) =>
    req<{ id: string; name: string; revision: number; cases: TestCaseItem[] }>(
      `/projects/${projectId}/test-suite`,
    ),
  evaluate: (versionId: string, kind: "adherence" | "override", threshold = 0.9) =>
    req<EvaluationRun>(`/prompt-versions/${versionId}/evaluate`, {
      method: "POST",
      body: JSON.stringify({ kind, threshold }),
    }),
  compare: (
    projectId: string,
    version_a_id: string,
    version_b_id: string,
    kind: "adherence" | "override" = "adherence",
    threshold = 0.9,
  ) =>
    req<CompareResponse>(`/projects/${projectId}/compare`, {
      method: "POST",
      body: JSON.stringify({ version_a_id, version_b_id, kind, threshold }),
    }),
  exportMdUrl: (versionId: string) => `${BASE}/prompt-versions/${versionId}/export-md`,
  reportUrl: (runId: string) => `${BASE}/runs/${runId}/report`,
};
