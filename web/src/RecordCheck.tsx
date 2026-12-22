import { useState } from "react";
import { api, type Venue } from "./api";
import { FIELD_LABEL, PROVIDER_LABEL } from "./format";

const FIELDS = [
  "release_rule",
  "reservation_provider",
  "resy_credit",
  "party_size",
  "walk_ins",
  "booking_url",
];
const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

interface Props {
  venue: Venue;
  onSaved: () => void;
}

/**
 * A reviewer records what they saw on a page in their own browser. Nothing is fetched by us:
 * the form only stores the value and the URL they looked at, as a "human" claim.
 */
export default function RecordCheck({ venue, onSaved }: Props) {
  const [field, setField] = useState("release_rule");
  const [form, setForm] = useState<Record<string, string>>({
    type: "rolling",
    days_ahead: "",
    time_local: "",
    day_of_month: "1",
    months_ahead: "1",
    n: "1",
    weekday: "0",
    provider: "resy",
    status: "eligible",
    min: "1",
    max: "6",
    accepted: "true",
    url: "",
  });
  const [sourceUrl, setSourceUrl] = useState("");
  const [noteText, setNoteText] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (k: string) => (e: { target: { value: string } }) =>
    setForm({ ...form, [k]: e.target.value });
  const t = form.time_local ? { time_local: form.time_local } : {};

  function value(): Record<string, unknown> {
    switch (field) {
      case "release_rule":
        if (form.type === "rolling")
          return { type: "rolling", days_ahead: Number(form.days_ahead), ...t };
        if (form.type === "monthly")
          return {
            type: "monthly",
            day_of_month: Number(form.day_of_month),
            months_ahead: Number(form.months_ahead),
            ...t,
          };
        return {
          type: "nth_weekday",
          n: Number(form.n),
          weekday: Number(form.weekday),
          months_ahead: Number(form.months_ahead),
          ...t,
        };
      case "reservation_provider":
        return { provider: form.provider };
      case "resy_credit":
        return { status: form.status };
      case "party_size":
        return { min: Number(form.min), max: Number(form.max) };
      case "walk_ins":
        return { accepted: form.accepted === "true" };
      case "booking_url":
        return { url: form.url, provider: form.provider };
      default:
        return {};
    }
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      await api.recordClaim({
        venue_id: venue.id,
        field,
        value: value(),
        source_url: sourceUrl,
        note: noteText || undefined,
      });
      setSourceUrl("");
      setNoteText("");
      onSaved();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  const providerSelect = (
    <select value={form.provider} onChange={set("provider")}>
      {Object.entries(PROVIDER_LABEL).map(([k, label]) => (
        <option key={k} value={k}>
          {label}
        </option>
      ))}
    </select>
  );

  return (
    <form className="record" onSubmit={submit}>
      <div className="row">
        <label>
          Field
          <select value={field} onChange={(e) => setField(e.target.value)}>
            {FIELDS.map((f) => (
              <option key={f} value={f}>
                {FIELD_LABEL[f]}
              </option>
            ))}
          </select>
        </label>
      </div>

      {field === "release_rule" && (
        <div className="row">
          <label>
            Rule
            <select value={form.type} onChange={set("type")}>
              <option value="rolling">Rolling (N days ahead)</option>
              <option value="monthly">Monthly (on a date)</option>
              <option value="nth_weekday">Monthly (Nth weekday)</option>
            </select>
          </label>
          {form.type === "rolling" && (
            <label>
              Days ahead
              <input
                type="number"
                min={0}
                max={400}
                required
                value={form.days_ahead}
                onChange={set("days_ahead")}
              />
            </label>
          )}
          {form.type === "monthly" && (
            <label>
              Day of month
              <input
                type="number"
                min={1}
                max={31}
                value={form.day_of_month}
                onChange={set("day_of_month")}
              />
            </label>
          )}
          {form.type === "nth_weekday" && (
            <>
              <label>
                Nth
                <input
                  type="number"
                  min={1}
                  max={5}
                  value={form.n}
                  onChange={set("n")}
                />
              </label>
              <label>
                Weekday
                <select value={form.weekday} onChange={set("weekday")}>
                  {WEEKDAYS.map((d, i) => (
                    <option key={d} value={i}>
                      {d}
                    </option>
                  ))}
                </select>
              </label>
            </>
          )}
          {form.type !== "rolling" && (
            <label>
              Months ahead
              <input
                type="number"
                min={0}
                max={12}
                value={form.months_ahead}
                onChange={set("months_ahead")}
              />
            </label>
          )}
          <label>
            Local time
            <input
              type="time"
              value={form.time_local}
              onChange={set("time_local")}
            />
          </label>
        </div>
      )}
      {field === "reservation_provider" && (
        <div className="row">
          <label>Platform {providerSelect}</label>
        </div>
      )}
      {field === "resy_credit" && (
        <div className="row">
          <label>
            Status on Resy
            <select value={form.status} onChange={set("status")}>
              <option value="eligible">Eligible</option>
              <option value="not_eligible">Not eligible</option>
              <option value="unknown">Unknown</option>
            </select>
          </label>
        </div>
      )}
      {field === "party_size" && (
        <div className="row">
          <label>
            Min
            <input
              type="number"
              min={1}
              max={100}
              value={form.min}
              onChange={set("min")}
            />
          </label>
          <label>
            Max
            <input
              type="number"
              min={1}
              max={100}
              value={form.max}
              onChange={set("max")}
            />
          </label>
        </div>
      )}
      {field === "walk_ins" && (
        <div className="row">
          <label>
            Walk-ins
            <select value={form.accepted} onChange={set("accepted")}>
              <option value="true">Accepted</option>
              <option value="false">Not accepted</option>
            </select>
          </label>
        </div>
      )}
      {field === "booking_url" && (
        <div className="row">
          <label className="grow">
            Booking URL
            <input
              type="url"
              required
              value={form.url}
              onChange={set("url")}
              placeholder="https://resy.com/cities/…"
            />
          </label>
          <label>Platform {providerSelect}</label>
        </div>
      )}

      <div className="row">
        <label className="grow">
          Page you checked
          <input
            type="url"
            required
            value={sourceUrl}
            onChange={(e) => setSourceUrl(e.target.value)}
            placeholder="https://…"
          />
        </label>
      </div>
      <div className="row">
        <label className="grow">
          Note (optional)
          <input
            value={noteText}
            maxLength={300}
            onChange={(e) => setNoteText(e.target.value)}
          />
        </label>
      </div>
      {error && <p className="error">{error}</p>}
      <button type="submit" disabled={busy}>
        {busy ? "Saving…" : "Record check"}
      </button>
    </form>
  );
}
