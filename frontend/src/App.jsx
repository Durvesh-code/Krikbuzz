import { useCallback, useEffect, useRef, useState } from "react";
import {
  apiRequest,
  getWsUrl,
  loadAuth,
  loadCachedScore,
  saveAuth,
  saveCachedScore,
} from "./api.js";
import AskTab from "./components/AskTab.jsx";
import AuthModal from "./components/AuthModal.jsx";
import ChatTab from "./components/ChatTab.jsx";
import PredictTab from "./components/PredictTab.jsx";
import ScorecardTab from "./components/ScorecardTab.jsx";
import TableTab from "./components/TableTab.jsx";

const MATCH_ID = "demo";
const MAX_FEED_ITEMS = 100;
const MAX_CHAT_ITEMS = 100;
const TABS = [
  { id: "live", label: "Live" },
  { id: "scorecard", label: "Scorecard" },
  { id: "predict", label: "Predict" },
  { id: "table", label: "Table" },
  { id: "chat", label: "Chat" },
  { id: "ask", label: "Ask" },
];

function badgeInfo(ball) {
  if (ball.isWicket) return { text: "W", cls: "bg-rose-500 text-white" };
  if (ball.extraType === "wide") return { text: `${ball.extraRuns}wd`, cls: "bg-amber-500/90 text-slate-950" };
  if (ball.extraType === "no_ball") {
    const total = ball.runs + ball.extraRuns;
    return { text: `${total}nb`, cls: "bg-amber-500/90 text-slate-950" };
  }
  if (ball.extraType === "bye") return { text: `${ball.extraRuns}b`, cls: "bg-sky-500/85 text-slate-950" };
  if (ball.extraType === "leg_bye") return { text: `${ball.extraRuns}lb`, cls: "bg-sky-500/85 text-slate-950" };
  if (ball.runs === 6) return { text: "6", cls: "bg-purple-500 text-white" };
  if (ball.runs === 4) return { text: "4", cls: "bg-emerald-500 text-slate-950" };
  if (ball.runs === 0) return { text: "•", cls: "bg-slate-700 text-slate-200" };
  return { text: String(ball.runs), cls: "bg-slate-600 text-white" };
}

function nextOverFromBall(ball) {
  const isLegal = ball.extraType !== "wide" && ball.extraType !== "no_ball";
  const [ov, bl] = ball.score.overs.split(".").map(Number);
  const legalBalls = ov * 6 + bl;
  const inningsEnded = ball.score.wickets >= 10 || (isLegal && legalBalls >= 120);
  if (inningsEnded) {
    return ball.innings === 1 ? { innings: 2, over: 1 } : { innings: 1, over: 1 };
  }
  return { innings: ball.innings, over: ball.over + 1 };
}

