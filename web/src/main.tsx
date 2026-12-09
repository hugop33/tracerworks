import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import App from "@/App";
import "@/kit/kit.css";
import { oldAddress } from "@/shell/address";

// an address of the page of before (`/#measures`, spec tracerworks-dev#130):
// its screen, on arrival and when typed later
const before = oldAddress(window.location.hash);
if (before) window.history.replaceState(null, "", before);
window.addEventListener("hashchange", () => {
  const to = oldAddress(window.location.hash);
  if (to) window.location.replace(to);
});

// what the app kept before spec tracerworks-dev#169, removed from this browser
localStorage.removeItem("tracerworks.dashboard.lastVisit");

const root = document.getElementById("root");
if (root === null) {
  throw new Error("index.html has no #root — the page cannot mount.");
}

createRoot(root).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
