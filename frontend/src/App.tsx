import { useEffect, useState } from "react";
import { Link, NavLink, Route, Routes } from "react-router-dom";
import { useDatasetMeta } from "./components/common";
import { useUser } from "./dashboards/SaveDashboard";
import { Admin } from "./pages/Admin";
import { Analysis } from "./pages/Analysis";
import { Compare } from "./pages/Compare";
import { Dashboards } from "./pages/Dashboards";
import { Data } from "./pages/Data";
import { Explore } from "./pages/Explore";
import { Home } from "./pages/Home";
import { Login } from "./pages/Login";
import { Regions } from "./pages/Regions";
import { api } from "./services/api";

export function App() {
  const user = useUser();
  const meta = useDatasetMeta();
  const [ready, setReady] = useState(false);
  useEffect(() => { api.restore().finally(() => setReady(true)); }, []);
  return (
    <>
      <a className="skip" href="#main">Skip to content</a>
      <header className="topbar">
        <Link to="/" className="brand">Mandi Price Explorer</Link>
        <nav aria-label="Main">
          <NavLink to="/explore">Explore</NavLink><NavLink to="/compare">Compare</NavLink>
          <NavLink to="/regions">Regions</NavLink><NavLink to="/analysis">Analysis</NavLink>
          <NavLink to="/data">Data &amp; sources</NavLink><NavLink to="/dashboards">My dashboards</NavLink>
          {user?.role === "admin" && <NavLink to="/admin">Admin</NavLink>}
        </nav>
        <div className="account">
          {ready && (user ? <><span className="muted small">{user.email}</span>
            <button className="link" onClick={() => api.logout()}>Sign out</button></> : <Link to="/login">Sign in</Link>)}
        </div>
      </header>
      <main id="main">
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/explore" element={<Explore />} />
          <Route path="/compare" element={<Compare />} />
          <Route path="/regions" element={<Regions />} />
          <Route path="/analysis" element={<Analysis />} />
          <Route path="/data" element={<Data />} />
          <Route path="/dashboards" element={<Dashboards />} />
          <Route path="/login" element={<Login />} />
          <Route path="/admin" element={<Admin />} />
          <Route path="*" element={<div className="page"><h1>Page not found</h1><Link to="/">Go to the start page</Link></div>} />
        </Routes>
      </main>
      <footer className="footer">
        <p>Data: {meta.data?.source ?? "Open Government Data Platform India (data.gov.in), generated through AGMARKNET"} —{" "}
          {meta.data?.licence_url ? <a href={meta.data.licence_url} target="_blank" rel="noreferrer">{meta.data.licence}</a> : "Government Open Data License – India"}.
          Reported wholesale prices, not live or guaranteed trading prices.</p>
        <p><Link to="/data">Methodology, coverage and limitations</Link> · <a href="/api/v1/docs">API</a> ·{" "}
          <a href="https://github.com/nuke100pr/public-data-dashboard/issues" target="_blank" rel="noreferrer">Feedback &amp; issues</a></p>
      </footer>
    </>
  );
}
