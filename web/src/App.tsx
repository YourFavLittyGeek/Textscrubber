import { useEffect, useState } from "react";
import { ApiError, get, startSession } from "./api";
import { ErrorBox, useHashRoute } from "./ui";
import Projects from "./pages/Projects";
import ImportPage from "./pages/Import";
import Cohort from "./pages/Cohort";
import Patient from "./pages/Patient";
import Corrections from "./pages/Corrections";
import Research from "./pages/Research";
import Exports from "./pages/Exports";
import TestProfile from "./pages/TestProfile";
import Settings from "./pages/Settings";

export interface ProjectSummary {
  open: boolean;
  id?: string;
  name?: string;
  reports?: number;
  patients?: number;
  profile?: string | null;
  sources?: any[];
  runs?: any[];
  corrections?: number;
  audit?: any[];
  run_summary?: string[];
  opened_from_format?: number | null;
  validation?: boolean;
}

const NAV: [string, string][] = [
  ["projects", "Projects"],
  ["import", "Import & Process"],
  ["cohort", "Explore Cohort"],
  ["corrections", "Corrections"],
  ["research", "Research & Validation"],
  ["exports", "Export & Reports"],
  ["test", "Test a Profile"],
  ["settings", "Settings & Diagnostics"],
];

export default function App() {
  const [route, go] = useHashRoute();
  const [ready, setReady] = useState<"loading" | "ok" | "nosession">("loading");
  const [error, setError] = useState<unknown>(null);
  const [project, setProject] = useState<ProjectSummary>({ open: false });
  const [version, setVersion] = useState("");

  useEffect(() => {
    startSession(location.hash)
      .then((st) => {
        setProject(st.project);
        setVersion(st.version);
        setReady("ok");
      })
      .catch((e) => {
        if (e instanceof ApiError && e.status === 401) setReady("nosession");
        else {
          setError(e);
          setReady("nosession");
        }
      });
  }, []);

  const refresh = async () => setProject(await get<ProjectSummary>("/api/project"));

  if (ready === "loading") return <div className="center">Starting Accio Web…</div>;
  if (ready === "nosession")
    return (
      <div className="center narrow">
        <h1>Accio Web</h1>
        <p>This browser tab is not signed in to the running Accio Web session.</p>
        <p>
          Use <b>Open in browser</b> in the Accio Web window. Each sign-in link works once, so a copied or old link
          does not work.
        </p>
        <ErrorBox error={error} />
      </div>
    );

  const page = route[0];
  const props = { project, refresh, go };
  return (
    <div className="layout">
      <nav className="side" aria-label="Main">
        <div className="brand">
          <span className="logo">A</span> Accio <small>Web</small>
        </div>
        {NAV.map(([k, label]) => (
          <a key={k} href={`#/${k}`} className={page === k || (k === "cohort" && page === "patient") ? "active" : ""}>
            {label}
          </a>
        ))}
        <div className="side-foot">
          <div>Accio {version}</div>
          <div className="local">● Local only · 127.0.0.1</div>
        </div>
      </nav>
      <main>
        <header className="top">
          <div>
            {project.open ? (
              <>
                <b>{project.name}</b>{" "}
                <span className="muted">
                  {project.reports ?? 0} reports · {project.patients ?? 0} patients
                  {project.profile ? ` · profile “${project.profile}”` : ""}
                </span>
              </>
            ) : (
              <span className="muted">No project open</span>
            )}
          </div>
          <div className="muted small">Results are Accio's automated output; not a clinical diagnosis.</div>
        </header>
        <div className="content">
          {page === "projects" && <Projects {...props} />}
          {page === "import" && <ImportPage {...props} />}
          {page === "cohort" && <Cohort {...props} />}
          {page === "patient" && <Patient {...props} patientKey={route[1] || ""} />}
          {page === "corrections" && <Corrections {...props} />}
          {page === "research" && <Research {...props} />}
          {page === "exports" && <Exports {...props} />}
          {page === "test" && <TestProfile />}
          {page === "settings" && <Settings />}
          {!NAV.some(([k]) => k === page) && page !== "patient" && <p>Unknown page.</p>}
        </div>
      </main>
    </div>
  );
}

export interface PageProps {
  project: ProjectSummary;
  refresh: () => Promise<void>;
  go: (to: string) => void;
}
