import { useEffect, useState } from "react";
import { get, post } from "../api";
import { Card, ClassPill, ErrorBox, Note, useAction } from "../ui";

const EXAMPLE = "FINDINGS: Saccular aneurysm of the left MCA bifurcation measuring 6 mm. No aneurysm elsewhere.\nIMPRESSION: Left MCA aneurysm, 6 mm.";

export default function TestProfile() {
  const [profiles, setProfiles] = useState<any[]>([]);
  const [profile, setProfile] = useState("");
  const [def, setDef] = useState<any>(null);
  const [text, setText] = useState(EXAMPLE);
  const [res, setRes] = useState<any>(null);
  const a = useAction();
  useEffect(() => {
    a.run(async () => {
      const p = (await get("/api/profiles")).profiles.filter((x: any) => !x.error);
      setProfiles(p);
      setProfile((p.find((x: any) => /aneurysm/i.test(x.name)) || p[0])?.file || "");
    });
  }, []);
  useEffect(() => {
    if (profile) a.run(async () => { setDef(await get(`/api/profiles/${encodeURIComponent(profile)}`)); setRes(null); });
  }, [profile]);
  return (
    <div>
      <h1>Test a Profile</h1>
      <Note>Paste or type a report and see exactly how the profile reads it: each term found, whether it counts (negated, uncertain, historical, family history…), the points it adds, and the class. Nothing is saved.</Note>
      <ErrorBox error={a.error} onClose={() => a.setError(null)} />
      <div className="grid2">
        <Card title="Report">
          <label>Profile<select value={profile} onChange={(e) => setProfile(e.target.value)}>{profiles.map((p) => <option key={p.file} value={p.file}>{p.name}</option>)}</select></label>
          <textarea aria-label="Report text" rows={12} value={text} onChange={(e) => setText(e.target.value)} />
          <button disabled={!text.trim() || a.busy} onClick={() => a.run(async () => setRes(await post("/api/profile-test", { profile, text })))}>Test</button>
        </Card>
        <Card title="Result">
          {!res ? <p className="muted">Press Test.</p> : (
            <>
              <p><ClassPill c={res.classification} /> score <b>{res.score}</b> — Likely from {res.likely_threshold}, Possible from {res.possible_threshold}{!res.requirement_met ? " · required concept missing" : ""}</p>
              <table>
                <thead><tr><th>Concept</th><th>Term</th><th>How it was read</th><th>Points</th></tr></thead>
                <tbody>{res.hits.map((h: any, i: number) => <tr key={i}><td>{h.concept}</td><td>{h.term}</td><td>{h.status}{h.section === "history" ? " (history section)" : ""}</td><td>{h.contribution}</td></tr>)}</tbody>
              </table>
              {Object.keys(res.measures).length > 0 && <p>Measurements: {Object.entries(res.measures).map(([k, v]) => `${k} = ${v}`).join(" · ")}</p>}
            </>
          )}
          {def && (
            <details>
              <summary>Profile definition</summary>
              <p className="small">{def.description}</p>
              <ul className="small">{def.concepts.map((c: any) => <li key={c.name}><b>{c.name}</b> ({c.weight > 0 ? "+" : ""}{c.weight}): {c.terms.slice(0, 12).join(", ")}{c.terms.length > 12 ? "…" : ""}</li>)}</ul>
            </details>
          )}
        </Card>
      </div>
    </div>
  );
}
