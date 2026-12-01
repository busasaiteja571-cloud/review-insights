import { useCallback, useEffect, useState } from "react";

const api = async (path) => {
  const r = await fetch(path);
  if (!r.ok) throw new Error(`${r.status} ${r.statusText}`);
  return r.json();
};
const qs = (f) => new URLSearchParams(Object.entries(f).filter(([, v]) => v)).toString();

function SplitBar({ positive, negative, neutral }) {
  const total = positive + negative + neutral || 1;
  return (
    <div className="bar" title={`${positive} positive · ${negative} negative · ${neutral} neutral`}>
      <span className="pos" style={{ width: `${(positive / total) * 100}%` }} />
      <span className="neu" style={{ width: `${(neutral / total) * 100}%` }} />
      <span className="neg" style={{ width: `${(negative / total) * 100}%` }} />
    </div>
  );
}

function Banner({ status, onUpload }) {
  if (!status) return null;
  if (!status.llm_configured)
    return <div className="banner warn">No LLM key configured. Add one in <code>.env</code> (e.g. GEMINI_API_KEY) and restart; themes cannot be found without it.</div>;
  const run = status.run;
  if (!run) return <div className="banner info">No reviews yet. <label className="link">Upload a CSV<input type="file" accept=".csv" hidden onChange={onUpload} /></label> to begin.</div>;
  if (run.status === "running" || run.status === "pending")
    return <div className="banner info">Finding themes… {run.processed}/{run.total} reviews done</div>;
  if (run.status === "failed") return <div className="banner error">Analysis failed: {run.error}</div>;
  if (run.status === "no_key") return <div className="banner warn">{run.error}</div>;
  return null;
}

