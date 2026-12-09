import { HashRouter, Link, Navigate, Route, Routes } from "react-router-dom";
import { Button } from "ui";

import Factory from "@/factory/Factory";
import Github from "@/github/Github";
import Page from "@/kit/templates/Page";
import Measures from "@/measures/Measures";
import { LiveProvider } from "@/live/Live";
import ScopePage from "@/settings/ScopePage";
import SettingsList from "@/settings/SettingsList";
import Shell from "@/shell/Shell";
import { TEXTS } from "@/texts";

/**
 * THE FACTORY'S WEB APP (spec tracerworks-dev#123, #130): served by `serve`
 * under `/app/`, routed by the address's hash (`/app/#/factory`) so that
 * `serve` answers one page whatever the route.
 *
 * Every screen under the same top (`shell/Shell.tsx`) and the same live
 * state (`live/Live.tsx`): the snapshot as the stream `/events` keeps it.
 */
function NotFound() {
  return (
    <Page data-page="not-found" title={TEXTS.notFound.title} description={TEXTS.notFound.description}>
      <Button asChild variant="default">
        <Link to="/settings">{TEXTS.notFound.back}</Link>
      </Button>
    </Page>
  );
}

export default function App() {
  return (
    <HashRouter>
      <LiveProvider>
        <Shell>
          <Routes>
            <Route path="/" element={<Navigate to="/factory" replace />} />
            <Route path="/factory" element={<Factory />} />
            <Route path="/measures" element={<Measures />} />
            <Route path="/github" element={<Github />} />
            <Route path="/settings" element={<SettingsList />} />
            <Route path="/settings/:slug" element={<ScopePage />} />
            <Route path="*" element={<NotFound />} />
          </Routes>
        </Shell>
      </LiveProvider>
    </HashRouter>
  );
}
