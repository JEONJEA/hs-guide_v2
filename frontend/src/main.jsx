import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App.jsx";
import Documents from "./Documents.jsx";
import "./styles.css";

createRoot(document.getElementById("root")).render(
  <StrictMode>
    {window.location.pathname === "/documents" ? <Documents /> : <App />}
  </StrictMode>,
);
