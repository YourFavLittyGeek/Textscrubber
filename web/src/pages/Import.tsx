import { useEffect, useRef, useState } from "react";
import { get, post, upload, UploadInput } from "../api";
import type { PageProps } from "../App";
import { Card, Download, ErrorBox, Note, useAction } from "../ui";

const ROLES: [string, string, boolean][] = [
  ["MRN", "MRN", true],
  ["Report text", "Report text", true],
  ["Accession", "Accession number", false],
  ["Report date", "Report date", false],
  ["Exam", "Exam / study name", false],
];

export interface InputState extends UploadInput {
  upload_id: string;
  name: string;
  mapping: Record<string, string>;
  skipped?: string[];
  sheet?: string;
  sheets?: string[];
  header?: string[];
  rows?: string[][];
  patient_folders: boolean;
  warnings?: string[];
}

export default function ImportPage({ project, refresh, go }: PageProps) {
  const [inputs, setInputs] = useState<InputState[]>([]);
  const [profiles, setProfiles] = useState<any[]>([]);
  const [profile, setProfile] = useState("");
  const [opts, setOpts] = useState<any>(null);
  const [job, setJob] = useState<any>(null);
  const a = useAction();
  const files = useRef<HTMLInputElement>(null);
  const folder = useRef<HTMLInputElement>(null);

  useEffect(() => {
    a.run(async () => {
      const p = (await get("/api/profiles")).profiles.filter((x: any) => !x.error);
      setProfiles(p);
      setProfile((cur) => cur || (p.find((x: any) => /aneurysm/i.test(x.name)) || p[0])?.file || "");
      setOpts(await get("/api/settings"));
    });
  }, []);

  useEffect(() => {
    if (!job || !["running", "queued"].includes(job.status)) return;
    const t = setTimeout(async () => {
      const j = await get(`/api/jobs/${job.id}`);
      setJob(j);
      if (j.status === "done") await refresh();
    }, 400);
    return () => clearTimeout(t);
  }, [job]);

  async function add(list: FileList | null) {
    if (!list || list.length === 0) return;
    await a.run(async () => {
      const up = await upload(Array.from(list));
      const news: InputState[] = [];
      for (const i of up.inputs) {
        if (i.kind === "project") continue;
        const skipped = (up.skipped || []).filter((f: string) => f.split("/")[0] === i.label);
        const s: InputState = { ...i, upload_id: up.upload_id, name: i.label, mapping: {}, patient_folders: i.kind === "folder", skipped };
        if (i.kind === "table") {
          const pv = await get(`/api/uploads/${up.upload_id}/preview`, { input_id: i.input_id });
          Object.assign(s, { sheets: pv.sheets, sheet: pv.sheet, header: pv.header, rows: pv.rows, mapping: pv.guess, warnings: pv.warnings });
        }
        news.push(s);
      }
      setInputs((cur) => [...cur, ...news]);
    });
    if (files.current) files.current.value = "";
    if (folder.current) folder.current.value = "";
  }

  async function changeSheet(idx: number, sheet: string) {
    const s = inputs[idx];
    await a.run(async () => {
      const pv = await get(`/api/uploads/${s.upload_id}/preview`, { input_id: s.input_id, sheet });
      setInputs((cur) => cur.map((x, i) => (i === idx ? { ...x, sheet, header: pv.header, rows: pv.rows, mapping: pv.guess } : x)));
    });
  }

  const update = (idx: number, patch: Partial<InputState>) => setInputs((cur) => cur.map((x, i) => (i === idx ? { ...x, ...patch } : x)));
  const ready = project.open && inputs.length > 0 && profile && inputs.every((i) => i.kind !== "table" || (i.mapping.MRN && i.mapping["Report text"]));

  function run() {
    a.run(async () => {
      const r = await post("/api/analysis", {
        profile,
        options: opts,
        inputs: inputs.map((i) => ({ upload_id: i.upload_id, input_id: i.input_id, mapping: i.mapping, sheet: i.sheet || null, patient_folders: i.patient_folders, label: i.name })),
      });
      setJob({ id: r.job_id, status: "running", done: 0, total: 0 });
    });
  }

  if (!project.open)
    return (
      <div>
        <h1>Import &amp; Process</h1>
        <Note>Create or open a project first.</Note>
        <button onClick={() => go("projects")}>Go to Projects</button>
      </div>
    );

  const running = job && ["running", "queued"].includes(job.status);
  return (
    <div>
      <h1>Import &amp; Process</h1>
      <ErrorBox error={a.error} onClose={() => a.setError(null)} />
      <Card title="1. Inputs">
        <p className="muted">
          Add spreadsheets (.xlsx, .csv) and folders of reports (.pdf, .docx, .rtf, .txt). Several inputs are analysed as
          one cohort; every report keeps the input it came from, and duplicates are detected across inputs.
        </p>
        <div className="row">
          <label className="button ghost">
            Add files…
            <input ref={files} type="file" multiple hidden accept=".xlsx,.xlsm,.csv,.txt,.rtf,.docx,.pdf" onChange={(e) => add(e.target.files)} />
          </label>
          <label className="button ghost">
            Add a folder…
            {/* @ts-expect-error webkitdirectory is supported by Chromium, Edge and Firefox */}
            <input ref={folder} type="file" hidden webkitdirectory="" directory="" multiple onChange={(e) => add(e.target.files)} />
          </label>
        </div>
        {inputs.map((s, idx) => (
          <div className="input-block" key={s.upload_id + s.input_id}>
            <div className="row spread">
              <label className="grow">
                Input name (shown as “Source input”)
                <input value={s.name} onChange={(e) => update(idx, { name: e.target.value })} />
              </label>
              <span className="tag">{s.kind === "table" ? "spreadsheet" : `folder · ${s.files} files`}</span>
              <button className="ghost small" onClick={() => setInputs((cur) => cur.filter((_, i) => i !== idx))}>
                Remove
              </button>
            </div>
            {s.kind === "folder" && (
              <label className="check">
                <input type="checkbox" checked={s.patient_folders} onChange={(e) => update(idx, { patient_folders: e.target.checked })} />
                One subfolder per patient (the subfolder name is the MRN)
              </label>
            )}
            {s.skipped && s.skipped.length > 0 && (
              <Note kind="warn">
                {s.skipped.length} file(s) of an unsupported type will be listed as "Unsupported" in the extraction report and not read
                (e.g. {s.skipped.slice(0, 3).join(", ")}).
              </Note>
            )}
            {s.kind === "table" && (
              <>
                {s.sheets && s.sheets.length > 1 && (
                  <label>
                    Sheet
                    <select value={s.sheet} onChange={(e) => changeSheet(idx, e.target.value)}>
                      {s.sheets.map((x) => (
                        <option key={x}>{x}</option>
                      ))}
                    </select>
                  </label>
                )}
                <div className="mapping">
                  {ROLES.map(([role, label, req]) => (
                    <label key={role}>
                      {label}
                      {req ? " *" : ""}
                      <select
                        aria-label={`${label} column for ${s.name}`}
                        value={s.mapping[role] || ""}
                        onChange={(e) => {
                          const m = { ...s.mapping };
                          if (e.target.value) m[role] = e.target.value;
                          else delete m[role];
                          update(idx, { mapping: m });
                        }}
                      >
                        <option value="">— not used —</option>
                        {(s.header || []).map((h) => (
                          <option key={h}>{h}</option>
                        ))}
                      </select>
                    </label>
                  ))}
                </div>
                {s.warnings && s.warnings.length > 0 && <Note kind="warn">{s.warnings.join(" ")}</Note>}
                {s.rows && s.rows.length > 0 && (
                  <details>
                    <summary>Preview first rows</summary>
                    <div className="scroll">
                      <table className="preview">
                        <thead>
                          <tr>{(s.header || []).map((h) => <th key={h}>{h}</th>)}</tr>
                        </thead>
                        <tbody>
                          {s.rows.map((r, i) => (
                            <tr key={i}>{r.map((c, j) => <td key={j}>{c.length > 80 ? c.slice(0, 80) + "…" : c}</td>)}</tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </details>
                )}
              </>
            )}
          </div>
        ))}
      </Card>
      <Card title="2. Profile and options">
        <div className="grid3">
          <label>
            Profile
            <select value={profile} onChange={(e) => setProfile(e.target.value)}>
              {profiles.map((p) => (
                <option key={p.file} value={p.file}>
                  {p.name}
                </option>
              ))}
            </select>
          </label>
          {opts && (
            <>
              <label>
                Duplicate reports
                <select value={opts.dups} onChange={(e) => setOpts({ ...opts, dups: e.target.value })}>
                  <option>Mark</option>
                  <option>Remove</option>
                  <option>Keep</option>
                </select>
              </label>
              <label>
                Duplicates in research analyses
                <select value={opts.policy} onChange={(e) => setOpts({ ...opts, policy: e.target.value })}>
                  <option value="exclude_confirmed">Exclude confirmed</option>
                  <option value="exclude_confirmed_and_suspected">Exclude confirmed + suspected</option>
                  <option value="include_all">Include all</option>
                </select>
              </label>
              <label>
                Stable margin (% of first value)
                <input type="number" min={0} max={100} step={1} value={opts.stable_pct} onChange={(e) => setOpts({ ...opts, stable_pct: Number(e.target.value) })} />
              </label>
              <label className="check">
                <input type="checkbox" checked={opts.followup} onChange={(e) => setOpts({ ...opts, followup: e.target.checked })} /> Follow-up over time
              </label>
              <label className="check">
                <input type="checkbox" checked={opts.include_text} onChange={(e) => setOpts({ ...opts, include_text: e.target.checked })} /> Include report text in Excel
              </label>
              <label className="check">
                <input type="checkbox" checked={opts.deid} onChange={(e) => setOpts({ ...opts, deid: e.target.checked })} /> Rule-based redaction in Excel
              </label>
            </>
          )}
        </div>
      </Card>
      <Card title="3. Run">
        <div className="row">
          <button disabled={!ready || running || a.busy} onClick={run}>
            Run analysis
          </button>
          {running && (
            <button className="ghost" onClick={() => post(`/api/jobs/${job.id}/cancel`)}>
              Cancel
            </button>
          )}
        </div>
        {job && (
          <div className="job" aria-live="polite">
            {running && (
              <>
                <progress max={job.total || 1} value={job.done || 0} />
                <span>
                  {job.total ? `Analysed ${job.done} of ${job.total} reports` : job.stage || "Reading the inputs…"}
                </span>
              </>
            )}
            {job.status === "done" && job.result && (
              <div>
                <Note kind="ok">
                  Done: {job.result.reports} reports analysed{job.result.problems ? `, ${job.result.problems} documents could not be read (listed in the Excel file)` : ""}.
                </Note>
                <pre className="summary">{(job.result.summary || []).join("\n")}</pre>
                <div className="row">
                  <Download id={job.result.artifact.id} name={job.result.artifact.name} />
                  <button onClick={() => go("cohort")}>Explore Cohort</button>
                </div>
              </div>
            )}
            {["failed", "cancelled", "interrupted"].includes(job.status) && <Note kind="warn">{job.message}</Note>}
          </div>
        )}
      </Card>
    </div>
  );
}
