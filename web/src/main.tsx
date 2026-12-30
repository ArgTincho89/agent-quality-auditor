import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { setKey } from "./api";
import { App } from "./App";
import "./styles.css";

// scripts/dev.py opens the UI with #key=…; keep it for this tab only and remove it from the address bar.
const linkKey = window.location.hash.match(/^#key=([\w-]+)$/)?.[1];
if (linkKey) {
  setKey(linkKey);
  history.replaceState(null, "", `${window.location.pathname}#/`);
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
