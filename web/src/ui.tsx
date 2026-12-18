import { ReactNode, useEffect, useState } from "react";
import { ApiError } from "./api";

export function useHashRoute(): [string[], (to: string) => void] {
  const parse = () => (location.hash.replace(/^#\/?/, "").split("?")[0] || "projects").split("/");
  const [route, setRoute] = useState<string[]>(parse());
  useEffect(() => {
    const on = () => setRoute(parse());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return [route, (to: string) => (location.hash = "#/" + to)];
}

export function Card({ title, children, actions }: { title?: string; children: ReactNode; actions?: ReactNode }) {
  return (
    <section className="card">
      {(title || actions) && (
        <div className="card-head">
          {title && <h2>{title}</h2>}
          <div className="actions">{actions}</div>
        </div>
      )}
      {children}
    </section>
  );
}

export function ErrorBox({ error, onClose }: { error: unknown; onClose?: () => void }) {
  if (!error) return null;
  const e = error as ApiError;
  return (
    <div className="error" role="alert">
      {e.warning && <p className="warn-text">{e.warning}</p>}
      <p>{e.message || String(error)}</p>
      {onClose && (
        <button className="ghost small" onClick={onClose}>
          Dismiss
        </button>
      )}
    </div>
  );
}

export function Note({ children, kind = "info" }: { children: ReactNode; kind?: "info" | "warn" | "ok" }) {
  return <div className={`note ${kind}`}>{children}</div>;
}

export function ClassPill({ c }: { c: string }) {
  return c ? <span className={`pill ${c.toLowerCase()}`}>{c}</span> : <span className="muted">—</span>;
}

/** Run an async action with busy state and error capture. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  async function run<T>(fn: () => Promise<T>): Promise<T | undefined> {
    setBusy(true);
    setError(null);
    try {
      return await fn();
    } catch (e) {
      setError(e);
      return undefined;
    } finally {
      setBusy(false);
    }
  }
  return { busy, error, setError, run };
}

export function Download({ id, name }: { id: string; name: string }) {
  return (
    <a className="button ghost small" href={`/api/artifacts/${encodeURIComponent(id)}`} download={name}>
      Download {name}
    </a>
  );
}

export function fmtTime(t: number | string) {
  const d = typeof t === "number" ? new Date(t * 1000) : new Date(t);
  return isNaN(d.getTime()) ? String(t) : d.toLocaleString();
}

export function Sparkline({ points, width = 220, height = 48 }: { points: [string, number][]; width?: number; height?: number }) {
  if (!points || points.length === 0) return null;
  const vs = points.map((p) => p[1]);
  const lo = Math.min(...vs), hi = Math.max(...vs);
  const span = hi - lo || 1;
  const step = points.length > 1 ? (width - 16) / (points.length - 1) : 0;
  const xy = points.map((p, i) => [8 + i * step, height - 8 - ((p[1] - lo) / span) * (height - 16)]);
  return (
    <svg className="spark" width={width} height={height} role="img" aria-label={`values ${vs.join(", ")}`}>
      <polyline fill="none" strokeWidth="2" points={xy.map((p) => p.join(",")).join(" ")} />
      {xy.map((p, i) => (
        <circle key={i} cx={p[0]} cy={p[1]} r="3">
          <title>{`${points[i][1]} (${points[i][0] || "no date"})`}</title>
        </circle>
      ))}
    </svg>
  );
}
