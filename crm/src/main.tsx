import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
// Design-system primitives first, so page/feature stylesheets (imported by
// the components below) build on them rather than being overridden by them.
import "./index.css";
import App from "./App";
import { isTelegramLaunch, loadTelegramSdk, startMiniApp } from "./telegram/miniApp";

const rootElement = document.getElementById("root");
if (!rootElement) {
  throw new Error("Root element #root not found");
}
const root = rootElement;

/**
 * Inside Telegram the SDK must be ready before the first render: the theme,
 * language and sign-in all read from it. A regular browser renders at once.
 */
async function start(): Promise<void> {
  const miniApp = isTelegramLaunch() ? await loadTelegramSdk() : null;
  createRoot(root).render(
    <StrictMode>
      <App />
    </StrictMode>
  );
  if (miniApp) startMiniApp(miniApp);
}

void start();
