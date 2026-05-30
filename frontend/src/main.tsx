import React from "react";
import ReactDOM from "react-dom/client";

// Display serif for the empty-state greeting + headlines (claude.ai-style editorial
// accent). Body/UI text stays on the system Segoe UI/Geneva stack.
import "@fontsource/newsreader/400.css";
import "@fontsource/newsreader/500.css";
import "@fontsource/newsreader/600.css";

import App from "./App";
import "./styles.css";

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
