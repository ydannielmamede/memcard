import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./app/App";
import "./styles/fonts";
import "./styles/tokens.css";
import "./styles/globals.css";

if (import.meta.env.DEV) {
  void import("./services/framePacing").then((m) => m.installDevFramePacingHelper());
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
