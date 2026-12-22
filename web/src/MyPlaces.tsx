import { useState, type ReactNode } from "react";
import type { ListName, MyPlace, PlaceName, Venue } from "./api";
import PlacePicker from "./PlacePicker";

interface Props {
  items: MyPlace[];
  error: string | null;
  places: PlaceName[];
  onPut: (venueId: string, list: ListName) => Promise<void>;
  card: (v: Venue) => ReactNode;
}

const LISTS: [ListName, string, string][] = [
  ["want", "Want to try", "Nothing here yet. Press Want to try on a restaurant, or add one above."],
  ["been", "Been", "Nothing here yet. Press Been on a restaurant, or add one above."],
];

/** Your own two lists, one at a time: Want to try first, Been a tap away. Only you see them. */
export default function MyPlaces({ items, error, places, onPut, card }: Props) {
  const [view, setView] = useState<ListName>("want");
  const [picked, setPicked] = useState<PlaceName | null>(null);
  const [added, setAdded] = useState(0); // a fresh, empty search box after each one
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);

  const [, label, empty] = LISTS.find(([list]) => list === view)!;
  const shown = items.filter((p) => p.list === view);

  const add = () => {
    if (!picked) return;
    setBusy(true);
    setFailed(null);
    onPut(picked.id, view)
      .then(() => {
        setPicked(null);
        setAdded((n) => n + 1);
      })
      .catch((e: Error) => setFailed(`Couldn't add it: ${e.message}`))
      .finally(() => setBusy(false));
  };

  return (
    <main className="events">
      <div className="places-head">
        <div className="segmented" role="tablist" aria-label="Your lists">
          {LISTS.map(([list, name]) => {
            const n = items.filter((p) => p.list === list).length;
            return (
              <button
                key={list}
                role="tab"
                aria-selected={view === list}
                className={view === list ? "active" : ""}
                onClick={() => setView(list)}
              >
                {name}
                {n > 0 && <span className="n">{n}</span>}
              </button>
            );
          })}
        </div>
        <div className="add-place">
          <PlacePicker
            key={added}
            places={places}
            value={picked}
            onPick={setPicked}
          />
          <button className="ghost" disabled={!picked || busy} onClick={add}>
            Add to {label}
          </button>
        </div>
      </div>
      {(failed ?? error) && <p className="error">{failed ?? error}</p>}
      {shown.length === 0 && !error && <p className="muted">{empty}</p>}
      <ul className="results">{shown.map((p) => card(p.venue))}</ul>
    </main>
  );
}
