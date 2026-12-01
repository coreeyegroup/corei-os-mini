import React from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import "./style.css";
createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);

import "./themes.css";

import "./workstation.css";
import "./shell.css";
import "./dense.css";
import "./visual.css";
