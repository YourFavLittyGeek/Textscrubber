import { useEffect, useRef, useState } from "react";
import { get, post, upload } from "../api";
import type { PageProps } from "../App";
import { Card, Download, ErrorBox, Note, fmtTime, useAction } from "../ui";

interface P {
  id: string;
  name: string;
  created: number;
  opened: number;
  exists: boolean;
}

export default function Projects({ project, refresh, go }: PageProps) {
  const [list, setList] = useState<P[]>([]);
  const [name, setName] = useState("");
  const [rename, setRename] = useState("");
  const [backups, setBackups] = useState<any[]>([]);
  const [exported, setExported] = useState<any>(null);
  const a = useAction();
  const fileRef = useRef<HTMLInputElement>(null);

  const load = async () => {
    const r = await get("/api/projects");
    setList(r.projects);
    if (r.current.open) setBackups((await get("/api/project/backups")).backups);
    else setBackups([]);
  };
  useEffect(() => {
    a.run(load);
  }, [project.id]);

  return (
    <div>
      <h1>Projects</h1>
      <ErrorBox error={a.error} onClose={() => a.setError(null)} />
      <div className="grid2">
        <Card title="New project">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              a.run(async () => {
                await post("/api/projects", { name });
                setName("");
                await refresh();
                await load();
                go("import");
              });
            }}
          >
            <label>
              Project name
              <input value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Aneurysm follow-up 2025" required />
            </label>
            <button disabled={a.busy || !name.trim()}>Create project</button>
          </form>
          <hr />
          <label>
            Open an existing .accio project file (1.9 or 1.10). A copy is opened; your file is not changed.
            <input
              ref={fileRef}
              type="file"
              accept=".accio"
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (!f) return;
                a.run(async () => {
                  const up = await upload([f]);
                  await post("/api/projects/import", { upload_id: up.upload_id, input_id: up.inputs[0].input_id });
                  await refresh();
                  await load();
                });
                if (fileRef.current) fileRef.current.value = "";
              }}
            />
          </label>
        </Card>
        {project.open && (
          <Card title="Current project">
            <p>
              <b>{project.name}</b>
            </p>
            {project.opened_from_format === 1 && (
              <Note>Opened from an Accio 1.9 project. It is saved in the 1.10 format from now on.</Note>
            )}
            <form
              className="row"
              onSubmit={(e) => {
                e.preventDefault();
                a.run(async () => {
                  await post("/api/project/rename", { name: rename });
                  setRename("");
                  await refresh();
                  await load();
                });
              }}
            >
              <input value={rename} onChange={(e) => setRename(e.target.value)} placeholder="New name" />
              <button className="ghost" disabled={!rename.trim()}>
                Rename
              </button>
            </form>
            <div className="row">
              <button className="ghost" onClick={() => a.run(async () => { await post("/api/project/save"); await load(); })}>
                Save now
              </button>
              <button className="ghost" onClick={() => a.run(async () => setExported(await post("/api/project/export")))}>
                Export project file
              </button>
              <button className="ghost" onClick={() => a.run(async () => { await post("/api/project/close"); await refresh(); await load(); })}>
                Close project
              </button>
            </div>
            {exported && <Download id={exported.id} name={exported.name} />}
            <p className="muted small">The project saves itself after every step. Earlier versions are kept as backups.</p>
            <h3>Backups</h3>
            {backups.length === 0 ? (
              <p className="muted">None yet.</p>
            ) : (
              <table>
                <tbody>
                  {backups.slice(0, 5).map((b) => (
                    <tr key={b.name}>
                      <td>{fmtTime(b.time)}</td>
                      <td>
                        <button
                          className="ghost small"
                          onClick={() =>
                            confirm("Restore this backup? The current state is kept as a backup first.") &&
                            a.run(async () => { await post("/api/project/backups/restore", { name: b.name }); await refresh(); await load(); })
                          }
                        >
                          Restore
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Card>
        )}
      </div>
      <Card title="Recent projects">
        {list.length === 0 ? (
          <p className="muted">No projects yet.</p>
        ) : (
          <table>
            <thead>
              <tr>
                <th>Name</th>
                <th>Last opened</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {list.map((p) => (
                <tr key={p.id} className={p.id === project.id ? "current" : ""}>
                  <td>{p.name}</td>
                  <td>{fmtTime(p.opened)}</td>
                  <td className="actions">
                    <button
                      className="small"
                      disabled={!p.exists || p.id === project.id}
                      onClick={() => a.run(async () => { await post(`/api/projects/${p.id}/open`); await refresh(); await load(); go("cohort"); })}
                    >
                      Open
                    </button>
                    <button
                      className="ghost small"
                      onClick={() =>
                        confirm(`Remove “${p.name}” from the list? Its file is moved to the backups folder, not deleted.`) &&
                        a.run(async () => { await post(`/api/projects/${p.id}/delete`); await refresh(); await load(); })
                      }
                    >
                      Remove
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
      {project.open && project.audit && project.audit.length > 0 && (
        <Card title="Project history">
          <table>
            <tbody>
              {[...project.audit].reverse().slice(0, 15).map((x, i) => (
                <tr key={i}>
                  <td className="nowrap">{fmtTime(x.time)}</td>
                  <td>{x.action}</td>
                  <td className="muted">{x.detail}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
    </div>
  );
}
