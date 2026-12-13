import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import { applyMotion } from "./app/motion";
import "./styles.css";

document.documentElement.dataset.theme = localStorage.getItem("utp.theme") ??
  (matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark");

applyMotion();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
