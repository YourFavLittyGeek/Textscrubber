import { useEffect, useState } from "react";
import { get, post, upload } from "../api";
import type { PageProps } from "../App";
import { Card, Download, ErrorBox, Note, useAction } from "../ui";

function pct(m: any) {
  if (!Array.isArray(m)) return "—";
  const [p, lo, hi] = m;
  return p === null ? "—" : `${(p * 100).toFixed(0)} % (95 % CI ${lo === null ? "?" : (lo * 100).toFixed(0)}–${hi === null ? "?" : (hi * 100).toFixed(0)})`;
}

function ReviewSample({ onDone }: { onDone: () => void }) {
  const [plan, setPlan] = useState<any>(null);
  const [deid, setDeid] = useState(true);
  const [decisions, setDecisions] = useState<Record<string, any>>({});
  const [reviewers, setReviewers] = useState("Reviewer 1");
  const [ack, setAck] = useState("");
  const [result, setResult] = useState<any>(null);
  const [overwrite] = useState(false);
  const a = useAction();
  const items: any[] = plan?.items || [];
  const allDecided = items.every((i) => decisions[i.key]?.action && (decisions[i.key].action !== "keep" || decisions[i.key].reason) && (decisions[i.key].action !== "edit" || decisions[i.key].text));
  return (
    <Card title="1. Review sample (blinded, stratified, patient-level)">
      <ErrorBox error={a.error} onClose={() => a.setError(null)} />
      {!plan && (
        <>
          <label className="check"><input type="checkbox" checked={deid} onChange={(e) => setDeid(e.target.checked)} /> Rule-based redaction of the text reviewers see (recommended)</label>
          <button disabled={a.busy} onClick={() => a.run(async () => { const p = await post("/api/research/review-plan", { review_deid: deid }); setPlan(p); setDecisions({}); setResult(null); })}>Draw a review sample</button>
        </>
      )}
      {plan && !result && (
        <>
          <p>
            {plan.units} {plan.unit === "patient" ? "patients" : "reports"} drawn (up to {plan.per_class.Likely} Likely, {plan.per_class.Possible} Possible, {plan.per_class.Unlikely} Unlikely), random seed {plan.seed} (recorded in the key file).
          </p>
          <h3>Privacy review: {items.length} flagged passage{items.length === 1 ? "" : "s"}</h3>
          <Note kind="warn">Automated checks are imperfect. Decide for every flagged passage what the reviewer sees. The workbook is pseudonymised, not certified de-identified.</Note>
          {items.length > 0 && (
            <button className="ghost small" onClick={() => setDecisions(Object.fromEntries(items.map((i) => [i.key, { action: "redact" }])))}>Redact all flagged passages</button>
          )}
          <div className="scroll tall">
            <table>
              <thead><tr><th>Category</th><th>Context</th><th>Decision</th></tr></thead>
              <tbody>
                {items.map((i) => {
                  const d = decisions[i.key] || {};
                  const set = (patch: any) => setDecisions({ ...decisions, [i.key]: { ...d, ...patch } });
                  return (
                    <tr key={i.key}>
                      <td>{i.category}</td>
                      <td className="small">{i.context}</td>
                      <td>
                        <select aria-label="decision" value={d.action || ""} onChange={(e) => set({ action: e.target.value })}>
                          <option value="">choose…</option><option value="redact">Redact</option><option value="edit">Replace with…</option><option value="keep">Keep (give a reason)</option>
                        </select>
                        {d.action === "edit" && <input placeholder="replacement" value={d.text || ""} onChange={(e) => set({ text: e.target.value })} />}
                        {d.action === "keep" && <input placeholder="reason" value={d.reason || ""} onChange={(e) => set({ reason: e.target.value })} />}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <div className="grid2">
            <label>Reviewers (names or initials, comma-separated: one workbook each)<input value={reviewers} onChange={(e) => setReviewers(e.target.value)} /></label>
            <label>Privacy review completed by<input value={ack} onChange={(e) => setAck(e.target.value)} /></label>
          </div>
          <div className="row">
            <button disabled={a.busy || !allDecided || (items.length > 0 && !ack.trim())} onClick={() => a.run(async () => { setResult(await post("/api/research/review-sample", { plan_id: plan.plan_id, reviewers, decisions, acknowledged_by: ack, overwrite })); onDone(); })}>Create reviewer workbooks and key file</button>
            <button className="ghost" onClick={() => setPlan(null)}>Cancel</button>
          </div>
        </>
      )}
      {result && (
        <>
          <Note kind="ok">Review sample of {result.units} {result.unit === "patient" ? "patients" : "reports"} saved. Give each reviewer their own workbook. Keep the key file away from reviewers: it links review codes to MRNs.</Note>
          {result.key_warnings?.length > 0 && <Note kind="warn">{result.key_warnings.join(" ")}</Note>}
          <div className="row wrap">{result.artifacts.map((x: any) => <Download key={x.id} id={x.id} name={x.name} />)}</div>
          <button className="ghost small" onClick={() => { setPlan(null); setResult(null); }}>Draw another sample</button>
        </>
      )}
    </Card>
  );
}

function LoadLabels({ which, onDone, disabled }: { which: "first" | "second"; onDone: (r: any) => void; disabled?: boolean }) {
  const [wb, setWb] = useState<any>(null);
  const [key, setKey] = useState<any>(null);
  const [info, setInfo] = useState<any>(null);
  const [cols, setCols] = useState<any>({});
  const [confirm, setConfirm] = useState(false);
  const [warning, setWarning] = useState("");
  const a = useAction();
  async function chooseWorkbook(f: File) {
    const up = await upload([f]);
    const ref = { upload_id: up.upload_id, input_id: up.inputs[0].input_id };
    const i = await post("/api/research/labels/inspect", ref);
    setWb(ref);
    setInfo(i);
    setCols({ id_col: i.guess.id_col, label_col: i.guess.label_col, key: i.guess.key, design: i.suggested_design, sheet: i.sheet });
    setConfirm(false);
  }
  return (
    <div className="labels">
      <ErrorBox error={a.error} onClose={() => a.setError(null)} />
      {warning && <Note kind="warn">{warning}</Note>}
      <label>
        {which === "first" ? "Reviewer 1" : "Reviewer 2"} workbook or label file
        <input type="file" accept=".xlsx,.csv" disabled={disabled} onChange={(e) => e.target.files?.[0] && a.run(() => chooseWorkbook(e.target.files![0]))} />
      </label>
      {info && (
        <>
          {info.coded && which === "first" && (
            <label>
              Key file of this review sample (…Accio key (do not share).xlsx) — required for workbooks with review codes
              <input type="file" accept=".xlsx" onChange={(e) => e.target.files?.[0] && a.run(async () => { const up = await upload([e.target.files![0]]); setKey({ key_upload_id: up.upload_id, key_input_id: up.inputs[0].input_id }); })} />
            </label>
          )}
          <div className="grid3">
            <label>ID column<select value={cols.id_col} onChange={(e) => setCols({ ...cols, id_col: e.target.value })}>{info.header.map((h: string) => <option key={h}>{h}</option>)}</select></label>
            <label>Label column<select value={cols.label_col} onChange={(e) => setCols({ ...cols, label_col: e.target.value })}>{info.header.map((h: string) => <option key={h}>{h}</option>)}</select></label>
            <label>Match on<select value={cols.key} onChange={(e) => setCols({ ...cols, key: e.target.value })}><option>Review ID</option><option>MRN</option><option>Accession</option></select></label>
            <label>Cases chosen by<select value={cols.design} onChange={(e) => setCols({ ...cols, design: e.target.value })}>{info.designs.map((d: string) => <option key={d}>{d}</option>)}</select></label>
          </div>
          {info.counts && <p className="muted">{info.counts.labels} labels ({info.counts.positive} positive) · {info.counts.indeterminate} indeterminate (never counted as negative) · {info.counts.conflicting} conflicting · {info.counts.unrecognised} not recognised{info.coded ? " (this workbook accepts only 1, 0 or I)" : ""}</p>}
          {info.problem && <Note kind="warn">{info.problem}</Note>}
          {info.vocabulary?.length > 0 && (
            <div>
              <Note kind="warn">This file uses words instead of 1 / 0 / I. Accio would read them as:</Note>
              <ul>{info.vocabulary.map((v: any) => <li key={v.word}>“{v.word}” → {v.read_as} ({v.n}×)</li>)}</ul>
              <label className="check"><input type="checkbox" checked={confirm} onChange={(e) => setConfirm(e.target.checked)} /> Every line is correct</label>
            </div>
          )}
          <button
            disabled={a.busy || (info.vocabulary?.length > 0 && !confirm)}
            onClick={() => a.run(async () => {
              const r = await post("/api/research/labels/load", { ...wb, ...(key || {}), ...cols, confirm_vocabulary: confirm, which });
              setWarning(r.warning || "");
              onDone(r.validation);
            })}
          >
            {which === "first" ? "Load and compare with Accio" : "Load and compare reviewers"}
          </button>
        </>
      )}
    </div>
  );
}

export default function Research({ project, refresh }: PageProps) {
  const [v, setV] = useState<any>(null);
  const [art, setArt] = useState<any[]>([]);
  const [learned, setLearned] = useState<any>(null);
  const a = useAction();
  const load = () => a.run(async () => setV(await get("/api/research/state")));
  useEffect(() => {
    if (project.open) load();
  }, [project.id, project.reports]);
  if (!project.open || !project.reports) return <div><h1>Research &amp; Validation</h1><Note>Run an analysis first.</Note></div>;
  const addArt = (x: any) => setArt((cur) => [x, ...cur]);
  const m = v?.loaded ? v.strict_w || v.strict : null;
  return (
    <div>
      <h1>Research &amp; Validation</h1>
      <Note>Every step uses the same checks as the desktop application: verified key files, one workbook per reviewer, five label states, an explicit reference standard, verified adjudication and the training-patient guard.</Note>
      <ErrorBox error={a.error} onClose={() => a.setError(null)} />
      <ReviewSample onDone={refresh} />
      <Card title="2. Reviewer labels">
        <LoadLabels which="first" onDone={(val) => { setV(val); refresh(); }} />
        {v?.loaded && (
          <>
            <hr />
            <LoadLabels which="second" onDone={(val) => setV(val)} />
          </>
        )}
      </Card>
      {v?.loaded && (
        <>
          <Card title="3. Agreement and reference standard">
            {v.inter_rater ? (
              <p>
                {v.inter_rater.units} units · 3-category κ = {v.inter_rater["3-category kappa"]?.[0]?.toFixed?.(2) ?? "—"} · binary κ = {v.inter_rater["binary kappa"]?.[0]?.toFixed?.(2) ?? "—"} · missing R1 {v.inter_rater["Missing labels (reviewer 1)"]}, R2 {v.inter_rater["Missing labels (reviewer 2)"]} · {v.inter_rater.disagreements} for adjudication
              </p>
            ) : <p className="muted">One reviewer: the reference standard is that reviewer's labels.</p>}
            <p>Reference standard: <b>{v.reference?.["Reference standard"]}</b>{v.adjudication_id ? ` · adjudication ${v.adjudication_id} (${v.adjudicated} decided)` : ""}</p>
            {v.two_reviewers && (
              <>
                <div className="row wrap">
                  {v.choices.map((c: string) => (
                    <button key={c} className={v.reference_choice === c ? "" : "ghost"} onClick={() => a.run(async () => setV(await post("/api/research/reference", { choice: c })))}>{c}</button>
                  ))}
                </div>
                <div className="row">
                  <button className="ghost" onClick={() => a.run(async () => { const r = await post("/api/research/adjudication/export"); addArt(r.artifact); })}>Export adjudication workbook</button>
                  <label className="button ghost">Import completed adjudication…<input type="file" hidden accept=".xlsx" onChange={(e) => e.target.files?.[0] && a.run(async () => { const up = await upload([e.target.files![0]]); const r = await post("/api/research/adjudication/import", { upload_id: up.upload_id, input_id: up.inputs[0].input_id }); setV(r.validation); })} /></label>
                </div>
              </>
            )}
          </Card>
          <Card title="4. Accio's automated result against the reference standard">
            <p className="muted">{v.matched} of {v.labels} labelled matched by {v.key}{v.unknown ? ` · ${v.unknown} labels not recognised` : ""} · {v.errors} disagreements{v.strict_w ? " · corrected for the stratified sample (weights)" : ""}</p>
            {m && (
              <table>
                <tbody>
                  {["Sensitivity", "Specificity", "PPV", "NPV"].map((k) => m[k] !== undefined && <tr key={k}><td>{k} (Likely = positive)</td><td>{pct(m[k])}</td></tr>)}
                </tbody>
              </table>
            )}
            {v["label counts"] && <p className="small muted">Reference labels: {Object.entries(v["label counts"]).map(([k, n]) => `${k}: ${n}`).join(" · ")}</p>}
            {v["profile provenance"] && <p className="small muted">{Object.entries(v["profile provenance"]).map(([k, n]) => `${k}: ${n}`).join(" · ")}</p>}
            <div className="row">
              <button onClick={() => a.run(async () => addArt(await post("/api/research/validation-report")))}>Save validation report</button>
              <button className="ghost" onClick={() => a.run(async () => setLearned(await post("/api/research/learn")))}>Learn weights → new profile</button>
            </div>
            {learned && <Note kind="ok">Saved the new profile “{learned.name}” from {learned.summary.n} labelled reports. Your original profile is unchanged. Validate the new profile on a DIFFERENT labelled sample (Accio refuses to validate it on its training patients).</Note>}
          </Card>
        </>
      )}
      {art.length > 0 && <Card title="Files from this page"><div className="row wrap">{art.map((x) => <Download key={x.id} id={x.id} name={x.name} />)}</div></Card>}
    </div>
  );
}