export default function App() {
  const [activeTab, setActiveTab] = useState("live");
  const [auth, setAuth] = useState(() => loadAuth());
  const [showAuthModal, setShowAuthModal] = useState(false);
  const [match, setMatch] = useState(() => loadCachedScore());
  const [balls, setBalls] = useState([]);
  const [chatMessages, setChatMessages] = useState([]);
  const [leaderboard, setLeaderboard] = useState([]);
  const [summary, setSummary] = useState(null);
  const [simBusy, setSimBusy] = useState(false);
  const [boardLoading, setBoardLoading] = useState(true);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [connState, setConnState] = useState("connecting");
  const [offline, setOffline] = useState(() =>
    typeof navigator !== "undefined" ? !navigator.onLine : false
  );
  const [announcement, setAnnouncement] = useState("");

  const lastSeqRef = useRef(0);
  const seenSeqRef = useRef(new Set());
  const retryAttemptRef = useRef(0);
  const wsRef = useRef(null);
  const reconnectTimerRef = useRef(null);
  const unmountedRef = useRef(false);

  const handleAuth = useCallback((nextAuth) => {
    setAuth(nextAuth);
    saveAuth(nextAuth);
  }, []);

  const handleUnauthorized = useCallback(() => {
    setAuth(null);
    saveAuth(null);
    setShowAuthModal(true);
  }, []);

  const handleAdminSimulate = useCallback(async () => {
    if (!auth?.token || auth.user?.role !== "admin" || simBusy) return;
    setSimBusy(true);
    try {
      await apiRequest(`/api/matches/${MATCH_ID}/simulate`, {
        method: "POST",
        token: auth.token,
      });
    } catch (err) {
      if (err.status === 401) handleUnauthorized();
      else setError(err.message || "Could not simulate delivery.");
    } finally {
      setSimBusy(false);
    }
  }, [auth, simBusy, handleUnauthorized]);

  const addChatMessage = useCallback((msg) => {
    setChatMessages((prev) => {
      if (prev.some((m) => m.id === msg.id)) return prev;
      return [...prev, msg].slice(-MAX_CHAT_ITEMS);
    });
  }, []);

  const handleBall = useCallback((ball, isReplay) => {
    if (seenSeqRef.current.has(ball.seq)) return;
    seenSeqRef.current.add(ball.seq);
    if (seenSeqRef.current.size > 400) {
      seenSeqRef.current = new Set(Array.from(seenSeqRef.current).slice(-200));
    }

    if (ball.seq > lastSeqRef.current) {
      lastSeqRef.current = ball.seq;
    }

    setBalls((prev) => {
      const next = [ball, ...prev];
      next.sort((a, b) => b.seq - a.seq);
      return next.slice(0, MAX_FEED_ITEMS);
    });

    setMatch((prev) => {
      const transitionedToInn2 = prev && prev.innings === 1 && ball.innings === 2;
      const updated = {
        id: ball.matchId,
        title: prev?.title || "Mumbai Mavericks vs Bengaluru Blazers",
        teamA: prev?.teamA || "Mumbai Mavericks",
        teamB: prev?.teamB || "Bengaluru Blazers",
        cycle: ball.cycle,
        innings: ball.innings,
        runs: ball.score.runs,
        wickets: ball.score.wickets,
        overs: ball.score.overs,
        runRate: ball.score.runRate,
        target:
          ball.innings === 1
            ? null
            : transitionedToInn2
            ? prev.runs + 1
            : prev?.target ?? null,
        lastSeq: ball.seq,
        nextOver: nextOverFromBall(ball),
      };
      saveCachedScore(updated);
      return updated;
    });

    if (!isReplay) {
      const isLegal = ball.extraType !== "wide" && ball.extraType !== "no_ball";
      if (ball.isWicket) {
        setAnnouncement(`Wicket! ${ball.commentary}. Score ${ball.score.runs} for ${ball.score.wickets}.`);
      } else if (ball.runs === 6 || ball.runs === 4) {
        setAnnouncement(`${ball.runs === 6 ? "Six" : "Four"}! ${ball.batter}. Score ${ball.score.runs} for ${ball.score.wickets}.`);
      } else if (isLegal && ball.ball === 6) {
        setAnnouncement(`End of over ${ball.over}. Score ${ball.score.runs} for ${ball.score.wickets}.`);
      }
    }
  }, []);

  const connectWs = useCallback(
    (initialSince) => {
      if (unmountedRef.current) return;
      if (wsRef.current) {
        try {
          wsRef.current.close();
        } catch {
          // ignore
        }
      }

      const sinceValue = initialSince !== undefined ? initialSince : lastSeqRef.current;
      const ws = new WebSocket(getWsUrl(MATCH_ID, Math.max(0, sinceValue)));
      wsRef.current = ws;
      setConnState((prev) => (prev === "live" ? "reconnecting" : "connecting"));

      ws.onopen = () => {
        if (unmountedRef.current) return;
        retryAttemptRef.current = 0;
        setConnState("live");
        setError("");
      };

      ws.onmessage = (event) => {
        try {
          const msg = JSON.parse(event.data);
          if (msg.type === "ball") {
            handleBall(msg, msg.seq <= sinceValue);
          } else if (msg.type === "chat") {
            addChatMessage(msg);
          } else if (msg.type === "leaderboard" && Array.isArray(msg.leaderboard)) {
            setLeaderboard(msg.leaderboard);
            setBoardLoading(false);
          } else if (msg.type === "summary" && Array.isArray(msg.highlights)) {
            setSummary(msg);
          }
        } catch {
          // ignore malformed frames
        }
      };

      ws.onclose = () => {
        if (unmountedRef.current) return;
        setConnState("reconnecting");
        const exp = Math.min(15000, 1000 * Math.pow(2, retryAttemptRef.current));
        const jitter = Math.floor(Math.random() * 500);
        retryAttemptRef.current += 1;
        reconnectTimerRef.current = window.setTimeout(() => connectWs(), exp + jitter);
      };

      ws.onerror = () => {
        if (unmountedRef.current) return;
        ws.close();
      };
    },
    [handleBall, addChatMessage]
  );

  useEffect(() => {
    unmountedRef.current = false;
    let active = true;

    apiRequest("/api/matches")
      .then((data) => {
        if (!active) return;
        const found = data.matches?.find((m) => m.id === MATCH_ID) || data.matches?.[0];
        if (!found) {
          setError("No live match found.");
          setLoading(false);
          return;
        }
        setMatch(found);
        saveCachedScore(found);
        const startSince = Math.max(0, (found.lastSeq || 0) - 30);
        lastSeqRef.current = startSince;
        setLoading(false);
        connectWs(startSince);
      })
      .catch((err) => {
        if (!active) return;
        setError(err.message || "Unable to reach match server.");
        setLoading(false);
        connectWs(lastSeqRef.current);
      });

    apiRequest(`/api/matches/${MATCH_ID}/chat`)
      .then((data) => {
        if (active && Array.isArray(data.messages)) setChatMessages(data.messages);
      })
      .catch(() => {});

    apiRequest(`/api/matches/${MATCH_ID}/leaderboard`)
      .then((data) => {
        if (active && Array.isArray(data.leaderboard)) setLeaderboard(data.leaderboard);
      })
      .catch(() => {})
      .finally(() => {
        if (active) setBoardLoading(false);
      });

    const onOnline = () => setOffline(false);
    const onOffline = () => setOffline(true);
    window.addEventListener("online", onOnline);
    window.addEventListener("offline", onOffline);

    return () => {
      active = false;
      unmountedRef.current = true;
      window.removeEventListener("online", onOnline);
      window.removeEventListener("offline", onOffline);
      if (reconnectTimerRef.current) clearTimeout(reconnectTimerRef.current);
      if (wsRef.current) wsRef.current.close();
    };
  }, [connectWs]);

  // Keep chase target synced cleanly if a client joins mid-transition to innings 2.
  useEffect(() => {
    if (match?.innings !== 2 || match?.target != null) return;
    let active = true;
    apiRequest("/api/matches")
      .then((data) => {
        const found = data.matches?.find((m) => m.id === MATCH_ID);
        if (active && found?.target != null) {
          setMatch((curr) => (curr && curr.innings === 2 ? { ...curr, target: found.target } : curr));
        }
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [match?.innings, match?.target]);

  const battingTeam = match ? (match.innings === 1 ? match.teamA : match.teamB) : "";
  const latestBall = balls[0] || null;
  const currentOverBalls = latestBall
    ? balls
        .filter(
          (b) =>
            b.cycle === latestBall.cycle &&
            b.innings === latestBall.innings &&
            b.over === latestBall.over
        )
        .sort((a, b) => a.seq - b.seq)
    : [];
  const currentOverRuns = currentOverBalls.reduce(
    (sum, b) => sum + b.runs + b.extraRuns,
    0
  );

  let chaseLine = "";
  if (match && match.innings === 2 && match.target != null) {
    const [ov, bl] = (match.overs || "0.0").split(".").map(Number);
    const ballsLeft = Math.max(0, 120 - (ov * 6 + bl));
    const runsNeeded = Math.max(0, match.target - match.runs);
    if (runsNeeded === 0) {
      chaseLine = `Won by ${Math.max(1, 10 - match.wickets)} wicket(s)`;
    } else if (ballsLeft === 0 || match.wickets >= 10) {
      chaseLine = `Target ${match.target} · Match complete`;
    } else {
      const rrr = ((runsNeeded * 6) / ballsLeft).toFixed(2);
      chaseLine = `Target ${match.target} · Need ${runsNeeded} off ${ballsLeft} · RRR ${rrr}`;
    }
  }

  return (
    <div className="mx-auto flex min-h-screen max-w-lg flex-col bg-slate-950 text-slate-100">
      <div className="sr-only" aria-live="polite" aria-atomic="true">
        {announcement}
      </div>

      {/* Sticky scoreboard */}
      <header className="sticky top-0 z-20 border-b border-slate-800 bg-slate-950/95 px-4 pt-3 pb-2 backdrop-blur">
        <div className="flex items-center justify-between gap-2">
          <div className="min-w-0">
            <h1 className="truncate text-base font-bold tracking-tight text-emerald-400">
              Krikbuzz Live
            </h1>
            <p className="truncate text-xs text-slate-400">
              {match?.title || "Loading match…"}
            </p>
          </div>

          <div className="flex shrink-0 items-center gap-2">
            <span
              className={`inline-flex items-center gap-1.5 rounded-full px-2 py-1 text-[11px] font-semibold ${
                connState === "live"
                  ? "bg-emerald-500/15 text-emerald-300"
                  : connState === "reconnecting"
                  ? "bg-amber-500/20 text-amber-300"
                  : "bg-slate-800 text-slate-300"
              }`}
            >
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  connState === "live"
                    ? "animate-pulse bg-emerald-400"
                    : connState === "reconnecting"
                    ? "bg-amber-400"
                    : "bg-slate-400"
                }`}
                aria-hidden="true"
              />
              {connState === "live"
                ? "LIVE"
                : connState === "reconnecting"
                ? "Retry"
                : "…"}
            </span>

            {auth ? (
              <button
                type="button"
                onClick={() => handleAuth(null)}
                title="Sign out"
                className="rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1 text-[11px] font-semibold text-slate-200 hover:bg-slate-800 focus:outline-none focus:ring-2 focus:ring-emerald-400"
              >
                {auth.user.name.split(" ")[0]} · Out
              </button>
            ) : (
              <button
                type="button"
                onClick={() => setShowAuthModal(true)}
                className="rounded-lg bg-emerald-500 px-2.5 py-1 text-[11px] font-bold text-slate-950 hover:bg-emerald-400 focus:outline-none focus:ring-2 focus:ring-emerald-300"
              >
                Sign in
              </button>
            )}
          </div>
        </div>

        <div className="mt-2.5 rounded-xl border border-slate-800 bg-slate-900 px-3.5 py-2.5">
          <div className="flex items-end justify-between gap-2">
            <div className="min-w-0">
              <p className="truncate text-[11px] font-medium tracking-wide text-slate-400 uppercase">
                {battingTeam || "Innings"} · Inn {match?.innings ?? 1}
                {match?.cycle ? ` · Match #${match.cycle}` : ""}
              </p>
              <p className="mt-0.5 text-3xl font-extrabold tabular-nums tracking-tight text-white">
                {match ? `${match.runs}/${match.wickets}` : "—"}
                <span className="ml-2 text-base font-semibold text-slate-400">
                  ({match?.overs ?? "0.0"})
                </span>
              </p>
            </div>
            <div className="text-right">
              <p className="text-[11px] text-slate-400 uppercase">CRR</p>
              <p className="font-mono text-lg font-bold tabular-nums text-emerald-300">
                {match ? Number(match.runRate).toFixed(2) : "0.00"}
              </p>
            </div>
          </div>

          {(chaseLine || latestBall || auth?.user?.role === "admin") && (
            <div className="mt-2 flex flex-wrap items-center justify-between gap-2 border-t border-slate-800 pt-2 text-[11px]">
              <div className="min-w-0 truncate text-slate-300">
                {chaseLine ? (
                  <span className="font-medium text-emerald-300">{chaseLine}</span>
                ) : latestBall ? (
                  <span>
                    <strong className="text-white">{latestBall.batter}</strong>{" "}
                    <span className="text-slate-500">vs</span>{" "}
                    <span>{latestBall.bowler}</span>
                  </span>
                ) : null}
              </div>
              {auth?.user?.role === "admin" && (
                <button
                  type="button"
                  disabled={simBusy}
                  onClick={handleAdminSimulate}
                  className="shrink-0 rounded-md border border-emerald-500/50 bg-emerald-500/15 px-2 py-0.5 text-[10px] font-bold text-emerald-300 hover:bg-emerald-500/25 focus:outline-none focus:ring-2 focus:ring-emerald-400 disabled:opacity-50"
                >
                  {simBusy ? "Bowling…" : "Admin: Bowl +1"}
                </button>
              )}
            </div>
          )}
        </div>

        <nav role="tablist" aria-label="Match sections" className="mt-2.5 flex gap-1 overflow-x-auto pb-0.5">
          {TABS.map((tab) => {
            const selected = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                role="tab"
                type="button"
                aria-selected={selected}
                onClick={() => setActiveTab(tab.id)}
                className={`flex-1 whitespace-nowrap rounded-lg px-2 py-2 text-[11px] font-semibold transition focus:outline-none focus:ring-2 focus:ring-emerald-400 ${
                  selected
                    ? "bg-emerald-500 text-slate-950"
                    : "bg-slate-900 text-slate-300 hover:bg-slate-800"
                }`}
              >
                {tab.label}
              </button>
            );
          })}
        </nav>
      </header>

      <main className="flex-1 px-4 py-4">
        {offline && (
          <div
            role="status"
            className="mb-3 rounded-xl border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-xs text-amber-200"
          >
            You are offline — showing the last saved scorecard.
          </div>
        )}

        {error && (
          <div
            role="alert"
            className="mb-3 rounded-xl border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-200"
          >
            {error}
          </div>
        )}

        {activeTab === "live" && (
          <section aria-label="Ball by ball feed" className="space-y-2.5">
            {currentOverBalls.length > 0 && (
              <div
                aria-label="Current over deliveries"
                className="flex items-center justify-between gap-2 rounded-xl border border-slate-800 bg-slate-900 px-3 py-2"
              >
                <div className="flex min-w-0 items-center gap-1.5 overflow-x-auto">
                  <span className="shrink-0 text-[11px] font-semibold uppercase tracking-wide text-slate-400">
                    Over {latestBall.over}
                  </span>
                  {currentOverBalls.map((b) => {
                    const info = badgeInfo(b);
                    return (
                      <span
                        key={b.seq}
                        className={`flex h-6 min-w-6 shrink-0 items-center justify-center rounded-full px-1 text-[10px] font-bold ${info.cls}`}
                      >
                        {info.text}
                      </span>
                    );
                  })}
                </div>
                <span className="shrink-0 font-mono text-[11px] font-semibold tabular-nums text-slate-300">
                  {currentOverRuns} runs
                </span>
              </div>
            )}
            {summary && (
              <aside className="rounded-2xl border border-emerald-500/40 bg-emerald-950/25 p-3.5">
                <div className="flex items-center justify-between">
                  <h2 className="text-xs font-semibold tracking-wider text-emerald-300 uppercase">
                    Innings {summary.innings} Highlights
                  </h2>
                  <button
                    type="button"
                    onClick={() => setSummary(null)}
                    aria-label="Dismiss highlights"
                    className="text-xs text-slate-400 hover:text-white focus:outline-none focus:ring-2 focus:ring-emerald-400"
                  >
                    Dismiss
                  </button>
                </div>
                <ul className="mt-2 list-disc space-y-1 pl-4 text-xs text-slate-100">
                  {summary.highlights.map((line, i) => (
                    <li key={i}>{line}</li>
                  ))}
                </ul>
              </aside>
            )}
            {loading && balls.length === 0 ? (
              <p className="py-10 text-center text-sm text-slate-400">
                Loading live deliveries…
              </p>
            ) : balls.length === 0 ? (
              <p className="py-10 text-center text-sm text-slate-400">
                Waiting for the first ball…
              </p>
            ) : (
              balls.map((ball) => {
                const badge = badgeInfo(ball);
                return (
                  <article
                    key={ball.seq}
                    className={`rounded-xl border px-3 py-2.5 ${
                      ball.isWicket
                        ? "border-rose-500/50 bg-rose-950/25"
                        : ball.runs === 6 || ball.runs === 4
                        ? "border-emerald-500/40 bg-emerald-950/20"
                        : "border-slate-800 bg-slate-900/70"
                    }`}
                  >
                    <div className="flex items-start gap-3">
                      <span
                        className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-full text-xs font-extrabold ${badge.cls}`}
                      >
                        {badge.text}
                      </span>
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center justify-between gap-2 text-xs text-slate-400">
                          <span className="font-mono font-semibold text-slate-200">
                            {ball.over - 1}.{ball.ball} · Inn {ball.innings}
                          </span>
                          <span className="font-mono tabular-nums">
                            {ball.score.runs}/{ball.score.wickets} ({ball.score.overs})
                          </span>
                        </div>
                        <p className="mt-1 text-sm leading-snug text-slate-100">
                          {ball.commentary}
                        </p>
                      </div>
                    </div>
                  </article>
                );
              })
            )}
          </section>
        )}

        {activeTab === "scorecard" && (
          <ScorecardTab matchId={MATCH_ID} lastSeq={match?.lastSeq || 0} />
        )}

        {activeTab === "predict" && (
          <PredictTab
            matchId={MATCH_ID}
            nextOver={match?.nextOver}
            auth={auth}
            onRequireAuth={() => setShowAuthModal(true)}
            onUnauthorized={handleUnauthorized}
          />
        )}

        {activeTab === "table" && (
          <TableTab
            leaderboard={leaderboard}
            loading={boardLoading}
            currentUserId={auth?.user?.id}
          />
        )}

        {activeTab === "chat" && (
          <ChatTab
            matchId={MATCH_ID}
            messages={chatMessages}
            auth={auth}
            onRequireAuth={() => setShowAuthModal(true)}
            onUnauthorized={handleUnauthorized}
            onSent={addChatMessage}
          />
        )}

        {activeTab === "ask" && (
          <AskTab
            matchId={MATCH_ID}
            auth={auth}
            onRequireAuth={() => setShowAuthModal(true)}
            onUnauthorized={handleUnauthorized}
          />
        )}
      </main>

      {showAuthModal && (
        <AuthModal onClose={() => setShowAuthModal(false)} onAuth={handleAuth} />
      )}
    </div>
  );
}
