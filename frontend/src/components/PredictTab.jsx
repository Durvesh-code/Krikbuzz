import { useEffect, useState } from "react";
import { apiRequest } from "../api.js";

const BUCKETS = [
  { id: "0-5", label: "0–5", hint: "Tight" },
  { id: "6-10", label: "6–10", hint: "Par" },
  { id: "11+", label: "11+", hint: "Big" },
];

export default function PredictTab({ matchId, nextOver, auth, onRequireAuth, onUnauthorized }) {
  const [mine, setMine] = useState([]);
  const [busyBucket, setBusyBucket] = useState("");
  const [feedback, setFeedback] = useState(null);

  useEffect(() => {
    if (!auth?.token) {
      setMine([]);
      return;
    }
    let active = true;
    apiRequest(`/api/matches/${matchId}/predictions/mine`, { token: auth.token })
      .then((data) => {
        if (active) setMine(data.predictions || []);
      })
      .catch(() => {
        // Keep existing picks intact on transient failures.
      });
    return () => {
      active = false;
    };
  }, [matchId, auth?.token, nextOver?.innings, nextOver?.over]);

  async function submitBucket(bucket) {
    if (!auth?.token) {
      onRequireAuth();
      return;
    }
    if (!nextOver) return;
    setBusyBucket(bucket);
    setFeedback(null);
    try {
      const data = await apiRequest(`/api/matches/${matchId}/predictions`, {
        method: "POST",
        token: auth.token,
        body: { innings: nextOver.innings, over: nextOver.over, bucket },
      });
      setMine((prev) => [data.prediction, ...prev].slice(0, 20));
      setFeedback({
        type: "ok",
        text: `Locked ${bucket} runs for Inn ${nextOver.innings}, Over ${nextOver.over}.`,
      });
    } catch (err) {
      if (err.status === 401 && onUnauthorized) {
        onUnauthorized();
        return;
      }
      setFeedback({ type: "err", text: err.message || "Prediction rejected." });
    } finally {
      setBusyBucket("");
    }
  }

  return (
    <section
      aria-label="Predict next over runs"
      className="overflow-hidden rounded-2xl border border-white/[0.08] bg-[#111113] lg:rounded-none lg:border-0 lg:bg-transparent"
    >
      <div className="p-4">
        <div className="flex items-baseline justify-between gap-2">
          <h2 className="font-display text-lg font-bold tracking-wide text-white uppercase">
            Over Prediction
          </h2>
          {nextOver && (
            <span className="font-mono-num text-xs font-medium text-zinc-400">
              INN {nextOver.innings} · OV {nextOver.over}
            </span>
          )}
        </div>
        <p className="mt-1 text-xs leading-relaxed text-zinc-400">
          Pick the next over total before its first delivery.{" "}
          <span className="font-mono-num text-zinc-200">10</span> pts exact,{" "}
          <span className="font-mono-num text-zinc-200">3</span> pts adjacent.
        </p>

        <div className="mt-4 grid grid-cols-3 gap-2">
          {BUCKETS.map((b) => (
            <button
              key={b.id}
              type="button"
              disabled={Boolean(busyBucket) || !nextOver}
              onClick={() => submitBucket(b.id)}
              className="min-h-[60px] rounded-xl border border-white/[0.08] bg-[#18181B] px-2 py-3 text-center transition hover:border-white/30 hover:bg-white hover:text-[#09090B] focus:outline-none focus:ring-2 focus:ring-white/40 disabled:opacity-45 group"
            >
              <span className="font-mono-num block text-base font-bold text-white group-hover:text-[#09090B]">
                {b.label}
              </span>
              <span className="mt-0.5 block text-[11px] text-zinc-400 group-hover:text-zinc-700">
                {b.hint}
              </span>
            </button>
          ))}
        </div>

        {!auth && (
          <p className="mt-3 text-center text-xs text-zinc-400">
            <button
              type="button"
              onClick={onRequireAuth}
              className="font-semibold text-white underline underline-offset-4 hover:text-zinc-200 focus:outline-none focus:ring-2 focus:ring-white/40"
            >
              Sign in
            </button>{" "}
            to lock in predictions.
          </p>
        )}

        {feedback && (
          <p
            role={feedback.type === "err" ? "alert" : "status"}
            className={`mt-3 rounded-lg border px-3 py-2 text-xs ${
              feedback.type === "ok"
                ? "border-[#F59E0B]/35 bg-[#F59E0B]/10 text-amber-200"
                : "border-[#E11D48]/35 bg-[#E11D48]/10 text-rose-200"
            }`}
          >
            {feedback.text}
          </p>
        )}
      </div>

      {auth && (
        <div className="border-t border-white/[0.08]">
          <div className="px-4 py-2.5">
            <h3 className="text-xs font-medium text-zinc-400">Recent picks</h3>
          </div>
          {mine.length === 0 ? (
            <p className="px-4 pb-4 text-xs text-zinc-400">No predictions submitted yet.</p>
          ) : (
            <ul className="divide-y divide-white/[0.08]">
              {mine.map((p) => (
                <li key={p.id} className="flex items-center justify-between px-4 py-2.5 text-sm">
                  <span className="flex items-center gap-2 text-zinc-200">
                    <span className="font-mono-num text-xs text-zinc-400">
                      I{p.innings}·O{p.over}
                    </span>
                    <span className="font-mono-num rounded bg-[#18181B] px-1.5 py-0.5 text-xs font-semibold text-white">
                      {p.bucket}
                    </span>
                  </span>
                  <span
                    className={`font-mono-num text-xs font-semibold ${
                      p.points === 10
                        ? "text-[#F59E0B]"
                        : p.points === 3
                        ? "text-zinc-200"
                        : "text-zinc-400"
                    }`}
                  >
                    {p.points === null ? "Pending" : `${p.points} pts`}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </section>
  );
}
