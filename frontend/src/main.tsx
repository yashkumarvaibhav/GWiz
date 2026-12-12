import React from "react";
import ReactDOM from "react-dom/client";

import App from "./App";
import "./theme/fonts.css";
import "./theme/tokens.css";
import "./styles.css";
import "./components/shell/shell.css";
import "./components/chat/chat.css";
import "./components/panels/panels.css";

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
