export default function TableTab({ leaderboard, loading, currentUserId }) {
  return (
    <section
      aria-label="Leaderboard"
      className="overflow-hidden rounded-2xl border border-white/[0.08] bg-[#111113] lg:rounded-none lg:border-0 lg:bg-transparent"
    >
      <div className="flex items-baseline justify-between border-b border-white/[0.08] px-4 py-3">
        <h2 className="font-display text-lg font-bold tracking-wide text-white uppercase">
          Standings
        </h2>
        <span className="text-xs text-zinc-400">Scored each over</span>
      </div>

      {loading ? (
        <p className="px-4 py-10 text-center text-sm text-zinc-400">Loading standings…</p>
      ) : leaderboard.length === 0 ? (
        <p className="px-4 py-10 text-center text-sm text-zinc-400">
          No scored predictions yet. Pick the next over to enter the table.
        </p>
      ) : (
        <ol className="divide-y divide-white/[0.08]">
          {leaderboard.map((row, idx) => {
            const isMe = currentUserId && row.userId === currentUserId;
            return (
              <li
                key={row.userId}
                className={`flex items-center justify-between px-4 py-3 text-sm ${
                  isMe ? "border-l-2 border-l-white bg-[#18181B]" : "border-l-2 border-l-transparent"
                }`}
              >
                <div className="flex min-w-0 items-center gap-3">
                  <span
                    className={`font-mono-num w-6 text-xs font-bold ${
                      idx === 0 ? "text-[#F59E0B]" : "text-zinc-400"
                    }`}
                  >
                    {idx + 1}
                  </span>
                  <span className="truncate font-medium text-zinc-100">
                    {row.name}
                    {isMe ? <span className="ml-1.5 text-xs text-zinc-400">you</span> : null}
                  </span>
                </div>
                <span
                  className={`font-mono-num text-sm font-bold ${
                    idx === 0 ? "text-[#F59E0B]" : "text-white"
                  }`}
                >
                  {row.points}
                </span>
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}
