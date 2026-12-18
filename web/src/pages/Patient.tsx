import { useEffect, useState } from "react";
import { get, post } from "../api";
import type { PageProps } from "../App";
import { Card, ClassPill, ErrorBox, Note, Sparkline, useAction } from "../ui";

export function Highlighted({ text, hits }: { text: string; hits: { sentence: string; status: string }[] }) {
  // the sentences that carried evidence are marked; the report text itself is shown unchanged
  const marks = hits.map((h) => h.sentence).filter((s) => s && text.includes(s));
  if (marks.length === 0) return <pre className="report">{text}</pre>;
  const parts: { t: string; m: boolean }[] = [];
  let rest = text;
  while (rest) {
    let best = -1, len = 0;
    for (const m of marks) {
      const i = rest.indexOf(m);
      if (i >= 0 && (best < 0 || i < best)) { best = i; len = m.length; }
    }
    if (best < 0) { parts.push({ t: rest, m: false }); break; }
    if (best > 0) parts.push({ t: rest.slice(0, best), m: false });
    parts.push({ t: rest.slice(best, best + len), m: true });
    rest = rest.slice(best + len);
  }
  return <pre className="report">{parts.map((p, i) => (p.m ? <mark key={i}>{p.t}</mark> : <span key={i}>{p.t}</span>))}</pre>;
}

export function CorrectionForm({ report, measurements, onDone }: { report: any; measurements: string[]; onDone: () => void }) {
  const [field, setField] = useState("Classification");
  const [measurement, setMeasurement] = useState(measurements[0] || "");
  const [value, setValue] = useState("");
  const [reviewer, setReviewer] = useState("");
  const [reason, setReason] = useState("");
  const a = useAction();
  const original =
    field === "Classification" ? report.classification : field === "Measurement" ? report.measures[measurement] ?? "(none found)" : field === "Report date" ? report.date : "(MRN as read)";
  return (
    <form
      className="correction-form"
      onSubmit={(e) => {
        e.preventDefault();
        a.run(async () => {
          await post("/api/corrections", { report_key: report.report_key, field, measurement, value, reviewer, reason });
          setValue("");
          setReason("");
          onDone();
        });
      }}
    >
      <ErrorBox error={a.error} />
      <div className="grid3">
        <label>
          Field
          <select value={field} onChange={(e) => { setField(e.target.value); setValue(""); }}>
            <option>Classification</option>
            {measurements.length > 0 && <option>Measurement</option>}
            <option>Report date</option>
            <option>MRN</option>
          </select>
        </label>
        {field === "Measurement" && (
          <label>
            Measurement
            <select value={measurement} onChange={(e) => setMeasurement(e.target.value)}>
              {measurements.map((m) => <option key={m}>{m}</option>)}
            </select>
          </label>
        )}
        <label>
          Accio's original output
          <input value={String(original)} readOnly className="readonly" />
        </label>
        <label>
          Corrected value
          {field === "Classification" ? (
            <select value={value} onChange={(e) => setValue(e.target.value)} required>
              <option value="">choose…</option>
              <option>Likely</option>
              <option>Possible</option>
              <option>Unlikely</option>
            </select>
          ) : (
            <input value={value} onChange={(e) => setValue(e.target.value)} required type={field === "Measurement" ? "number" : "text"} step="any" />
          )}
        </label>
        <label>
          Reviewer (name or initials) *
          <input value={reviewer} onChange={(e) => setReviewer(e.target.value)} required />
        </label>
        <label>
          Reason / comment
          <input value={reason} onChange={(e) => setReason(e.target.value)} />
        </label>
      </div>
      <button disabled={a.busy}>Record correction</button>
      <span className="muted small"> The original result is kept unchanged; corrections are not used for validation or learning.</span>
    </form>
  );
}

