import { useEffect, useState } from "react";
import { get } from "../api";
import type { PageProps } from "../App";
import { Card, ClassPill, ErrorBox, Note, useAction } from "../ui";

const PAGE = 50;

export default function Cohort({ project, go }: PageProps) {
  const [q, setQ] = useState("");
  const [cls, setCls] = useState("");
  const [warn, setWarn] = useState(false);
  const [sort, setSort] = useState("classification");
  const [offset, setOffset] = useState(0);
  const [data, setData] = useState<any>(null);
  const a = useAction();

  useEffect(() => {
    if (!project.open || !project.reports) return;
    const t = setTimeout(() => a.run(async () => setData(await get("/api/cohort", { q, cls, warnings: warn, sort, desc: sort !== "mrn", offset, limit: PAGE }))), 200);
    return () => clearTimeout(t);
  }, [q, cls, warn, sort, offset, project.id, project.reports, project.corrections]);

  if (!project.open || !project.reports)
    return (
      <div>
        <h1>Explore Cohort</h1>
        <Note>Run an analysis first (Import &amp; Process).</Note>
      </div>
    );

  return (
    <div>
      <h1>Explore Cohort</h1>
      <ErrorBox error={a.error} />
      <Card>
        <div className="row filters">
          <input aria-label="Search" placeholder="Search MRN, source, warning…" value={q} onChange={(e) => { setQ(e.target.value); setOffset(0); }} />
          <select aria-label="Class" value={cls} onChange={(e) => { setCls(e.target.value); setOffset(0); }}>
            <option value="">All classes</option>
            <option>Likely</option>
            <option>Possible</option>
            <option>Unlikely</option>
          </select>
          <label className="check">
            <input type="checkbox" checked={warn} onChange={(e) => { setWarn(e.target.checked); setOffset(0); }} /> Only patients with data warnings
          </label>
          <select aria-label="Sort" value={sort} onChange={(e) => setSort(e.target.value)}>
            <option value="classification">Sort: class</option>
            <option value="mrn">Sort: MRN</option>
            <option value="reports">Sort: number of reports</option>
            <option value="last_date">Sort: latest report</option>
          </select>
        </div>
        {data && (
          <>
            <p className="muted">
              {data.total} patients · {data.counts.Likely} Likely · {data.counts.Possible} Possible · {data.counts.Unlikely} Unlikely (patient class =
              highest class of the patient's eligible reports, as in the Excel results)
            </p>
            <table className="clickable">
              <thead>
                <tr>
                  <th>MRN</th>
                  <th>Class</th>
                  <th>Reports</th>
                  <th>First – last</th>
                  <th>Measurements</th>
                  <th>Duplicates</th>
                  <th>Sources</th>
                  <th>Warnings</th>
                </tr>
              </thead>
              <tbody>
                {data.rows.map((r: any) => (
                  <tr key={r.key} onClick={() => go(`patient/${r.key}`)} tabIndex={0} onKeyDown={(e) => e.key === "Enter" && go(`patient/${r.key}`)}>
                    <td>{r.unresolved ? <i>No MRN (identity unresolved)</i> : r.mrn}</td>
                    <td>
                      <ClassPill c={r.classification} />
                      {r.corrections > 0 && <span className="tag corr" title="has manual corrections">corrected</span>}
                    </td>
                    <td>{r.reports}</td>
                    <td className="nowrap">{r.first_date ? `${r.first_date} – ${r.last_date}` : <span className="muted">no dates</span>}</td>
                    <td>{r.measures.join(", ")}</td>
                    <td>{r.duplicates || ""}</td>
                    <td>{r.sources.join(", ")}</td>
                    <td className="warnings">{r.warnings.join("; ")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <div className="row">
              <button className="ghost small" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>
                Previous
              </button>
              <span className="muted">
                {data.total ? offset + 1 : 0}–{Math.min(offset + PAGE, data.total)} of {data.total}
              </span>
              <button className="ghost small" disabled={offset + PAGE >= data.total} onClick={() => setOffset(offset + PAGE)}>
                Next
              </button>
            </div>
          </>
        )}
      </Card>
    </div>
  );
}
