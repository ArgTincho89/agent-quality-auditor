import { useEffect, useState } from "react";
import { getKey, setKey } from "./api";
import { HistoryView } from "./components/HistoryView";
import { KeyGate } from "./components/KeyGate";
import { RunView } from "./components/RunView";
import { UploadView } from "./components/UploadView";

function useHashRoute(): string {
  const [hash, setHash] = useState(() => window.location.hash);
  useEffect(() => {
    const onChange = () => {
      setHash(window.location.hash);
      window.scrollTo({ top: 0 });
    };
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);
  return hash.replace(/^#/, "") || "/";
}

export function App() {
  const route = useHashRoute();
  const [hasKey, setHasKey] = useState(() => Boolean(getKey()));
  const runId = route.match(/^\/runs\/([\w-]+)$/)?.[1];
  const forgetKey = () => {
    setKey(null);
    setHasKey(false);
  };

  return (
    <div className="shell">
      <header className="topbar">
        <a className="wordmark" href="#/">
          <span className="wordmark-mark" aria-hidden="true" />
          <span>
            <strong>AQA</strong>
            <small>Agent Quality Auditor</small>
          </span>
        </a>
        {hasKey && (
          <nav className="nav" aria-label="Secciones">
            <a href="#/" aria-current={route === "/" ? "page" : undefined}>
              Nueva auditoría
            </a>
            <a href="#/runs" aria-current={route.startsWith("/runs") ? "page" : undefined}>
              Historial
            </a>
            <button type="button" className="link-button" onClick={forgetKey}>
              Cambiar clave
            </button>
          </nav>
        )}
      </header>

      <main className="stage">
        {!hasKey ? (
          <KeyGate onSaved={() => setHasKey(true)} />
        ) : runId ? (
          <RunView key={runId} runId={runId} onUnauthorized={forgetKey} />
        ) : route === "/runs" ? (
          <HistoryView onUnauthorized={forgetKey} />
        ) : (
          <UploadView />
        )}
      </main>

      <footer className="footnote">
        AQA no ejecuta el código del agente. Solo envía contenido a un proveedor LLM si lo autorizas en cada
        auditoría. Sin pruebas de comportamiento ejecutadas, el puntaje no certifica cómo se comporta el agente.
      </footer>
    </div>
  );
}
