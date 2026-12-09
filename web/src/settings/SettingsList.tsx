import { Box, Server } from "lucide-react";
import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Badge, Card, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "ui";

import type { SettingsJson, Snapshot } from "@/api";
import RowOpen from "@/kit/RowOpen";
import { rowNavigation } from "@/kit/rowNavigation";
import StatusDot from "@/kit/StatusDot";
import ListPage, { NoMatchRow } from "@/kit/templates/ListPage";
import { Toolbar, ToolbarSearch } from "@/kit/templates/Toolbar";
import { useLive } from "@/live/Live";
import { ago } from "@/settings/ago";
import { type Match, searchSettings } from "@/settings/search";
import { MACHINE, settingsTable } from "@/settings/table";
import { TEXTS } from "@/texts";
import { useRead } from "@/useRead";

const COLUMNS = 7;
const T = TEXTS.settings;


/** The picture of a row: a server for the machine, a box for a project. */
function ScopeIcon({ slug }: { readonly slug: string }) {
  const Icon = slug === MACHINE ? Server : Box;
  return (
    <span className="flex size-8 shrink-0 items-center justify-center rounded-md border bg-surface-100 text-foreground-light">
      <Icon size={16} strokeWidth={1.5} aria-hidden />
    </span>
  );
}

const MATCH_COLUMNS = 4;

/** The search's answer (ticket #129, preview k7): each setting found, its path, its value; its row opens its page at its height. */
function Matches({ matches, query }: { readonly matches: readonly Match[]; readonly query: string }) {
  const navigate = useNavigate();
  return (
    <Card>
      <Table id="settings-search-results">
        <TableHeader>
          <TableRow>
            <TableHead>{T.searchColumns.setting}</TableHead>
            <TableHead>{T.searchColumns.where}</TableHead>
            <TableHead>{T.searchColumns.value}</TableHead>
            <TableHead className="w-1">
              <span className="sr-only">{T.columns.open}</span>
            </TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {matches.length === 0 && <NoMatchRow columns={MATCH_COLUMNS}>{T.noMatch(query.trim())}</NoMatchRow>}
          {matches.map((match) => (
            <TableRow
              key={match.id}
              data-match={match.id}
              className="cursor-pointer focus-inset"
              {...rowNavigation(match.to, navigate)}
            >
              <TableCell className="text-foreground">{match.setting.label}</TableCell>
              <TableCell data-cell="where" className="whitespace-nowrap text-foreground-lighter">
                {match.where}
              </TableCell>
              <TableCell data-cell="value" className="font-mono text-xs text-foreground-light">
                {match.value}
              </TableCell>
              <TableCell className="w-1">
                <RowOpen label={T.open(match.where)} />
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </Card>
  );
}

/**
 * `Settings` (spec tracerworks-dev#123, preview k1): the table of the
 * machine and of each project, as an earlier app's console lists its organisations —
 * the whole row opens its page. Its search (ticket #129, preview k7) covers
 * every setting of the machine and of the projects.
 */
export default function SettingsList() {
  const navigate = useNavigate();
  const settings = useRead<SettingsJson>("settings.json");
  // the atelier's one snapshot, as the stream keeps it (spec tracerworks-dev#130): never read twice
  const live = useLive();
  const snapshot = { data: live.raw as Snapshot | null, error: live.failed };
  const [query, setQuery] = useState("");
  const rows = settings.data === null ? [] : settingsTable(settings.data, snapshot.data);
  const matches = useMemo(
    () => (settings.data === null ? [] : searchSettings(settings.data, query)),
    [settings.data, query],
  );
  const searching = query.trim() !== "";
  return (
    <ListPage
      data-page="settings"
      size="large"
      title={T.title}
      description={T.description}
      toolbar={
        <Toolbar>
          <ToolbarSearch
            id="settings-search"
            label={T.search}
            value={query}
            disabled={settings.data === null}
            onChange={setQuery}
          />
        </Toolbar>
      }
    >
      {settings.error !== null && (
        <p role="alert" className="text-sm text-destructive">
          {T.unreadable(settings.error)}
        </p>
      )}
      {snapshot.error !== null && (
        <p role="alert" className="text-sm text-warning">
          {T.snapshotUnreadable(snapshot.error)}
        </p>
      )}
      {searching && <Matches matches={matches} query={query} />}
      {!searching && (
        <Card>
          <Table id="settings-table">
            <TableHeader>
              <TableRow>
                <TableHead>{T.columns.name}</TableHead>
                <TableHead>{T.columns.state}</TableHead>
                <TableHead>{T.columns.inFlight}</TableHead>
                <TableHead>{T.columns.settings}</TableHead>
                <TableHead>{T.columns.changed}</TableHead>
                <TableHead>{T.columns.lastChange}</TableHead>
                <TableHead className="w-1">
                  <span className="sr-only">{T.columns.open}</span>
                </TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {settings.data === null && settings.error === null && <NoMatchRow columns={COLUMNS}>{T.reading}</NoMatchRow>}
              {rows.map((row) => (
                <TableRow key={row.slug} data-scope={row.slug} className="cursor-pointer focus-inset" {...rowNavigation(row.to, navigate)}>
                  <TableCell>
                    <div className="flex items-center gap-3">
                      <ScopeIcon slug={row.slug} />
                      <div className="min-w-0">
                        <p className="text-foreground">{row.name}</p>
                        <p className="text-foreground-lighter">{row.sub}</p>
                      </div>
                    </div>
                  </TableCell>
                  <TableCell data-cell="state" className="whitespace-nowrap">
                    {row.state === null ? (
                      <span className="text-foreground-lighter">{T.unknown}</span>
                    ) : (
                      <StatusDot ok={row.state.ok}>{row.state.said}</StatusDot>
                    )}
                  </TableCell>
                  <TableCell data-cell="in-flight" className="whitespace-nowrap tabular-nums">
                    {row.inFlight ?? <span className="text-foreground-lighter">{T.unknown}</span>}
                  </TableCell>
                  <TableCell data-cell="settings" className="tabular-nums">
                    {row.settings}
                  </TableCell>
                  <TableCell data-cell="changed">
                    {row.changed > 0 ? (
                      <Badge variant="warning" className="text-[11px]">{T.changed(row.changed)}</Badge>
                    ) : (
                      <span className="text-foreground-lighter">{T.none}</span>
                    )}
                  </TableCell>
                  <TableCell data-cell="last-change" className="whitespace-nowrap text-foreground-lighter">
                    {row.lastChange === null ? T.unknown : ago(row.lastChange, Date.now() / 1000)}
                  </TableCell>
                  <TableCell className="w-1">
                    <RowOpen label={T.open(row.name)} />
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </Card>
      )}
    </ListPage>
  );
}
