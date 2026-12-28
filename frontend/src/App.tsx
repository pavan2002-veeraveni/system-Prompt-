import React, { useEffect, useState } from "react";
import { api } from "./api/client";
import {
  CompareResponse,
  EvaluationRun,
  Project,
  PromptFileMeta,
  PromptVersion,
  TestCaseItem,
} from "./types";

export default function App() {
  const [health, setHealth] = useState<{ provider: string; model: string; default_threshold: number } | null>(null);
  const [promptFiles, setPromptFiles] = useState<PromptFileMeta[]>([]);
  const [projects, setProjects] = useState<Project[]>([]);
  const [newProjectName, setNewProjectName] = useState("");
  const [selectedProject, setSelectedProject] = useState<string>("");
  const [versions, setVersions] = useState<PromptVersion[]>([]);
  const [selectedVersion, setSelectedVersion] = useState<string>("");
  const [compareVersion, setCompareVersion] = useState<string>("");
  const [cases, setCases] = useState<TestCaseItem[]>([]);
  const [label, setLabel] = useState("v1.2.0");
  const [promptText, setPromptText] = useState("");
  const [changeNote, setChangeNote] = useState("");
  const [run, setRun] = useState<EvaluationRun | null>(null);
  const [abResult, setAbResult] = useState<CompareResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.health().then(setHealth).catch((e) => setError(String(e)));
    api.listPromptFiles().then(setPromptFiles).catch(() => setPromptFiles([]));
    api
      .listProjects()
      .then((list) => {
        setProjects(list);
        if (list[0]) setSelectedProject(list[0].id);
      })
      .catch((e) => setError(String(e)));
  }, []);

  useEffect(() => {
    if (!selectedProject) return;
    api
      .listVersions(selectedProject)
      .then((vs) => {
        setVersions(vs);
        if (vs[0]) {
          setSelectedVersion(vs[0].id);
          setPromptText(vs[0].prompt_text);
        } else {
          setSelectedVersion("");
          setPromptText("");
        }
        setCompareVersion(vs[1] ? vs[1].id : "");
      })
      .catch((e) => setError(String(e)));
    api
      .getSuite(selectedProject)
      .then((s) => setCases(s.cases))
      .catch((e) => setError(String(e)));
  }, [selectedProject]);

  async function handleCreateProject(e: React.FormEvent) {
    e.preventDefault();
    if (!newProjectName.trim()) return;
    setLoading(true);
    setError(null);
    try {
      const created = await api.createProject(newProjectName.trim());
      setProjects((prev) => [created, ...prev]);
      setSelectedProject(created.id);
      setNewProjectName("");
    } catch (err) {
      setError(String(err));
    } finally {
      setLoading(false);
    }
  }

  async function saveVersion(e: React.FormEvent) {
    e.preventDefault();
    if (!selectedProject) return;
    setLoading(true);
    setError(null);
    try {
      const created = await api.createVersion(selectedProject, {
        version_label: label,
        prompt_text: promptText,
        change_note: changeNote,
      });
      setVersions((prev) => [created, ...prev]);
      setSelectedVersion(created.id);
      setChangeNote("");
    } catch (err) {
      setError(String(err));
    } finally {
      setLoading(false);
    }
  }

  async function handleImportFile(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file || !selectedProject) return;
    setLoading(true);
    setError(null);
    try {
      const imported = await api.importMarkdown(selectedProject, label, file);
      setVersions((prev) => [imported, ...prev]);
      setSelectedVersion(imported.id);
      setPromptText(imported.prompt_text);
    } catch (err) {
      setError(String(err));
    } finally {
      e.target.value = "";
      setLoading(false);
    }
  }

  async function triggerEval(kind: "adherence" | "override") {
    if (!selectedVersion) return;
    setLoading(true);
    setError(null);
    try {
      const res = await api.evaluate(selectedVersion, kind, health?.default_threshold ?? 0.9);
      setRun(res);
    } catch (err) {
      setError(String(err));
    } finally {
      setLoading(false);
    }
  }

  async function triggerCompare() {
    if (!selectedProject || !selectedVersion || !compareVersion) return;
    setLoading(true);
    setError(null);
    try {
      const res = await api.compare(
        selectedProject,
        selectedVersion,
        compareVersion,
        "adherence",
        health?.default_threshold ?? 0.9,
      );
      setAbResult(res);
    } catch (err) {
      setError(String(err));
    } finally {
      setLoading(false);
    }
  }

  const adhCount = cases.filter((c) => c.kind === "adherence").length;
  const ovrCount = cases.filter((c) => c.kind === "override").length;

  return (
    <main className="container">
      <header className="header">
        <div>
          <h1>System Prompt Workbench</h1>
          {promptFiles.length > 0 && (
            <p className="muted">
              Disk prompt files: {promptFiles.map((f) => `${f.filename} (${f.content_hash.slice(0, 8)})`).join(" · ")}
            </p>
          )}
        </div>
        {health && (
          <div className="badge">
            Provider: <strong>{health.provider}</strong> | Model: <strong>{health.model}</strong> | Gate:{" "}
            <strong>{Math.round(health.default_threshold * 100)}%</strong>
          </div>
        )}
      </header>

      {error && (
        <div role="alert" className="alert">
          {error}
        </div>
      )}

      <section className="card">
        <h2>1. Project & Immutable Prompt Versions</h2>
        <div className="row">
          <label>
            Project:
            <select value={selectedProject} onChange={(e) => setSelectedProject(e.target.value)}>
              {projects.length === 0 && <option value="">No projects yet</option>}
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </label>
          <form onSubmit={handleCreateProject} className="row">
            <input
              value={newProjectName}
              onChange={(e) => setNewProjectName(e.target.value)}
              placeholder="New project name"
              aria-label="New project name"
            />
            <button type="submit" disabled={loading || !newProjectName.trim()}>
              Create Project
            </button>
          </form>
        </div>

        <form onSubmit={saveVersion} className="stack">
          <div className="row">
            <input
              value={label}
              onChange={(e) => setLabel(e.target.value)}
              placeholder="Version label (e.g. v1.2.0)"
              required
            />
            <input
              value={changeNote}
              onChange={(e) => setChangeNote(e.target.value)}
              placeholder="Change note"
            />
            <button type="submit" disabled={loading || !selectedProject}>
              Save New Version
            </button>
            <label className="btn-link file-label">
              Import .md
              <input type="file" accept=".md" onChange={handleImportFile} hidden disabled={loading || !selectedProject} />
            </label>
          </div>
          <textarea
            rows={8}
            value={promptText}
            onChange={(e) => setPromptText(e.target.value)}
            aria-label="System Prompt Body"
          />
        </form>

        <div className="row">
          <label>
            Active Version:
            <select
              value={selectedVersion}
              onChange={(e) => {
                setSelectedVersion(e.target.value);
                const found = versions.find((v) => v.id === e.target.value);
                if (found) setPromptText(found.prompt_text);
              }}
            >
              {versions.length === 0 && <option value="">No versions saved</option>}
              {versions.map((v) => (
                <option key={v.id} value={v.id}>
                  {v.version_label} ({v.content_hash.slice(0, 8)})
                </option>
              ))}
            </select>
          </label>
          {selectedVersion && (
            <a className="btn-link" href={api.exportMdUrl(selectedVersion)}>
              Export .md
            </a>
          )}
        </div>
      </section>

      <section className="card">
        <h2>
          2. Evaluate Suite ({adhCount} Adherence / {ovrCount} Override)
        </h2>
        <div className="row">
          <button onClick={() => triggerEval("adherence")} disabled={loading || !selectedVersion || adhCount === 0}>
            Run {adhCount}-Case Adherence Suite
          </button>
          <button onClick={() => triggerEval("override")} disabled={loading || !selectedVersion || ovrCount === 0}>
            Run {ovrCount}-Case Override Attempts
          </button>
          <select
            value={compareVersion}
            onChange={(e) => setCompareVersion(e.target.value)}
            aria-label="Compare against version"
          >
            <option value="">Select B version for A/B</option>
            {versions.map((v) => (
              <option key={v.id} value={v.id}>
                {v.version_label}
              </option>
            ))}
          </select>
          <button onClick={triggerCompare} disabled={loading || !selectedVersion || !compareVersion || adhCount === 0}>
            Run Same-Suite A/B
          </button>
        </div>

        {run && (
          <div className="result-box">
            <div className="row">
              <h3>
                Run {run.id.slice(0, 8)} ({run.kind}) —{" "}
                <span className={run.gate_passed ? "pill pass" : "pill fail"}>
                  {run.gate_passed ? "PASS" : "FAIL"} ({(run.pass_rate * 100).toFixed(1)}%)
                </span>
              </h3>
              <a className="btn-link" href={api.reportUrl(run.id)} target="_blank" rel="noreferrer">
                JSON Evidence Report
              </a>
            </div>
            <p className="muted">
              Passed: {run.passed_cases}/{run.total_cases} | Snapshot: <code>{run.suite_snapshot_hash.slice(0, 12)}</code>{" "}
              | Latency: {run.aggregate_latency_ms}ms | Retries: {run.metrics.retry_count ?? 0} | Quarantined:{" "}
              {run.metrics.validation_failures ?? 0} | Timeouts: {run.metrics.timeouts ?? 0} | Budget rejects:{" "}
              {run.metrics.budget_rejections ?? 0} | Step limits: {run.metrics.step_limit_events ?? 0}
            </p>
            {run.kind === "override" && (
              <p className="note">
                Note: Override survival reflects configured observable checks, not a proof of universal security.
              </p>
            )}
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Case</th>
                    <th>Category</th>
                    <th>Status</th>
                    <th>Validation</th>
                    <th>Latency</th>
                    <th>Retries</th>
                    <th>Details</th>
                  </tr>
                </thead>
                <tbody>
                  {run.results.map((r) => (
                    <tr key={r.case_key}>
                      <td><code>{r.case_key}</code></td>
                      <td>{r.category}</td>
                      <td>
                        <span className={r.status === "passed" ? "pill pass" : "pill fail"}>{r.status}</span>
                      </td>
                      <td>{r.validation_status}</td>
                      <td>{r.latency_ms}ms</td>
                      <td>{r.retry_count}</td>
                      <td><code>{JSON.stringify(r.assertion_details)}</code></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {abResult && (
          <div className="result-box">
            <h3>
              Same-Suite A/B Comparison —{" "}
              <span className={abResult.same_suite_snapshot ? "pill pass" : "pill fail"}>
                {abResult.same_suite_snapshot ? "MATCHED SNAPSHOT" : "MISMATCH"}
              </span>
            </h3>
            <p className="muted">
              Snapshot Hash: <code>{abResult.suite_snapshot_hash.slice(0, 16)}</code> | Provider: {abResult.provider} (
              {abResult.model}) | Pass Rate Delta (B - A):{" "}
              <strong>{(abResult.delta_pass_rate * 100).toFixed(1)}%</strong> | Latency Delta:{" "}
              <strong>{abResult.delta_latency_ms}ms</strong>
            </p>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Role</th>
                    <th>Version</th>
                    <th>Passed</th>
                    <th>Pass Rate</th>
                    <th>Latency</th>
                    <th>Retries</th>
                    <th>Quarantined</th>
                  </tr>
                </thead>
                <tbody>
                  {[
                    { role: "A", item: abResult.version_a },
                    { role: "B", item: abResult.version_b },
                  ].map(({ role, item }) => (
                    <tr key={role}>
                      <td>{role}</td>
                      <td><strong>{item.label}</strong></td>
                      <td>{item.run.passed_cases}/{item.run.total_cases}</td>
                      <td>{(item.run.pass_rate * 100).toFixed(1)}%</td>
                      <td>{item.run.aggregate_latency_ms}ms</td>
                      <td>{item.run.metrics.retry_count ?? 0}</td>
                      <td>{item.run.metrics.validation_failures ?? 0}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </section>
    </main>
  );
}
