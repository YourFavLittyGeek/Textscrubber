import { useEffect, useState } from "react";
import { get, post } from "../api";
import type { PageProps } from "../App";
import { Card, Download, ErrorBox, Note, fmtTime, useAction } from "../ui";

export default function Exports({ project }: PageProps) {
  const [list, setList] = useState<any[]>([]);
  const a = useAction();
  const load = () => a.run(async () => setList((await get("/api/artifacts")).artifacts));
  useEffect(() => {
    if (project.open) load();
  }, [project.id, project.reports]);
  if (!project.open) return <div><h1>Export &amp; Reports</h1><Note>Open a project first.</Note></div>;
  return (
    <div>
      <h1>Export &amp; Reports</h1>
      <ErrorBox error={a.error} onClose={() => a.setError(null)} />
      <Card title="Create">
        <div className="row wrap">
          <button className="ghost" onClick={() => a.run(async () => { await post("/api/project/export"); await load(); })}>Project file (.accio)</button>
          {!!project.reports && <button className="ghost" onClick={() => a.run(async () => { await post("/api/corrected/export"); await load(); })}>Corrected results (.xlsx)</button>}
        </div>
        <p className="muted small">
          The results workbook is written by every analysis (Import &amp; Process); review samples, adjudication workbooks and
          validation reports are created under Research &amp; Validation. Files are written completely or not at all, and
          existing research files are never silently replaced.
        </p>
      </Card>
      <Card title="Files of this session">
        {list.length === 0 ? <p className="muted">No files yet in this session.</p> : (
          <table>
            <thead><tr><th>Kind</th><th>Created</th><th /></tr></thead>
            <tbody>
              {list.map((x) => <tr key={x.id}><td>{x.kind}</td><td>{fmtTime(x.time)}</td><td><Download id={x.id} name={x.name} /></td></tr>)}
            </tbody>
          </table>
        )}
        <p className="muted small">Downloads go to your browser's download folder. Key files contain MRNs: keep them separate from reviewer workbooks.</p>
      </Card>
    </div>
  );
}
