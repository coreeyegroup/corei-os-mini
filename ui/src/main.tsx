import React from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import { WorkstationAccess } from "./AssignedAccounts";
import "./style.css";
createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <WorkstationAccess><App /></WorkstationAccess>
  </React.StrictMode>,
);

import "./themes.css";

import "./workstation.css";
import "./shell.css";
import "./dense.css";
import "./visual.css";
import "./density.css";   // 1.36.0: one type and spacing scale, loaded after the screens
import "./windows.css";   // 1.35.2: one floating-window standard, loaded last
