import { useCallback, useEffect, useState } from "react";
import { api, type Claim, type Discrepancy, type Venue } from "./api";
import {
  FIELD_LABEL,
  STATUS_COLOR,
  STATUS_LABEL,
  TRUST_NOTE,
  ago,
  describe,
  note,
  windowSummary,
} from "./format";
import type { Status } from "./api";
import GoogleReviews from "./GoogleReviews";
import { ratingsEnabled } from "./ratings";
import RecordCheck from "./RecordCheck";

interface Props {
  venueId: string;
  /** Admins also see the venue's open issues and can record a manual check. */
  isAdmin: boolean;
  onClose: () => void;
  onChanged: () => void;
}

const METHOD_LABEL: Record<string, string> = {
  human: "Manual check",
  llm: "Extracted",
  regex: "Extracted",
  import: "Imported",
};

export default function VenueDetail({
  venueId,
  isAdmin,
  onClose,
  onChanged,
}: Props) {
  const [venue, setVenue] = useState<Venue | null>(null);
  const [claims, setClaims] = useState<Claim[]>([]);
  const [issues, setIssues] = useState<Discrepancy[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [showForm, setShowForm] = useState(false);

  const load = useCallback(async () => {
    try {
      const [v, c, d] = await Promise.all([
        api.venue(venueId),
        isAdmin ? api.claims(venueId) : Promise.resolve([] as Claim[]),
        isAdmin
          ? api.discrepancies({ venue_id: venueId })
          : Promise.resolve({ items: [] as Discrepancy[] }),
      ]);
      setVenue(v);
      setClaims(c);
      setIssues(d.items);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }, [venueId, isAdmin]);

  useEffect(() => {
    setVenue(null);
    setShowForm(false);
    load();
  }, [load]);

  if (error)
    return (
      <aside className="detail">
        <p className="error">{error}</p>
      </aside>
    );
  if (!venue)
    return (
      <aside className="detail">
        <p className="muted">Loading…</p>
      </aside>
    );

  if (!isAdmin) return <Simple venue={venue} onClose={onClose} />;

  const fieldOrder = Object.keys(FIELD_LABEL).filter((f) => venue.fields[f]);

  return (
    <aside className="detail">
      <header>
        <div>
          <h2>{venue.name}</h2>
          <p className="muted">
            {venue.city}
            {venue.country && `, ${venue.country}`}
            {venue.time_zone ? ` · ${venue.time_zone}` : " · no time zone"}
            {venue.geocode_source === "city_centroid" &&
              " · map pin is approximate (city level)"}
          </p>
          {venue.website && (
            <a href={venue.website} target="_blank" rel="noreferrer">
              Venue website ↗
            </a>
          )}
        </div>
        <button className="ghost" onClick={onClose} aria-label="Close">
          ✕
        </button>
      </header>

      {venue.booking_window && (
        <section className="window">
          <h3>Booking window</h3>
          <p className="window-now">
            {windowSummary(venue.booking_window, venue.time_zone).now}
          </p>
          {windowSummary(venue.booking_window, venue.time_zone).next && (
            <p>{windowSummary(venue.booking_window, venue.time_zone).next}</p>
          )}
          <p className={`trust trust-${venue.booking_window.rule_status}`}>
            <span
              className="badge"
              style={{
                background:
                  STATUS_COLOR[venue.booking_window.rule_status as Status],
              }}
            >
              {STATUS_LABEL[venue.booking_window.rule_status as Status]}
            </span>{" "}
            {TRUST_NOTE[venue.booking_window.rule_status as Status]}
          </p>
          <p className="muted small">
            Worked out from the release rule below, in {venue.time_zone}. A date
            inside the window can still be sold out: availability lives on the
            booking site.
          </p>
        </section>
      )}

      <section>
        <h3>Current answer</h3>
        <dl className="fields">
          {fieldOrder.map((f) => {
            const r = venue.fields[f];
            const n = note(r.value);
            return (
              <div key={f}>
                <dt>{FIELD_LABEL[f]}</dt>
                <dd>
                  {f === "booking_url" ? (
                    <a
                      href={String(r.value.url)}
                      target="_blank"
                      rel="noreferrer"
                    >
                      {describe(f, r.value)}
                    </a>
                  ) : (
                    describe(f, r.value)
                  )}
                  {n && <div className="note">“{n}”</div>}
                </dd>
                <span
                  className="badge"
                  style={{ background: STATUS_COLOR[r.status] }}
                >
                  {STATUS_LABEL[r.status]}
                </span>
              </div>
            );
          })}
          {fieldOrder.length === 0 && (
            <p className="muted">Nothing known yet.</p>
          )}
        </dl>
      </section>

      {ratingsEnabled && <GoogleReviews key={venue.id} venue={venue} />}

      {issues.length > 0 && (
        <section>
          <h3>Open issues ({issues.length})</h3>
          <ul className="issues">
            {issues.map((d) => (
              <li key={d.id}>
                <span className={`kind kind-${d.kind}`}>
                  {d.kind.replace("_", " ")}
                </span>
                <span>
                  <strong>{FIELD_LABEL[d.field] ?? d.field}:</strong> {d.detail}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}

      {isAdmin && (
        <section>
          <div className="section-head">
            <h3>Record a manual check</h3>
            <button className="ghost" onClick={() => setShowForm(!showForm)}>
              {showForm ? "Hide" : "Open form"}
            </button>
          </div>
          {showForm && (
            <>
              <p className="muted small">
                Look at the venue's page yourself, then record what it says. A
                manual check outranks imported data and resolves conflicts.
              </p>
              <RecordCheck
                venue={venue}
                onSaved={() => {
                  setShowForm(false);
                  load();
                  onChanged();
                }}
              />
            </>
          )}
        </section>
      )}

      <section>
        <h3>Source trail ({claims.length})</h3>
        <ol className="claims">
          {claims.map((c) => {
            const winning = venue.fields[c.field]?.claim_id === c.id;
            const n = note(c.value);
            return (
              <li
                key={c.id}
                className={
                  c.superseded_by ? "superseded" : winning ? "winning" : ""
                }
              >
                <div className="claim-head">
                  <strong>{FIELD_LABEL[c.field] ?? c.field}</strong>
                  <span>{describe(c.field, c.value)}</span>
                  {winning && <span className="tag">current</span>}
                  {c.superseded_by && (
                    <span className="tag">replaced by newer data</span>
                  )}
                </div>
                <div className="claim-meta">
                  {METHOD_LABEL[c.method] ?? c.method} · confidence{" "}
                  {Math.round(c.confidence * 100)}% · {ago(c.observed_at)} ·{" "}
                  {c.actor}
                  {" · "}
                  <a href={c.source_url} target="_blank" rel="noreferrer">
                    source
                  </a>
                  {c.source_license && ` (${c.source_license})`}
                </div>
                {n && <div className="note">“{n}”</div>}
                {c.evidence && <blockquote>{c.evidence}</blockquote>}
              </li>
            );
          })}
        </ol>
      </section>
    </aside>
  );
}

/** What's useful for picking dinner, in the order it gets asked; no Resy-only "Platform". */
const SIMPLE_FIELDS = ["cuisine", "resy_credit", "party_size", "walk_ins"];

/**
 * The panel for everyone but admins: when you can book, and the facts that decide it.
 * No trust badges, confidence or source trail: those are for checking the data.
 */
function Simple({ venue, onClose }: { venue: Venue; onClose: () => void }) {
  const w = venue.booking_window;
  const summary = w ? windowSummary(w, venue.time_zone) : null;
  const link = venue.fields.booking_url?.value.url as string | undefined;
  const facts = SIMPLE_FIELDS.filter((f) => venue.fields[f]);
  return (
    <aside className="detail simple">
      <header>
        <div>
          <h2>{venue.name}</h2>
          <p className="muted">{venue.city}</p>
          <p className="links">
            {link && (
              <a href={link} target="_blank" rel="noreferrer">
                Resy page ↗
              </a>
            )}
            {venue.website && (
              <a href={venue.website} target="_blank" rel="noreferrer">
                Website ↗
              </a>
            )}
          </p>
        </div>
        <button className="ghost" onClick={onClose} aria-label="Close">
          ✕
        </button>
      </header>

      {summary && (
        <section className="window">
          <h3>When you can book</h3>
          <p className="window-now">{summary.now}</p>
          {summary.next && <p>{summary.next}</p>}
          {w!.rule_status !== "verified" && (
            <p className="muted small">
              Not confirmed yet: check the date on Resy before you plan around
              it.
            </p>
          )}
        </section>
      )}

      {facts.length > 0 && (
        <section>
          <h3>Good to know</h3>
          <dl className="fields simple">
            {facts.map((f) => (
              <div key={f}>
                <dt>
                  {FIELD_LABEL[f] === "Amex Resy credit"
                    ? "Resy Credit"
                    : FIELD_LABEL[f]}
                </dt>
                <dd>{describe(f, venue.fields[f].value)}</dd>
              </div>
            ))}
          </dl>
        </section>
      )}

      {ratingsEnabled && <GoogleReviews key={venue.id} venue={venue} />}
    </aside>
  );
}