function WhatChanged({ trend }) {
  if (!trend || trend.months.length < 2) return null;
  const [prev, last] = trend.months.slice(-2);
  const rows = trend.themes.filter((t) => t.change !== 0).slice(0, 4);
  return (
    <section className="card">
      <h2>What changed: {prev} → {last}</h2>
      <p className="muted">Negative mentions per theme vs. last month.</p>
      {rows.length === 0 ? <p className="muted">No change between these months.</p> : (
        <ul className="changes">
          {rows.map((t) => (
            <li key={t.theme}>
              <span>{t.theme}</span>
              <b className={t.change > 0 ? "up" : "down"}>{t.change > 0 ? "▲" : "▼"} {Math.abs(t.change)}</b>
              <span className="muted">{t.previous} → {t.latest}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function ReviewList({ selection, filters }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => {
    if (!selection) return;
    setData(null); setError(null);
    const p = { ...filters, [selection.sub ? "sub_theme_id" : "theme_id"]: selection.id };
    api(`/api/reviews?${qs(p)}`).then(setData).catch((e) => setError(e.message));
  }, [selection, filters]);

  if (!selection) return <div className="empty">Select a theme or sub-theme to read the reviews behind it.</div>;
  if (error) return <div className="banner error">Could not load reviews: {error}</div>;
  if (!data) return <div className="empty">Loading reviews…</div>;
  return (
    <div>
      <h2>{selection.label} <span className="muted">· {data.count} reviews</span></h2>
      {data.results.length === 0 && <div className="empty">No reviews match these filters.</div>}
      {data.results.map((r) => (
        <article key={r.review_id} className="review">
          <div className="meta">{r.date} · {r.city} · {r.platform} · {"★".repeat(r.rating || 0)}</div>
          <p>{r.text}</p>
          <div>{r.labels.map((l, i) => <span key={i} className={`tag ${l.sentiment}`}>{l.sub_theme}</span>)}</div>
        </article>
      ))}
    </div>
  );
}

export default function App() {
  const [status, setStatus] = useState(null);
  const [themes, setThemes] = useState(null);
  const [trend, setTrend] = useState(null);
  const [error, setError] = useState(null);
  const [filters, setFilters] = useState({ city: "", platform: "", month: "", rating: "" });
  const [open, setOpen] = useState(null);
  const [selection, setSelection] = useState(null);

  const load = useCallback(async () => {
    try {
      const s = await api("/api/status");
      setStatus(s);
      const q = qs(filters);
      const [t, tr] = await Promise.all([api(`/api/themes?${q}`), api(`/api/trend?${q}`)]);
      setThemes(t); setTrend(tr); setError(null);
    } catch (e) { setError(e.message); }
  }, [filters]);

  useEffect(() => { load(); }, [load]);
  const running = status?.run && ["pending", "running"].includes(status.run.status);
  useEffect(() => {
    if (!running) return;
    const id = setInterval(load, 3000);
    return () => clearInterval(id);
  }, [running, load]);

  const upload = async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    const fd = new FormData(); fd.append("file", file);
    const r = await fetch("/api/import", { method: "POST", body: fd });
    if (!r.ok) setError((await r.json()).error || "Import failed");
    else load();
  };

  const set = (k) => (e) => setFilters({ ...filters, [k]: e.target.value });
  const f = themes?.filters;

  return (
    <div className="page">
      <header>
        <div>
          <h1>Review Insights</h1>
          <p className="muted">What customers talk about, how they feel, and the reviews behind it.</p>
        </div>
        <label className="btn">Import CSV<input type="file" accept=".csv" hidden onChange={upload} /></label>
      </header>

      <Banner status={status} onUpload={upload} />
      {error && <div className="banner error">Could not reach the API: {error} <button onClick={load}>Retry</button></div>}

      <div className="filters">
        <select value={filters.city} onChange={set("city")}><option value="">All cities</option>{f?.cities.map((c) => <option key={c}>{c}</option>)}</select>
        <select value={filters.platform} onChange={set("platform")}><option value="">All platforms</option>{f?.platforms.map((c) => <option key={c}>{c}</option>)}</select>
        <select value={filters.month} onChange={set("month")}><option value="">All months</option>{f?.months.map((c) => <option key={c}>{c}</option>)}</select>
        <select value={filters.rating} onChange={set("rating")}><option value="">Any rating</option>{[1, 2, 3, 4, 5].map((c) => <option key={c} value={c}>{c}★</option>)}</select>
      </div>

      <div className="grid">
        <div>
          <WhatChanged trend={trend} />
          <section className="card">
            <h2>Themes <span className="legend"><i className="pos" />positive <i className="neg" />negative</span></h2>
            {!themes && !error && <div className="empty">Loading…</div>}
            {themes && themes.themes.length === 0 && <div className="empty">{running ? "Themes will appear as soon as analysis finishes." : "No themes to show for these filters."}</div>}
            {themes?.themes.map((t) => (
              <div key={t.id} className="theme">
                <button className={`row ${selection?.id === t.id && !selection.sub ? "active" : ""}`}
                  onClick={() => { setOpen(open === t.id ? null : t.id); setSelection({ id: t.id, sub: false, label: t.name }); }}>
                  <span className="name">{open === t.id ? "▾" : "▸"} {t.name}</span>
                  <span className="count">{t.count}</span>
                  <SplitBar {...t} />
                  <span className="muted pct">{Math.round((t.negative / ((t.positive + t.negative + t.neutral) || 1)) * 100)}% neg</span>
                </button>
                {open === t.id && t.sub_themes.map((s) => (
                  <button key={s.id} className={`row sub ${selection?.id === s.id && selection.sub ? "active" : ""}`}
                    onClick={() => setSelection({ id: s.id, sub: true, label: `${t.name} › ${s.name}` })}>
                    <span className="name">{s.name}</span>
                    <span className="count">{s.count}</span>
                    <SplitBar {...s} />
                    <span className="muted pct">{Math.round((s.negative / ((s.positive + s.negative + s.neutral) || 1)) * 100)}% neg</span>
                  </button>
                ))}
              </div>
            ))}
          </section>
        </div>
        <section className="card reviews"><ReviewList selection={selection} filters={filters} /></section>
      </div>
    </div>
  );
}
