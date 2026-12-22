export default function TableTab({ leaderboard, loading, currentUserId }) {
  return (
    <section aria-label="Leaderboard" className="rounded-2xl border border-slate-800 bg-slate-900 p-4">
      <div className="flex items-center justify-between">
        <h2 className="text-xs font-semibold tracking-wider text-emerald-400 uppercase">
          Live Leaderboard
        </h2>
        <span className="text-[11px] text-slate-400">Updates after each over</span>
      </div>

      {loading ? (
        <p className="py-8 text-center text-sm text-slate-400">Loading standings…</p>
      ) : leaderboard.length === 0 ? (
        <p className="py-8 text-center text-sm text-slate-400">
          No scored predictions yet. Predict the next over to appear here!
        </p>
      ) : (
        <ol className="mt-3 divide-y divide-slate-800">
          {leaderboard.map((row, idx) => {
            const isMe = currentUserId && row.userId === currentUserId;
            return (
              <li
                key={row.userId}
                className={`flex items-center justify-between py-2.5 text-sm ${
                  isMe ? "rounded-lg bg-emerald-500/10 px-2" : ""
                }`}
              >
                <div className="flex min-w-0 items-center gap-3">
                  <span className="w-6 font-mono text-xs font-bold text-slate-400">
                    #{idx + 1}
                  </span>
                  <span className="truncate font-medium text-slate-100">
                    {row.name}
                    {isMe ? " (you)" : ""}
                  </span>
                </div>
                <span className="font-mono text-sm font-bold tabular-nums text-emerald-300">
                  {row.points} pts
                </span>
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}
