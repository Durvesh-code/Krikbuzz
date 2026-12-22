import { useEffect, useRef, useState } from "react";
import { apiRequest } from "../api.js";

function initials(name) {
  const parts = String(name || "")
    .replace(/[^a-zA-Z\s]/g, "")
    .trim()
    .split(/\s+/)
    .filter(Boolean);
  if (parts.length === 0) return "?";
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return `${parts[0][0]}${parts[parts.length - 1][0]}`.toUpperCase();
}

function formatExtras(extras) {
  if (!extras) return "0";
  const parts = [];
  if (extras.bye) parts.push(`${extras.bye}b`);
  if (extras.legBye) parts.push(`${extras.legBye}lb`);
  if (extras.wide) parts.push(`${extras.wide}wd`);
  if (extras.noBall) parts.push(`${extras.noBall}nb`);
  if (parts.length === 0) return String(extras.total || 0);
  return `${extras.total} (${parts.join(", ")})`;
}

function Avatar({ name }) {
  return (
    <span
      aria-hidden="true"
      className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-neutral-300 bg-neutral-100 text-[11px] font-semibold text-neutral-800"
    >
      {initials(name)}
    </span>
  );
}

export default function ScorecardTab({ matchId, lastSeq }) {
  const [data, setData] = useState(null);
  const [selectedInn, setSelectedInn] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const lastCycleRef = useRef(null);

  useEffect(() => {
    let active = true;
    apiRequest(`/api/matches/${matchId}/scorecard`)
      .then((res) => {
        if (!active) return;
        setData(res);
        if (lastCycleRef.current !== res.cycle) {
          lastCycleRef.current = res.cycle;
          setSelectedInn(res.activeInnings);
        }
        setError("");
      })
      .catch((err) => {
        if (active) setError(err.message || "Could not load scorecard.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [matchId, lastSeq]);

  if (loading && !data) {
    return (
      <section className="rounded-2xl border border-neutral-200 bg-white p-8 text-center text-sm text-neutral-600">
        Loading scorecard…
      </section>
    );
  }

  if (error && !data) {
    return (
      <section role="alert" className="rounded-2xl border border-neutral-300 bg-white p-6 text-center text-sm text-neutral-900">
        {error}
      </section>
    );
  }

  const inningsList = data?.innings || [];
  const activeIdx = selectedInn === 2 ? 1 : 0;
  const card = inningsList[activeIdx] || inningsList[0];

  if (!card) {
    return (
      <section className="rounded-2xl border border-neutral-200 bg-white p-6 text-center text-sm text-neutral-600">
        Scorecard not available yet.
      </section>
    );
  }

  return (
    <section
      aria-label="Full match scorecard"
      className="overflow-hidden rounded-2xl border border-neutral-200 bg-white text-neutral-950 shadow-sm"
    >
      {/* Team innings switcher */}
      <div className="border-b border-neutral-200 p-3">
        <div
          role="tablist"
          aria-label="Innings selector"
          className="grid grid-cols-2 gap-1.5 rounded-xl bg-neutral-100 p-1"
        >
          {inningsList.map((inn) => {
            const isSelected = inn.innings === card.innings;
            return (
              <button
                key={inn.innings}
                role="tab"
                type="button"
                aria-selected={isSelected}
                onClick={() => setSelectedInn(inn.innings)}
                className={`rounded-lg px-3 py-2 text-xs font-semibold tracking-wide transition focus:outline-none focus:ring-2 focus:ring-neutral-900 ${
                  isSelected
                    ? "bg-white text-neutral-950 shadow-xs"
                    : "text-neutral-600 hover:text-neutral-950"
                }`}
              >
                {inn.shortName}
                {inn.started ? ` · ${inn.runs}/${inn.wickets}` : ""}
              </button>
            );
          })}
        </div>
      </div>

      {!card.started ? (
        <div className="p-6 text-center">
          <p className="text-sm font-medium text-neutral-800">{card.team}</p>
          <p className="mt-1 text-xs text-neutral-500">Yet to bat.</p>
          {card.target && (
            <p className="mt-2 text-xs font-medium text-neutral-700">
              Target: {card.target}
            </p>
          )}
        </div>
      ) : (
        <>
          {/* Batters table */}
          <div className="px-3.5 pt-3 pb-2">
            <table className="w-full table-fixed border-collapse text-left">
              <thead>
                <tr className="border-b border-neutral-200 text-[11px] font-medium tracking-wider text-neutral-500 uppercase">
                  <th className="w-[46%] pb-2 font-medium">Batters</th>
                  <th className="w-[10%] pb-2 text-right font-medium">R</th>
                  <th className="w-[10%] pb-2 text-right font-medium">B</th>
                  <th className="w-[9%] pb-2 text-right font-medium">4s</th>
                  <th className="w-[9%] pb-2 text-right font-medium">6s</th>
                  <th className="w-[16%] pb-2 text-right font-medium">SR</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-neutral-200">
                {card.batters.map((b) => (
                  <tr key={b.name} className="align-middle">
                    <td className="py-2.5 pr-2">
                      <div className="flex items-center gap-2.5">
                        <Avatar name={b.name} />
                        <div className="min-w-0">
                          <p className="truncate text-[13px] font-semibold text-neutral-950">
                            {b.name}
                            {!b.isOut ? "*" : ""}
                          </p>
                          <p className="truncate text-[11px] text-neutral-500">
                            {b.status}
                          </p>
                        </div>
                      </div>
                    </td>
                    <td className="py-2.5 text-right text-[13px] font-bold tabular-nums text-neutral-950">
                      {b.runs}
                    </td>
                    <td className="py-2.5 text-right text-[13px] tabular-nums text-neutral-700">
                      {b.balls}
                    </td>
                    <td className="py-2.5 text-right text-[13px] tabular-nums text-neutral-700">
                      {b.fours}
                    </td>
                    <td className="py-2.5 text-right text-[13px] tabular-nums text-neutral-700">
                      {b.sixes}
                    </td>
                    <td className="py-2.5 text-right text-[13px] tabular-nums text-neutral-700">
                      {b.sr.toFixed(2)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>

            {card.didNotBat.length > 0 && (
              <div className="border-t border-neutral-200 py-3 text-xs leading-relaxed text-neutral-700">
                <span className="font-medium text-neutral-950">Did not bat: </span>
                {card.didNotBat.join(", ")}
              </div>
            )}

            <div className="flex items-center justify-between border-t border-neutral-200 py-3 text-xs">
              <span className="font-semibold text-neutral-950">Extras</span>
              <span className="tabular-nums text-neutral-800">
                {formatExtras(card.extras)}
              </span>
            </div>

            <div className="flex items-center justify-between border-t border-neutral-200 py-3 text-sm">
              <span className="font-bold tracking-wide text-neutral-950 uppercase">
                Total
              </span>
              <span className="font-bold tabular-nums text-neutral-950">
                {card.runs}/{card.wickets}{" "}
                <span className="font-normal text-neutral-600">
                  ({card.overs})
                </span>
              </span>
            </div>
          </div>

          {/* Fall of wickets */}
          <div className="border-t-[6px] border-neutral-100 px-3.5 py-3">
            <h3 className="border-b border-neutral-200 pb-2 text-[11px] font-medium tracking-wider text-neutral-500 uppercase">
              Fall of Wickets
            </h3>
            {card.fallOfWickets.length === 0 ? (
              <p className="pt-2.5 text-xs text-neutral-500">No wickets fallen yet.</p>
            ) : (
              <p className="pt-2.5 text-xs leading-relaxed text-neutral-700">
                {card.fallOfWickets.map((w, idx) => (
                  <span key={`${w.wicket}-${w.batter}`}>
                    <strong className="font-semibold text-neutral-950 tabular-nums">
                      {w.runs}/{w.wicket}
                    </strong>{" "}
                    ({w.batter}, {w.over} ov)
                    {idx < card.fallOfWickets.length - 1 ? ", " : ""}
                  </span>
                ))}
              </p>
            )}
          </div>

          {/* Bowlers table */}
          <div className="border-t-[6px] border-neutral-100 px-3.5 pt-3 pb-2">
            <table className="w-full table-fixed border-collapse text-left">
              <thead>
                <tr className="border-b border-neutral-200 text-[11px] font-medium tracking-wider text-neutral-500 uppercase">
                  <th className="w-[46%] pb-2 font-medium">Bowlers</th>
                  <th className="w-[10%] pb-2 text-right font-medium">O</th>
                  <th className="w-[10%] pb-2 text-right font-medium">M</th>
                  <th className="w-[10%] pb-2 text-right font-medium">R</th>
                  <th className="w-[8%] pb-2 text-right font-medium">W</th>
                  <th className="w-[16%] pb-2 text-right font-medium">Econ</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-neutral-200">
                {card.bowlers.map((bw) => (
                  <tr key={bw.name} className="align-middle">
                    <td className="py-2.5 pr-2">
                      <div className="flex items-center gap-2.5">
                        <Avatar name={bw.name} />
                        <p className="truncate text-[13px] font-medium text-neutral-950">
                          {bw.name}
                        </p>
                      </div>
                    </td>
                    <td className="py-2.5 text-right text-[13px] tabular-nums text-neutral-700">
                      {bw.overs}
                    </td>
                    <td className="py-2.5 text-right text-[13px] tabular-nums text-neutral-700">
                      {bw.maidens}
                    </td>
                    <td className="py-2.5 text-right text-[13px] tabular-nums text-neutral-700">
                      {bw.runs}
                    </td>
                    <td className="py-2.5 text-right text-[13px] font-bold tabular-nums text-neutral-950">
                      {bw.wickets}
                    </td>
                    <td className="py-2.5 text-right text-[13px] tabular-nums text-neutral-700">
                      {bw.econ.toFixed(2)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {/* Match info footer */}
          <footer className="border-t-[6px] border-neutral-100 bg-neutral-50 px-3.5 py-3 text-[11px] leading-relaxed text-neutral-600">
            <p>
              <span className="font-medium text-neutral-900">Match :</span>{" "}
              {data.title} (T20 Demo · Match #{data.cycle})
            </p>
            <p>
              <span className="font-medium text-neutral-900">Run Rate :</span>{" "}
              {card.runRate.toFixed(2)}
              {card.target ? ` · Target: ${card.target}` : ""}
            </p>
          </footer>
        </>
      )}
    </section>
  );
}
