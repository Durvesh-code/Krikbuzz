import { useEffect, useState } from "react";
import { apiRequest } from "../api.js";

const BUCKETS = [
  { id: "0-5", label: "0–5 runs", hint: "Tight over" },
  { id: "6-10", label: "6–10 runs", hint: "Par over" },
  { id: "11+", label: "11+ runs", hint: "Big over" },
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
        // Leave existing list intact on transient errors.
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
        text: `Locked in ${bucket} for Inn ${nextOver.innings}, Over ${nextOver.over}.`,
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
    <section aria-label="Predict next over runs" className="space-y-4">
      <div className="rounded-2xl border border-slate-800 bg-slate-900 p-4">
        <p className="text-xs font-semibold tracking-wider text-emerald-400 uppercase">
          Next Over Prediction
        </p>
        <p className="mt-1 text-lg font-bold text-white">
          {nextOver ? `Innings ${nextOver.innings} · Over ${nextOver.over}` : "Waiting for match…"}
        </p>
        <p className="mt-1 text-xs text-slate-400">
          Exact bucket: <strong className="text-slate-200">10 pts</strong> · Adjacent:{" "}
          <strong className="text-slate-200">3 pts</strong> · Locks on the first delivery.
        </p>

        <div className="mt-4 grid grid-cols-3 gap-2">
          {BUCKETS.map((b) => (
            <button
              key={b.id}
              type="button"
              disabled={Boolean(busyBucket) || !nextOver}
              onClick={() => submitBucket(b.id)}
              className="rounded-xl border border-slate-700 bg-slate-950 px-2 py-3 text-center transition hover:border-emerald-400 hover:bg-emerald-500/10 focus:outline-none focus:ring-2 focus:ring-emerald-400 disabled:opacity-50"
            >
              <span className="block text-sm font-bold text-white">{b.label}</span>
              <span className="mt-0.5 block text-[11px] text-slate-400">{b.hint}</span>
            </button>
          ))}
        </div>

        {!auth && (
          <p className="mt-3 text-center text-xs text-slate-400">
            <button
              type="button"
              onClick={onRequireAuth}
              className="font-semibold text-emerald-400 hover:underline focus:outline-none focus:ring-2 focus:ring-emerald-400"
            >
              Sign in
            </button>{" "}
            to lock in predictions.
          </p>
        )}

        {feedback && (
          <p
            role={feedback.type === "err" ? "alert" : "status"}
            className={`mt-3 rounded-lg px-3 py-2 text-xs ${
              feedback.type === "ok"
                ? "bg-emerald-500/15 text-emerald-200"
                : "bg-rose-500/15 text-rose-200"
            }`}
          >
            {feedback.text}
          </p>
        )}
      </div>

      {auth && (
        <div className="rounded-2xl border border-slate-800 bg-slate-900 p-4">
          <h2 className="text-xs font-semibold tracking-wider text-slate-400 uppercase">
            Your Recent Picks
          </h2>
          {mine.length === 0 ? (
            <p className="mt-2 text-xs text-slate-500">No predictions yet.</p>
          ) : (
            <ul className="mt-2 divide-y divide-slate-800 text-sm">
              {mine.map((p) => (
                <li key={p.id} className="flex items-center justify-between py-2">
                  <span className="text-slate-200">
                    Inn {p.innings} · Over {p.over}{" "}
                    <span className="ml-1 rounded bg-slate-800 px-1.5 py-0.5 font-mono text-xs text-emerald-300">
                      {p.bucket}
                    </span>
                  </span>
                  <span className="font-mono text-xs font-semibold text-slate-300">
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
