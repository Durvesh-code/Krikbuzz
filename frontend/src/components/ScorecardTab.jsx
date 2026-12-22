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
      className="font-mono-num flex h-7 w-7 shrink-0 items-center justify-center rounded-full border border-white/[0.1] bg-[#18181B] text-[10px] font-semibold text-zinc-200 sm:h-8 sm:w-8"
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
      <section className="rounded-2xl border border-white/[0.08] bg-[#111113] p-8 text-center text-sm text-[#A1A1AA]">
        Loading scorecard…
      </section>
    );
  }

  if (error && !data) {
    return (
      <section
        role="alert"
        className="rounded-2xl border border-[#E11D48]/35 bg-[#111113] p-6 text-center text-sm text-rose-200"
      >
        {error}
      </section>
    );
  }

  const inningsList = data?.innings || [];
  const activeIdx = selectedInn === 2 ? 1 : 0;
  const card = inningsList[activeIdx] || inningsList[0];

  if (!card) {
    return (
      <section className="rounded-2xl border border-white/[0.08] bg-[#111113] p-6 text-center text-sm text-[#A1A1AA]">
        Scorecard not available yet.
      </section>
    );
  }

  return (
    <section
      aria-label="Full match scorecard"
      className="overflow-hidden rounded-2xl border border-white/[0.08] bg-[#111113] text-zinc-50"
    >
      {/* MUM / BLR underline innings switcher */}
      <div className="border-b border-white/[0.08] px-4 pt-2">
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
                className={`whitespace-nowrap border-b-2 pb-2.5 text-left transition focus:outline-none focus-visible:ring-2 focus-visible:ring-white/40 ${
                  isSelected
                    ? "border-white text-white"
                    : "border-transparent text-[#71717A] hover:text-zinc-300"
                }`}
              >
                <span className="font-display text-lg font-bold tracking-wide uppercase">
                  {inn.shortName}
                </span>
                {inn.started && (
                  <span
                    className={`font-mono-num ml-2 text-xs font-medium ${
                      isSelected ? "text-[#A1A1AA]" : "text-[#71717A]"
                    }`}
                  >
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
          <p className="font-display text-xl font-bold tracking-wide text-white uppercase">
            {card.team}
          </p>
          <p className="mt-1 text-xs text-[#71717A]">Yet to bat.</p>
          {card.target && (
            <p className="font-mono-num mt-2 text-xs font-semibold text-[#F59E0B]">
              Target {card.target}
            </p>
          )}
        </div>
      ) : (
        <>
          {/* Batters table */}
          <div className="overflow-x-auto">
            <table className="w-full table-fixed border-collapse text-left">
              <thead>
                <tr className="border-b border-white/[0.06] bg-[#161619] text-[11px] font-medium tracking-wider text-[#71717A] uppercase">
                  <th className="w-[42%] py-2.5 pl-3 pr-1 sm:pl-4">Batters</th>
                  <th className="w-[10%] whitespace-nowrap py-2.5 text-right">R</th>
                  <th className="w-[10%] whitespace-nowrap py-2.5 text-right">B</th>
                  <th className="w-[9%] whitespace-nowrap py-2.5 text-right">4s</th>
                  <th className="w-[9%] whitespace-nowrap py-2.5 text-right">6s</th>
                  <th className="w-[20%] whitespace-nowrap py-2.5 pl-1 pr-3 text-right sm:pr-4">SR</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/[0.06]">
                {card.batters.map((b) => (
                  <tr key={b.name} className="align-middle">
                    <td className="py-2.5 pl-3 pr-1 sm:pl-4">
                      <div className="flex min-w-0 items-center gap-2 sm:gap-2.5">
                        <Avatar name={b.name} />
                        <div className="min-w-0">
                          <p className="truncate text-[13px] font-semibold text-white">
                            {b.name}
                            {!b.isOut ? (
                              <span className="ml-0.5 text-[#22C55E]">*</span>
                            ) : null}
                          </p>
                          <p
                            className={`truncate text-[11px] ${
                              !b.isOut ? "font-medium text-[#22C55E]" : "text-[#71717A]"
                            }`}
                          >
                            {b.status}
                          </p>
                        </div>
                      </div>
                    </td>
                    <td className="font-mono-num whitespace-nowrap py-2.5 text-right text-[13px] font-bold text-white">
                      {b.runs}
                    </td>
                    <td className="font-mono-num whitespace-nowrap py-2.5 text-right text-[12px] text-[#A1A1AA]">
                      {b.balls}
                    </td>
                    <td className="font-mono-num whitespace-nowrap py-2.5 text-right text-[12px] text-[#A1A1AA]">
                      {b.fours}
                    </td>
                    <td className="font-mono-num whitespace-nowrap py-2.5 text-right text-[12px] text-[#A1A1AA]">
                      {b.sixes}
                    </td>
                    <td className="font-mono-num whitespace-nowrap py-2.5 pl-1 pr-3 text-right text-[12px] text-[#A1A1AA] sm:pr-4">
                      {b.sr.toFixed(1)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {card.didNotBat.length > 0 && (
            <div className="border-t border-white/[0.06] px-3 py-3 text-xs leading-relaxed text-[#71717A] sm:px-4">
              <span className="font-medium text-[#A1A1AA]">Did not bat: </span>
              {card.didNotBat.join(", ")}
            </div>
          )}

          <div className="flex items-center justify-between border-t border-white/[0.06] px-3 py-2.5 text-xs sm:px-4">
            <span className="font-medium text-[#A1A1AA]">Extras</span>
            <span className="font-mono-num text-[#A1A1AA]">
              {formatExtras(card.extras)}
            </span>
          </div>

          {/* Elevated TOTAL strip */}
          <div className="flex items-center justify-between border-y border-white/[0.08] bg-[#18181B] px-3 py-3 sm:px-4">
            <span className="font-display text-lg font-bold tracking-wider text-white uppercase">
              Total
            </span>
            <span className="font-mono-num text-sm font-bold text-white">
              {card.runs}/{card.wickets}{" "}
              <span className="font-normal text-[#A1A1AA]">
                ({card.overs})
              </span>
            </span>
          </div>

          {/* Fall of wickets pills */}
          <div className="px-3 py-3.5 sm:px-4">
            <h3 className="text-[11px] font-medium tracking-wider text-[#71717A] uppercase">
              Fall of wickets
            </h3>
            {card.fallOfWickets.length === 0 ? (
              <p className="mt-2 text-xs text-[#71717A]">No wickets fallen yet.</p>
            ) : (
              <ul className="mt-2.5 flex flex-wrap gap-1.5">
                {card.fallOfWickets.map((w) => (
                  <li
                    key={`${w.wicket}-${w.batter}`}
                    className="inline-flex items-center gap-1.5 rounded-md border border-white/[0.08] bg-[#18181B] px-2 py-1 text-[11px]"
                  >
                    <span className="font-mono-num font-bold text-white">
                      {w.runs}/{w.wicket}
                    </span>
                    <span className="text-[#A1A1AA]">{w.batter}</span>
                    <span className="font-mono-num text-[#71717A]">{w.over}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>

          {/* Bowlers table */}
          <div className="overflow-x-auto border-t border-white/[0.08]">
            <table className="w-full table-fixed border-collapse text-left">
              <thead>
                <tr className="border-b border-white/[0.06] bg-[#161619] text-[11px] font-medium tracking-wider text-[#71717A] uppercase">
                  <th className="w-[42%] py-2.5 pl-3 pr-1 sm:pl-4">Bowlers</th>
                  <th className="w-[11%] whitespace-nowrap py-2.5 text-right">O</th>
                  <th className="w-[9%] whitespace-nowrap py-2.5 text-right">M</th>
                  <th className="w-[10%] whitespace-nowrap py-2.5 text-right">R</th>
                  <th className="w-[9%] whitespace-nowrap py-2.5 text-right">W</th>
                  <th className="w-[19%] whitespace-nowrap py-2.5 pl-1 pr-3 text-right sm:pr-4">Econ</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/[0.06]">
                {card.bowlers.map((bw) => (
                  <tr key={bw.name} className="align-middle">
                    <td className="py-2.5 pl-3 pr-1 sm:pl-4">
                      <div className="flex min-w-0 items-center gap-2 sm:gap-2.5">
                        <Avatar name={bw.name} />
                        <p className="truncate text-[13px] font-medium text-white">
                          {bw.name}
                        </p>
                      </div>
                    </td>
                    <td className="font-mono-num whitespace-nowrap py-2.5 text-right text-[12px] text-[#A1A1AA]">
                      {bw.overs}
                    </td>
                    <td className="font-mono-num whitespace-nowrap py-2.5 text-right text-[12px] text-[#A1A1AA]">
                      {bw.maidens}
                    </td>
                    <td className="font-mono-num whitespace-nowrap py-2.5 text-right text-[12px] text-[#A1A1AA]">
                      {bw.runs}
                    </td>
                    <td className="font-mono-num whitespace-nowrap py-2.5 text-right text-[13px] font-bold text-white">
                      {bw.wickets}
                    </td>
                    <td className="font-mono-num whitespace-nowrap py-2.5 pl-1 pr-3 text-right text-[12px] text-[#A1A1AA] sm:pr-4">
                      {bw.econ.toFixed(2)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {/* Match info footer */}
          <footer className="border-t border-white/[0.06] bg-[#161619] px-3 py-3 text-[11px] leading-relaxed text-[#A1A1AA] sm:px-4">
            <p>
              <span className="font-medium text-zinc-200">Match:</span>{" "}
              {data.title} · T20 Demo · Match{" "}
              <span className="font-mono-num">#{data.cycle}</span>
            </p>
            <p>
              <span className="font-medium text-zinc-200">Run rate:</span>{" "}
              <span className="font-mono-num">{card.runRate.toFixed(2)}</span>
              {card.target ? (
                <>
                  {" "}· Target{" "}
                  <span className="font-mono-num font-semibold text-[#F59E0B]">
                    {card.target}
                  </span>
                </>
              ) : null}
            </p>
          </footer>
        </>
      )}
    </section>
  );
}
