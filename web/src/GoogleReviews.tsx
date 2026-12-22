import { useEffect, useState } from "react";
import type { Venue } from "./api";
import { loadReviews, type Review, type Reviews } from "./ratings";

const LONG = 240; // characters shown before "Read more"

/** What people say about it on Google. Fetched when the panel opens, never stored.
 *  Give it key={venue.id}, so each restaurant starts from "loading". */
export default function GoogleReviews({ venue }: { venue: Venue }) {
  // undefined = loading, null = we couldn't match it to a Google listing with confidence
  const [data, setData] = useState<Reviews | null | undefined>(undefined);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let stale = false;
    loadReviews(venue)
      .then((r) => !stale && setData(r))
      .catch((e: unknown) => {
        console.warn("reviews failed", venue.name, e);
        if (!stale) setFailed(true);
      });
    return () => {
      stale = true;
    };
    // the venue object changes on every refetch; the restaurant is what matters
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [venue.id, attempt]);

  return (
    <section className="reviews">
      <h3>Reviews</h3>
      {failed ? (
        <p className="muted">
          Couldn't load Google reviews.{" "}
          <button className="link" onClick={() => {
              setFailed(false);
              setAttempt((n) => n + 1);
            }}>
            Try again
          </button>
        </p>
      ) : data === undefined ? (
        <p className="muted">Loading reviews…</p>
      ) : data === null ? (
        <p className="muted">We couldn't find this restaurant on Google.</p>
      ) : (
        <>
          {data.rating && (
            <p>
              <span className="stars">★ {data.rating.stars.toFixed(1)}</span>{" "}
              <span className="muted">
                from {data.rating.count.toLocaleString()} reviews
              </span>
            </p>
          )}
          {data.items.length === 0 && (
            <p className="muted">No written reviews yet.</p>
          )}
          <ul>
            {data.items.map((r, i) => (
              <OneReview key={r.url ?? i} r={r} />
            ))}
          </ul>
          {data.url && (
            <p>
              <a href={data.url} target="_blank" rel="noreferrer">
                See all on Google Maps ↗
              </a>
            </p>
          )}
          <p className="muted small">
            From <span translate="no">Google Maps</span>, most relevant first.
            Google removes fake reviews it finds but doesn't verify them.
          </p>
        </>
      )}
    </section>
  );
}

function OneReview({ r }: { r: Review }) {
  const [open, setOpen] = useState(false);
  const long = r.text.length > LONG;
  return (
    <li>
      <div className="by">
        {r.photo && (
          <img src={r.photo} alt="" loading="lazy" referrerPolicy="no-referrer" />
        )}
        <div>
          {r.authorUrl ? (
            <a href={r.authorUrl} target="_blank" rel="noreferrer">
              {r.author}
            </a>
          ) : (
            <strong>{r.author}</strong>
          )}
          <div className="small">
            {r.stars != null && (
              <span className="stars" role="img" aria-label={`${r.stars} out of 5`}>
                {"★".repeat(r.stars)}
                {"☆".repeat(5 - r.stars)}
              </span>
            )}{" "}
            <span className="muted">{r.when}</span>
          </div>
        </div>
      </div>
      {r.text && (
        <p className="text">
          {open || !long ? r.text : `${r.text.slice(0, LONG).trimEnd()}…`}{" "}
          {long && (
            <button className="link" onClick={() => setOpen(!open)}>
              {open ? "Show less" : "Read more"}
            </button>
          )}
        </p>
      )}
    </li>
  );
}
