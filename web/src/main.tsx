import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { config } from "./logic/api";
import { registerWorker } from "./pwa";
import "./style.css";

const buildId = document.querySelector<HTMLMetaElement>('meta[name="build-id"]')?.content ?? "";

const root = createRoot(document.getElementById("root")!);

void config.loadConfig().then(() =>
  root.render(
    <StrictMode>
      <App path={location.pathname} search={location.search} buildId={buildId} />
    </StrictMode>,
  ),
);

registerWorker();
