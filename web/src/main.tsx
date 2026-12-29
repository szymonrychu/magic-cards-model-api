import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import "./style.css";

const buildId = document.querySelector<HTMLMetaElement>('meta[name="build-id"]')?.content ?? "";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App path={location.pathname} buildId={buildId} />
  </StrictMode>,
);
