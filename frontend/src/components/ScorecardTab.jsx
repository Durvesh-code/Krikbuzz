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
      className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-neutral-300 bg-neutral-100 font-mono-num text-[10px] font-semibold text-neutral-900"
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
      className="overflow-hidden rounded-2xl border border-neutral-200 bg-white text-neutral-950"
    >
      {/* Monochrome team innings switcher */}
      <div className="border-b border-neutral-200 px-4 pt-3">
        <div role="tablist" aria-label="Innings selector" className="flex gap-6">
          {inningsList.map((inn) => {
            const isSelected = inn.innings === card.innings;
            return (
              <button
                key={inn.innings}
                role="tab"
                type="button"
                aria-selected={isSelected}
                onClick={() => setSelectedInn(inn.innings)}
                className={`border-b-2 pb-2.5 transition focus:outline-none focus:ring-2 focus:ring-neutral-900 ${
                  isSelected
                    ? "border-neutral-950 text-neutral-950"
                    : "border-transparent text-neutral-500 hover:text-neutral-900"
                }`}
              >
                <span className="font-display text-lg font-bold tracking-wide uppercase">
                  {inn.shortName}
                </span>
                {inn.started && (
                  <span className="font-mono-num ml-2 text-xs font-medium text-neutral-600">
                    {inn.runs}/{inn.wickets}
                  </span>
                )}
              </button>
            );
          })}
        </div>
      </div>

      {!card.started ? (
        <div className="p-8 text-center">
          <p className="font-display text-xl font-bold text-neutral-950 uppercase">{card.team}</p>
          <p className="mt-1 text-xs text-neutral-500">Yet to bat.</p>
          {card.target && (
            <p className="font-mono-num mt-2 text-xs font-semibold text-neutral-800">
              Target {card.target}
            </p>
          )}
        </div>
      ) : (
        <>
          <div className="px-4 pt-3 pb-2">
            <table className="w-full table-fixed border-collapse text-left">
              <thead>
                <tr className="border-b border-neutral-200 text-[11px] font-medium text-neutral-500">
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
                    <td className="font-mono-num py-2.5 text-right text-[13px] font-bold text-neutral-950">
                      {b.runs}
                    </td>
                    <td className="font-mono-num py-2.5 text-right text-[12px] text-neutral-700">
                      {b.balls}
                    </td>
                    <td className="font-mono-num py-2.5 text-right text-[12px] text-neutral-700">
                      {b.fours}
                    </td>
                    <td className="font-mono-num py-2.5 text-right text-[12px] text-neutral-700">
                      {b.sixes}
                    </td>
                    <td className="font-mono-num py-2.5 text-right text-[12px] text-neutral-700">
                      {b.sr.toFixed(1)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>

            {card.didNotBat.length > 0 && (
              <div className="border-t border-neutral-200 py-3 text-xs leading-relaxed text-neutral-700">
                <span className="font-semibold text-neutral-950">Did not bat: </span>
                {card.didNotBat.join(", ")}
              </div>
            )}

            <div className="flex items-center justify-between border-t border-neutral-200 py-3 text-xs">
              <span className="font-semibold text-neutral-950">Extras</span>
              <span className="font-mono-num text-neutral-800">
                {formatExtras(card.extras)}
              </span>
            </div>

            <div className="flex items-center justify-between border-t border-neutral-200 py-3">
              <span className="font-display text-lg font-bold tracking-wide text-neutral-950 uppercase">
                Total
              </span>
              <span className="font-mono-num text-sm font-bold text-neutral-950">
                {card.runs}/{card.wickets}{" "}
                <span className="font-normal text-neutral-600">
                  ({card.overs})
                </span>
              </span>
            </div>
          </div>

          <div className="border-t-[6px] border-neutral-100 px-4 py-3">
            <h3 className="border-b border-neutral-200 pb-2 text-[11px] font-medium text-neutral-500">
              Fall of wickets
            </h3>
            {card.fallOfWickets.length === 0 ? (
              <p className="pt-2.5 text-xs text-neutral-500">No wickets fallen yet.</p>
            ) : (
              <p className="pt-2.5 text-xs leading-relaxed text-neutral-700">
                {card.fallOfWickets.map((w, idx) => (
                  <span key={`${w.wicket}-${w.batter}`}>
                    <strong className="font-mono-num font-semibold text-neutral-950">
                      {w.runs}/{w.wicket}
                    </strong>{" "}
                    ({w.batter}, <span className="font-mono-num">{w.over}</span> ov)
                    {idx < card.fallOfWickets.length - 1 ? ", " : ""}
                  </span>
                ))}
              </p>
            )}
          </div>

          <div className="border-t-[6px] border-neutral-100 px-4 pt-3 pb-2">
            <table className="w-full table-fixed border-collapse text-left">
              <thead>
                <tr className="border-b border-neutral-200 text-[11px] font-medium text-neutral-500">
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
                    <td className="font-mono-num py-2.5 text-right text-[12px] text-neutral-700">
                      {bw.overs}
                    </td>
                    <td className="font-mono-num py-2.5 text-right text-[12px] text-neutral-700">
                      {bw.maidens}
                    </td>
                    <td className="font-mono-num py-2.5 text-right text-[12px] text-neutral-700">
                      {bw.runs}
                    </td>
                    <td className="font-mono-num py-2.5 text-right text-[13px] font-bold text-neutral-950">
                      {bw.wickets}
                    </td>
                    <td className="font-mono-num py-2.5 text-right text-[12px] text-neutral-700">
                      {bw.econ.toFixed(2)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <footer className="border-t-[6px] border-neutral-100 bg-neutral-50 px-4 py-3 text-[11px] leading-relaxed text-neutral-600">
            <p>
              <span className="font-semibold text-neutral-900">Match:</span>{" "}
              {data.title} (T20 Demo · Match <span className="font-mono-num">#{data.cycle}</span>)
            </p>
            <p>
              <span className="font-semibold text-neutral-900">Run rate:</span>{" "}
              <span className="font-mono-num">{card.runRate.toFixed(2)}</span>
              {card.target ? (
                <>
                  {" "}· Target <span className="font-mono-num font-semibold text-neutral-900">{card.target}</span>
                </>
              ) : null}
            </p>
          </footer>
        </>
      )}
    </section>
  );
}
