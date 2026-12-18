import { useEffect, useState } from "react";
import { get, post, put } from "../api";
import { Card, ErrorBox, Note, useAction } from "../ui";

export default function Settings() {
  const [s, setS] = useState<any>(null);
  const [d, setD] = useState<any>(null);
  const [inc, setInc] = useState<any[]>([]);
  const [saved, setSaved] = useState(false);
  const a = useAction();
  const load = () => a.run(async () => { setS(await get("/api/settings")); setD(await get("/api/diagnostics")); setInc((await get("/api/diagnostics/incomplete")).incomplete); });
  useEffect(() => { load(); }, []);
  const report = d ? JSON.stringify({ version: d.version, python: d.python, platform: d.platform, frozen: d.frozen, frontend_built: d.frontend_built, jobs: d.jobs, incomplete_transactions: d.incomplete_transactions }, null, 2) : "";
  return (
    <div>
      <h1>Settings &amp; Diagnostics</h1>
      <ErrorBox error={a.error} onClose={() => a.setError(null)} />
      {s && (
        <Card title="Default options for new analyses">
          <div className="grid3">
            <label>Duplicate reports<select value={s.dups} onChange={(e) => setS({ ...s, dups: e.target.value })}><option>Mark</option><option>Remove</option><option>Keep</option></select></label>
            <label>Duplicates in research analyses<select value={s.policy} onChange={(e) => setS({ ...s, policy: e.target.value })}><option value="exclude_confirmed">Exclude confirmed</option><option value="exclude_confirmed_and_suspected">Exclude confirmed + suspected</option><option value="include_all">Include all</option></select></label>
            <label>Stable margin (%)<input type="number" min={0} max={100} value={s.stable_pct} onChange={(e) => setS({ ...s, stable_pct: Number(e.target.value) })} /></label>
            <label className="check"><input type="checkbox" checked={s.followup} onChange={(e) => setS({ ...s, followup: e.target.checked })} /> Follow-up over time</label>
            <label className="check"><input type="checkbox" checked={s.include_text} onChange={(e) => setS({ ...s, include_text: e.target.checked })} /> Include report text in Excel</label>
            <label className="check"><input type="checkbox" checked={s.deid} onChange={(e) => setS({ ...s, deid: e.target.checked })} /> Redaction in Excel</label>
            <label className="check"><input type="checkbox" checked={s.review_deid} onChange={(e) => setS({ ...s, review_deid: e.target.checked })} /> Redaction in reviewer workbooks</label>
          </div>
          <button onClick={() => a.run(async () => { setS(await put("/api/settings", s)); setSaved(true); setTimeout(() => setSaved(false), 2000); })}>Save settings</button>
          {saved && <span className="ok-text"> Saved.</span>}
        </Card>
      )}
      {d && (
        <Card title="Diagnostics">
          <table>
            <tbody>
              <tr><td>Accio version</td><td>{d.version}</td></tr>
              <tr><td>Runtime</td><td>Python {d.python} · {d.platform}{d.frozen ? " · packaged" : ""}</td></tr>
              <tr><td>Network</td><td>{d.network}</td></tr>
              {Object.entries(d.storage).map(([k, v]) => <tr key={k}><td>Storage: {k}</td><td className="mono">{String(v)}</td></tr>)}
              {Object.entries(d.sizes_bytes).map(([k, v]) => <tr key={k}><td>Size: {k}</td><td>{(Number(v) / 1048576).toFixed(1)} MB</td></tr>)}
              <tr><td>Projects</td><td>{d.projects}</td></tr>
              <tr><td>Jobs interrupted when the app last stopped</td><td>{d.interrupted_jobs_at_start}</td></tr>
            </tbody>
          </table>
          <h3>Interrupted exports</h3>
          {inc.length === 0 ? <p className="muted">None.</p> : (
            <table><tbody>{inc.map((t) => <tr key={t.txid}><td>{t.kind}</td><td>{t.started}</td><td>{t.state}</td><td>{t.action}</td><td><button className="small ghost" onClick={() => a.run(async () => { await post(`/api/diagnostics/recover/${t.txid}`); await load(); })}>Undo this export</button></td></tr>)}</tbody></table>
          )}
          <h3>Diagnostic report</h3>
          <Note>Safe to share for support: it contains no report text, MRNs, names or file paths.</Note>
          <pre className="mono small">{report}</pre>
          <button className="ghost small" onClick={() => navigator.clipboard?.writeText(report)}>Copy</button>
        </Card>
      )}
    </div>
  );
}
