import { useEffect, useState } from "react";
import { get, post } from "../api";
import type { PageProps } from "../App";
import { Card, Download, ErrorBox, Note, useAction } from "../ui";

export default function Corrections({ project, refresh }: PageProps) {
  const [rows, setRows] = useState<any[]>([]);
  const [log, setLog] = useState<any[]>([]);
  const [art, setArt] = useState<any>(null);
  const [who, setWho] = useState("");
  const a = useAction();
  const load = () =>
    a.run(async () => {
      setRows((await get("/api/corrected", { only: true })).rows);
      setLog((await get("/api/corrections")).corrections);
    });
  useEffect(() => {
    if (project.open && project.reports) load();
  }, [project.id]);

  if (!project.open || !project.reports) return <div><h1>Corrections</h1><Note>Run an analysis first.</Note></div>;
  const withdrawn = new Set(log.filter((c) => c.type === "withdrawal").map((c) => c.withdraws));
  return (
    <div>
      <h1>Corrections</h1>
      <Note>
        Corrections are a separate, attributed overlay. Accio's original output is never overwritten and is shown beside
        every corrected value. Corrected values are not used for learning, validation, sampling or the reference standard.
        Record a correction from a patient's report (Explore Cohort → patient → Show evidence → Correct a value).
      </Note>
      <ErrorBox error={a.error} onClose={() => a.setError(null)} />
      <Card title={`Corrected results (${rows.length} report${rows.length === 1 ? "" : "s"})`} actions={<button className="ghost small" onClick={() => a.run(async () => setArt(await post("/api/corrected/export")))}>Export corrected results (.xlsx)</button>}>
        {art && <Download id={art.id} name={art.name} />}
        {rows.length === 0 ? <p className="muted">No corrections in force.</p> : (
          <table>
            <thead><tr><th>Report</th><th>Field</th><th>Accio's original output</th><th>Corrected value</th></tr></thead>
            <tbody>
              {rows.flatMap((r) =>
                Object.entries(r.fields).filter(([, v]: any) => v.corrected !== null).map(([f, v]: any) => (
                  <tr key={r.report_key + f}><td>{r.source}</td><td>{f}</td><td className="original">{String(v.original)}</td><td className="corrected"><b>{String(v.corrected)}</b></td></tr>
                )),
              )}
            </tbody>
          </table>
        )}
      </Card>
      <Card title="Correction log (append-only)">
        <label>Your name or initials (needed to withdraw)<input value={who} onChange={(e) => setWho(e.target.value)} /></label>
        <table>
          <thead><tr><th>When</th><th>Type</th><th>Field</th><th>Original</th><th>Corrected</th><th>Reviewer</th><th>Reason</th><th /></tr></thead>
          <tbody>
            {[...log].reverse().map((c) => (
              <tr key={c.id} className={withdrawn.has(c.id) ? "withdrawn" : ""}>
                <td className="nowrap">{c.time}</td>
                <td>{c.type}{withdrawn.has(c.id) ? " (withdrawn)" : ""}</td>
                <td>{c.field}{c.measurement ? `: ${c.measurement}` : ""}</td>
                <td>{c.original !== undefined ? String(c.original) : ""}</td>
                <td>{c.corrected !== undefined ? String(c.corrected) : ""}</td>
                <td>{c.reviewer}</td>
                <td>{c.reason}</td>
                <td>
                  {c.type === "correction" && !withdrawn.has(c.id) && (
                    <button className="ghost small" disabled={!who.trim()} onClick={() => a.run(async () => { await post(`/api/corrections/${c.id}/withdraw`, { reviewer: who }); await load(); await refresh(); })}>Withdraw</button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  );
}
