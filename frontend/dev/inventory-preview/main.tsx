import { createRoot } from "react-dom/client";
import { useState } from "react";
import { InventoryWorkspace } from "../../src/features/inventory/InventoryWorkspace";
import "../../src/styles/tokens.css";
import "./preview.css";

function Preview() {
  const [theme, setTheme] = useState<"light" | "dark">("light");
  const [scenario, setScenario] = useState("populated");
  const [version, setVersion] = useState(0);
  document.documentElement.dataset.theme = theme;
  document.documentElement.classList.toggle("dark", theme === "dark");
  return <div className="preview-shell">
    <header className="preview-header">
      <div><span className="preview-brand">✚ &nbsp; NextCare</span><span className="preview-divider">/</span> Inventory management</div>
      <div className="preview-controls">
        <label>Preview state <select value={scenario} onChange={e => {
          window.dispatchEvent(new CustomEvent("inventory-preview-state", { detail: e.target.value }));
          setScenario(e.target.value); setVersion(v => v + 1);
        }}><option value="populated">Populated</option><option value="loading">Loading</option><option value="empty">Empty</option><option value="error">Error</option></select></label>
        <button type="button" onClick={() => setTheme(theme === "light" ? "dark" : "light")}>{theme === "light" ? "Dark" : "Light"} mode</button>
      </div>
    </header>
    <main><div className="preview-notice">SYNTHETIC PREVIEW · Local fixtures only · No live backend connection</div>
      <h1>Inventory Dashboard</h1>
      <InventoryWorkspace key={version}/>
    </main>
  </div>;
}
createRoot(document.getElementById("root")!).render(<Preview/>);
