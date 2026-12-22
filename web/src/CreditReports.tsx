import { useCallback, useEffect, useState } from "react";
import { api, type CreditReport } from "./api";
import { ago } from "./format";

interface Props {
  version: number; // changes when data does
  onChanged: () => void;
}

/** Admin only: what people saw about the Resy Credit, to check before the mark changes. */
export default function CreditReports({ version, onChanged }: Props) {
  const [items, setItems] = useState<CreditReport[]>([]);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null); // the restaurant being saved

  const load = useCallback(() => {
    api.creditReports().then(
      (xs) => {
        setItems(xs);
        setError(null);
      },
      (e: Error) => setError(e.message),
    );
  }, []);
  useEffect(load, [load, version]);

  const decide = (r: CreditReport, eligible: boolean | null, done: string) => {
    setBusy(r.venue_id);
    setError(null);
    api
      .resolveCreditReport(r.venue_id, eligible)
      .then(() => {
        setMsg(done);
        load();
        onChanged();
      })
      .catch((e: Error) => setError(`${r.venue_name}: ${e.message}`))
      .finally(() => setBusy(null));
  };

  return (
    <section className="queue approvals link-reports">
      <h2>Resy Credit</h2>
      <p className="muted small">
        Open the Resy page and look for the Resy Credit badge, then say what you
        saw. The mark on the card changes only when you do.
      </p>
      {msg && (
        <p className="notice small" role="status">
          {msg}
        </p>
      )}
      {error && <p className="error">{error}</p>}
      {items.length === 0 && !error && (
        <p className="muted">Nothing to check.</p>
      )}
      <ul className="results">
        {items.map((r) => (
          <li key={r.venue_id} className="card">
            <div className="card-head">
              <span className="name">{r.venue_name}</span>
              <span className="muted small">
                {r.city} ·{" "}
                {r.current === "eligible"
                  ? "marked Resy Credit"
                  : r.current === "not_eligible"
                    ? "marked no Resy Credit"
                    : "never checked"}
              </span>
            </div>
            {r.answers.map((a) => (
              <p key={a.by + a.at} className="status wait">
                {a.by} {a.eligible ? "saw the badge" : "saw no badge"} ·{" "}
                {ago(a.at)}
              </p>
            ))}
            <div className="actions">
              {r.url && (
                <a
                  className="ghost"
                  href={r.url}
                  target="_blank"
                  rel="noreferrer"
                >
                  Open the Resy page ↗
                </a>
              )}
              <button
                className="primary"
                disabled={busy === r.venue_id}
                onClick={() =>
                  decide(r, true, `${r.venue_name} takes the Resy Credit.`)
                }
              >
                Badge is there
              </button>
              <button
                className="ghost"
                disabled={busy === r.venue_id}
                onClick={() =>
                  decide(r, false, `${r.venue_name} marked as no Resy Credit.`)
                }
              >
                No badge
              </button>
              <button
                className="ghost"
                disabled={busy === r.venue_id}
                title="Closes the reports and leaves the mark as it is"
                onClick={() =>
                  decide(r, null, `${r.venue_name} left as it was.`)
                }
              >
                Dismiss
              </button>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