export default function Patient({ patientKey, go }: PageProps & { patientKey: string }) {
  const [p, setP] = useState<any>(null);
  const [tl, setTl] = useState<any>(null);
  const [open, setOpen] = useState<string>("");
  const [correcting, setCorrecting] = useState<string>("");
  const a = useAction();
  const load = () =>
    a.run(async () => {
      const pp = await get(`/api/patients/${encodeURIComponent(patientKey)}`);
      setP(pp);
      setTl(pp.summary.unresolved ? null : await get(`/api/patients/${encodeURIComponent(patientKey)}/timeline`));
    });
  useEffect(() => {
    load();
  }, [patientKey]);

  if (!p) return <div><ErrorBox error={a.error} />{a.busy && <p>Loading…</p>}</div>;
  const s = p.summary;
  const measurements = Array.from(new Set(p.reports.flatMap((r: any) => Object.keys(r.measures).filter((k) => !k.includes(" @ "))))) as string[];
  return (
    <div>
      <button className="ghost small" onClick={() => go("cohort")}>← Cohort</button>
      <h1>{s.unresolved ? "Reports without an MRN" : `Patient ${s.mrn}`}</h1>
      <ErrorBox error={a.error} />
      <Card>
        <div className="facts">
          <div><span>Class (Accio's original output)</span><ClassPill c={s.classification} /></div>
          <div><span>Reports</span>{s.reports} ({s.eligible_reports} eligible for research)</div>
          <div><span>Dates</span>{s.first_date ? `${s.first_date} – ${s.last_date}` : "none"}</div>
          <div><span>Duplicates</span>{s.duplicates}</div>
          <div><span>Sources</span>{s.sources.join(", ") || "—"}</div>
          <div><span>Corrections</span>{s.corrections}</div>
        </div>
        {s.warnings.length > 0 && <Note kind="warn">Data quality: {s.warnings.join("; ")}</Note>}
        {s.unresolved && <Note kind="warn">These reports have no MRN. They are never merged into a patient and have no timeline.</Note>}
      </Card>
      {tl && (
        <Card title="Timeline">
          <Note>{tl.growth_note}</Note>
          <Note>{tl.match_note}</Note>
          {tl.series.length === 0 ? (
            <p className="muted">No measurements in this patient's dated, eligible reports.</p>
          ) : (
            <table>
              <thead>
                <tr>
                  <th>Measurement</th>
                  <th>Location</th>
                  <th>Lesion matching</th>
                  <th>History</th>
                  <th>First → last</th>
                  <th>Change</th>
                  <th>Trend (stable if within)</th>
                </tr>
              </thead>
              <tbody>
                {tl.series.map((x: any, i: number) => (
                  <tr key={i}>
                    <td>{x.measurement}</td>
                    <td>{x.location || "—"}</td>
                    <td>
                      <span className={`tag ${x.match === "confirmed by location" ? "ok" : x.match === "single series" ? "" : "warn"}`}>{x.match}</span>
                      {x.note && <div className="muted small">{x.note}</div>}
                    </td>
                    <td><Sparkline points={x.points} /></td>
                    <td className="nowrap">{x.first[1]} ({x.first[0]}) → {x.last[1]} ({x.last[0]})</td>
                    <td>{x.change}{x.change_pct !== "" ? ` (${x.change_pct} %)` : ""}{x.months !== "" ? ` over ${x.months} months` : ""}</td>
                    <td><b>{x.trend}</b> <span className="muted">(±{x.tolerance})</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {tl.undated_reports.length > 0 && <Note kind="warn">{tl.undated_reports.length} report(s) without a usable date are not placed in the timeline.</Note>}
        </Card>
      )}
      <Card title="Reports (date order)">
        {p.reports.map((r: any) => (
          <div className="report-block" key={r.report_key}>
            <div className="row spread clickable" onClick={() => setOpen(open === r.report_key ? "" : r.report_key)}>
              <div>
                <b>{r.date || "no date"}</b> · {r.exam || r.source} <ClassPill c={r.classification} /> <span className="muted">score {r.score}</span>
                {r.duplicate && <span className="tag warn">duplicate: {r.duplicate}</span>}
                {r.excluded && <span className="tag">excluded from research: {r.excluded}</span>}
                {r.source_input && <span className="tag">{r.source_input}</span>}
                {r.corrections.length > 0 && <span className="tag corr">corrected</span>}
              </div>
              <span className="muted">{open === r.report_key ? "Hide" : "Show evidence"}</span>
            </div>
            {r.corrections.length > 0 && (
              <table className="corr-table">
                <thead><tr><th>Field</th><th>Accio's original output</th><th>Corrected</th><th>By</th><th>When</th></tr></thead>
                <tbody>
                  {r.corrections.map((c: any) => (
                    <tr key={c.id}><td>{c.field}{c.measurement ? `: ${c.measurement}` : ""}</td><td>{String(c.original)}</td><td><b>{String(c.corrected)}</b></td><td>{c.reviewer}</td><td>{c.time}</td></tr>
                  ))}
                </tbody>
              </table>
            )}
            {open === r.report_key && (
              <div className="evidence">
                {r.warnings.length > 0 && <Note kind="warn">{r.warnings.join("; ")}</Note>}
                <div className="grid2">
                  <div>
                    <h4>Evidence</h4>
                    <table>
                      <thead><tr><th>Concept</th><th>Term</th><th>Status</th><th>Points</th></tr></thead>
                      <tbody>
                        {r.hits.map((h: any, i: number) => (
                          <tr key={i}><td>{h.concept}</td><td>{h.term}</td><td>{h.status}{h.change ? ` · ${h.change}` : ""}</td><td>{h.contribution}</td></tr>
                        ))}
                      </tbody>
                    </table>
                    <h4>Measurements</h4>
                    {r.measure_evidence.length === 0 ? <p className="muted">None found.</p> : (
                      <table>
                        <thead><tr><th>Measurement</th><th>Value</th><th>Location</th><th>Sentence</th></tr></thead>
                        <tbody>
                          {r.measure_evidence.map((m: any, i: number) => (
                            <tr key={i}><td>{m.measurement}</td><td>{m.value} {m.unit}</td><td>{m.location}{m.location_from ? ` (${m.location_from})` : ""}</td><td className="small">{m.sentence}</td></tr>
                          ))}
                        </tbody>
                      </table>
                    )}
                  </div>
                  <div>
                    <h4>Report text</h4>
                    <Highlighted text={r.text} hits={r.hits} />
                  </div>
                </div>
                {correcting === r.report_key ? (
                  <CorrectionForm report={r} measurements={measurements} onDone={() => { setCorrecting(""); load(); }} />
                ) : (
                  <button className="ghost small" onClick={() => setCorrecting(r.report_key)}>Correct a value…</button>
                )}
              </div>
            )}
          </div>
        ))}
      </Card>
    </div>
  );
}
