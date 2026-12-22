import { useCallback, useEffect, useState } from "react";
import { api, type LinkDecision, type LinkReport } from "./api";

interface Props {
  version: number; // changes when data does
  onChanged: () => void;
}

/** Admin only: booking links people said are broken. */
export default function LinkReports({ version, onChanged }: Props) {
  const [items, setItems] = useState<LinkReport[]>([]);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    api.linkReports().then(
      (xs) => {
        setItems(xs);
        setError(null);
      },
      (e: Error) => setError(e.message),
    );
  }, []);
  useEffect(load, [load, version]);

  return (
    <section className="queue approvals link-reports">
      <h2>Broken links</h2>
      <p className="muted small">
        Open the link and see for yourself. The card warns everyone until you
        decide.
      </p>
      {msg && (
        <p className="notice small" role="status">
          {msg}
        </p>
      )}
      {error && <p className="error">{error}</p>}
      {items.length === 0 && !error && (
        <p className="muted">No broken links reported.</p>
      )}
      <ul className="results">
        {items.map((r) => (
          <Item
            key={r.id}
            r={r}
            onDone={(m) => {
              setMsg(m);
              onChanged();
            }}
          />
        ))}
      </ul>
    </section>
  );
}

function Item({ r, onDone }: { r: LinkReport; onDone: (msg: string) => void }) {
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const decide = (decision: LinkDecision, done: string) => {
    setBusy(true);
    setError(null);
    api
      .resolveLinkReport(r.id, decision)
      .then(() => onDone(done))
      .catch((e: Error) => setError(e.message))
      .finally(() => setBusy(false));
  };

  return (
    <li className="card">
      <div className="card-head">
        <span className="name">{r.venue_name}</span>
        <span className="muted small">{r.city}</span>
      </div>
      {r.reports.map((line) => (
        <p key={line} className="status wait">
          {line}
        </p>
      ))}
      <div className="credit-mark small">
        {r.url && (
          <a href={r.url} target="_blank" rel="noreferrer">
            {r.url.replace(/^https?:\/\//, "")} ↗
          </a>
        )}
        {r.website && (
          <a href={r.website} target="_blank" rel="noreferrer">
            Restaurant's website ↗
          </a>
        )}
      </div>
      <form
        className="actions"
        onSubmit={(e) => {
          e.preventDefault();
          decide(
            { action: "new_link", resy_url: url.trim() },
            `${r.venue_name} has its new link.`,
          );
        }}
      >
        <input
          type="url"
          required
          aria-label={`New Resy link for ${r.venue_name}`}
          placeholder="New link: https://resy.com/cities/…/venues/…"
          pattern="\s*https://resy\.com/.+"
          title="Must start with https://resy.com/"
          value={url}
          onChange={(e) => setUrl(e.target.value)}
        />
        <button className="primary" disabled={busy}>
          Save new link
        </button>
        <button
          type="button"
          className="ghost"
          disabled={busy}
          onClick={() =>
            decide({ action: "works" }, `${r.venue_name}'s link is fine.`)
          }
        >
          Link works
        </button>
        <button
          type="button"
          className="ghost"
          disabled={busy}
          title="Takes it out of search"
          onClick={() =>
            decide(
              { action: "not_on_resy" },
              `${r.venue_name} is out of search.`,
            )
          }
        >
          Not on Resy any more
        </button>
      </form>
      {error && <p className="error small">{error}</p>}
    </li>
  );
}
