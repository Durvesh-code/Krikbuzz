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
import {
  IconAsk,
  IconChat,
  IconChevronLeft,
  IconChevronRight,
  IconLive,
  IconPredict,
  IconScorecard,
  IconTable,
} from "./components/Icons.jsx";
import PredictTab from "./components/PredictTab.jsx";
import ScorecardTab from "./components/ScorecardTab.jsx";
import TableTab from "./components/TableTab.jsx";

const MATCH_ID = "demo";
const MAX_FEED_ITEMS = 100;
const MAX_CHAT_ITEMS = 100;

const MOBILE_TABS = [
  { id: "live", label: "Live", Icon: IconLive },
  { id: "scorecard", label: "Card", Icon: IconScorecard },
  { id: "predict", label: "Predict", Icon: IconPredict },
  { id: "table", label: "Table", Icon: IconTable },
  { id: "chat", label: "Chat", Icon: IconChat },
  { id: "ask", label: "Ask", Icon: IconAsk },
];

const LEFT_TABS = [
  { id: "live", label: "Live Feed" },
  { id: "scorecard", label: "Scorecard" },
];

const RIGHT_TABS = [
  { id: "predict", label: "Predict" },
  { id: "chat", label: "Chat" },
  { id: "ask", label: "Ask AI" },
  { id: "table", label: "Leaderboard" },
];

function teamMonogram(name, fallback) {
  if (!name) return fallback;
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length >= 2) return `${parts[0][0]}${parts[1][0]}`.toUpperCase();
  return name.slice(0, 2).toUpperCase();
}

function ballVisual(ball) {
  if (ball.isWicket) {
    return {
      text: "W",
      chip: "bg-[#E11D48] text-white",
      rowAccent: "border-l-[#E11D48] bg-[#E11D48]/[0.04]",
      valueText: "text-[#E11D48]",
    };
  }
  if (ball.extraType === "wide") {
    return {
      text: `${ball.extraRuns}wd`,
      chip: "bg-[#18181B] border border-white/[0.14] text-zinc-200",
      rowAccent: "border-l-transparent",
      valueText: "text-zinc-300",
    };
  }
  if (ball.extraType === "no_ball") {
    return {
      text: `${ball.runs + ball.extraRuns}nb`,
      chip: "bg-[#18181B] border border-white/[0.14] text-zinc-200",
      rowAccent: "border-l-transparent",
      valueText: "text-zinc-300",
    };
  }
  if (ball.extraType === "bye") {
    return {
      text: `${ball.extraRuns}b`,
      chip: "bg-[#18181B] border border-white/[0.1] text-zinc-300",
      rowAccent: "border-l-transparent",
      valueText: "text-zinc-300",
    };
  }
  if (ball.extraType === "leg_bye") {
    return {
      text: `${ball.extraRuns}lb`,
      chip: "bg-[#18181B] border border-white/[0.1] text-zinc-300",
      rowAccent: "border-l-transparent",
      valueText: "text-zinc-300",
    };
  }
  if (ball.runs === 6) {
    return {
      text: "6",
      chip: "bg-[#F59E0B] text-[#09090B]",
      rowAccent: "border-l-[#F59E0B] bg-[#F59E0B]/[0.04]",
      valueText: "text-[#F59E0B]",
    };
  }
  if (ball.runs === 4) {
    return {
      text: "4",
      chip: "bg-[#22C55E] text-[#09090B]",
      rowAccent: "border-l-[#22C55E] bg-[#22C55E]/[0.04]",
      valueText: "text-[#22C55E]",
    };
  }
  if (ball.runs === 0) {
    return {
      text: "•",
      chip: "bg-[#18181B] text-zinc-400 border border-white/[0.08]",
      rowAccent: "border-l-transparent",
      valueText: "text-zinc-400",
    };
  }
  return {
    text: String(ball.runs),
    chip: "bg-[#18181B] text-zinc-100 border border-white/[0.1]",
    rowAccent: "border-l-transparent",
    valueText: "text-zinc-200",
  };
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
  const [desktopLeftTab, setDesktopLeftTab] = useState("live");
  const [desktopRightTab, setDesktopRightTab] = useState("predict");
  const [selectedOverKey, setSelectedOverKey] = useState(null);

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

  const selectMobileTab = useCallback((id) => {
    setActiveTab(id);
    if (id === "live" || id === "scorecard") setDesktopLeftTab(id);
    else setDesktopRightTab(id);
  }, []);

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

  const teamA = match?.teamA || "Mumbai Mavericks";
  const teamB = match?.teamB || "Bengaluru Blazers";
  const monoA = teamMonogram(teamA, "MM");
  const monoB = teamMonogram(teamB, "BB");
  const activeInnings = match?.innings ?? 1;
  const battingTeam = activeInnings === 1 ? teamA : teamB;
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
  let rrrValue = null;
  if (match && match.innings === 2 && match.target != null) {
    const [ov, bl] = (match.overs || "0.0").split(".").map(Number);
    const ballsLeft = Math.max(0, 120 - (ov * 6 + bl));
    const runsNeeded = Math.max(0, match.target - match.runs);
    if (runsNeeded === 0) {
      chaseLine = `${teamB} won by ${Math.max(1, 10 - match.wickets)} wicket(s)`;
    } else if (ballsLeft === 0 || match.wickets >= 10) {
      chaseLine = `Target ${match.target} · Match complete`;
    } else {
      rrrValue = ((runsNeeded * 6) / ballsLeft).toFixed(2);
      chaseLine = `Need ${runsNeeded} off ${ballsLeft} balls · Target ${match.target}`;
    }
  }

  const renderLiveFeed = () => (
    <div className="space-y-4">
      {/* Over timeline strip */}
      {currentOverBalls.length > 0 && (
        <div
          aria-label="Current over deliveries"
          className="flex items-center justify-between gap-3 rounded-xl border border-white/[0.08] bg-[#111113] px-3.5 py-2.5"
        >
          <div className="flex min-w-0 items-center gap-2 overflow-x-auto no-scrollbar">
            <span className="font-mono-num shrink-0 text-[11px] font-semibold tracking-wider text-zinc-400 uppercase">
              OV {latestBall.over}
            </span>
            <div className="flex items-center gap-1.5">
              {currentOverBalls.map((b) => {
                const v = ballVisual(b);
                return (
                  <span
                    key={b.seq}
                    className={`font-mono-num flex h-6 min-w-6 shrink-0 items-center justify-center rounded-full px-1.5 text-[11px] font-bold ${v.chip}`}
                  >
                    {v.text}
                  </span>
                );
              })}
            </div>
          </div>
          <span className="font-mono-num shrink-0 text-xs font-semibold text-zinc-200">
            {currentOverRuns} <span className="font-sans font-normal text-zinc-400">runs</span>
          </span>
        </div>
      )}

      {/* Innings highlights summary */}
      {summary && (
        <aside className="rounded-xl border border-white/[0.08] border-l-2 border-l-[#F59E0B] bg-[#111113] px-4 py-3.5">
          <div className="flex items-center justify-between gap-2">
            <h2 className="font-display text-base font-bold tracking-wide text-[#F59E0B] uppercase">
              Innings {summary.innings} Highlights
            </h2>
            <button
              type="button"
              onClick={() => setSummary(null)}
              aria-label="Dismiss highlights"
              className="text-xs text-zinc-400 transition hover:text-white focus:outline-none focus:ring-2 focus:ring-white/40"
            >
              Dismiss
            </button>
          </div>
          <ul className="mt-2 space-y-1.5 text-[13px] leading-snug text-zinc-200">
            {summary.highlights.map((line, i) => (
              <li key={i} className="flex gap-2">
                <span className="text-[#F59E0B]" aria-hidden="true">–</span>
                <span>{line}</span>
              </li>
            ))}
          </ul>
        </aside>
      )}

      {/* Single-surface hairline ball-by-ball feed (grouped by over) */}
      {(() => {
        // Group newest-first balls into overs: overGroups[0] is the current live over.
        const overGroups = [];
        const groupByKey = new Map();
        for (const ball of balls) {
          const key = `${ball.cycle}-${ball.innings}-${ball.over}`;
          let group = groupByKey.get(key);
          if (!group) {
            group = {
              key,
              cycle: ball.cycle,
              innings: ball.innings,
              over: ball.over,
              balls: [],
              runs: 0,
              wickets: 0,
            };
            groupByKey.set(key, group);
            overGroups.push(group);
          }
          group.balls.push(ball);
          group.runs += ball.runs + ball.extraRuns;
          if (ball.isWicket) group.wickets += 1;
        }

        const matchedIdx =
          selectedOverKey === null
            ? 0
            : overGroups.findIndex((g) => g.key === selectedOverKey);
        const currentIdx = matchedIdx === -1 ? 0 : matchedIdx;
        const activeGroup = overGroups[currentIdx] || null;
        const isLiveOver = currentIdx === 0;
        // Timeline direction: "<" steps to older over (higher index), ">" to newer over (lower index).
        const canGoOlder = currentIdx < overGroups.length - 1;
        const canGoNewer = currentIdx > 0;

        const goOlder = () => {
          if (canGoOlder) setSelectedOverKey(overGroups[currentIdx + 1].key);
        };
        const goNewer = () => {
          if (!canGoNewer) return;
          const nextIdx = currentIdx - 1;
          setSelectedOverKey(nextIdx === 0 ? null : overGroups[nextIdx].key);
        };

        return (
          <section
            aria-label="Ball by ball feed"
            className="overflow-hidden rounded-2xl border border-white/[0.08] bg-[#111113]"
          >
            <div className="flex items-center justify-between gap-2 border-b border-white/[0.08] bg-[#161619] px-4 py-2.5">
              <div className="flex min-w-0 items-center gap-2">
                <h2 className="truncate text-xs font-medium text-zinc-200">
                  {activeGroup ? (
                    <>
                      <span className="font-mono-num font-semibold text-white">
                        Over {activeGroup.over}
                      </span>
                      <span className="text-[#71717A]"> · Inn {activeGroup.innings}</span>
                      <span className="font-mono-num text-[#A1A1AA]">
                        {" "}· {activeGroup.runs} {activeGroup.runs === 1 ? "run" : "runs"}
                        {activeGroup.wickets > 0 ? `, ${activeGroup.wickets}W` : ""}
                      </span>
                    </>
                  ) : (
                    "Ball-by-ball commentary"
                  )}
                </h2>
                {!isLiveOver && activeGroup && (
                  <button
                    type="button"
                    onClick={() => setSelectedOverKey(null)}
                    className="shrink-0 rounded border border-white/[0.12] bg-[#18181B] px-1.5 py-0.5 text-[10px] font-medium text-white transition hover:bg-white hover:text-[#09090B] focus:outline-none focus-visible:ring-2 focus-visible:ring-white/40"
                  >
                    Live
                  </button>
                )}
              </div>

              {activeGroup && (
                <div className="flex shrink-0 items-center gap-1.5">
                  <button
                    type="button"
                    disabled={!canGoOlder}
                    onClick={goOlder}
                    aria-label="Previous over (older)"
                    title="Previous over"
                    className="flex h-7 w-7 items-center justify-center rounded-md border border-white/[0.08] bg-[#18181B] text-zinc-200 transition hover:border-white/25 hover:text-white focus:outline-none focus-visible:ring-2 focus-visible:ring-white/40 disabled:cursor-not-allowed disabled:opacity-35"
                  >
                    <IconChevronLeft className="h-3.5 w-3.5" />
                  </button>
                  <button
                    type="button"
                    disabled={!canGoNewer}
                    onClick={goNewer}
                    aria-label="Next over (newer)"
                    title="Next over"
                    className="flex h-7 w-7 items-center justify-center rounded-md border border-white/[0.08] bg-[#18181B] text-zinc-200 transition hover:border-white/25 hover:text-white focus:outline-none focus-visible:ring-2 focus-visible:ring-white/40 disabled:cursor-not-allowed disabled:opacity-35"
                  >
                    <IconChevronRight className="h-3.5 w-3.5" />
                  </button>
                </div>
              )}
            </div>

            {loading && !activeGroup ? (
              <p className="px-4 py-12 text-center text-sm text-zinc-400">
                Loading live deliveries…
              </p>
            ) : !activeGroup ? (
              <p className="px-4 py-12 text-center text-sm text-zinc-400">
                Waiting for the next delivery…
              </p>
            ) : (
              <>
                <ul className="divide-y divide-white/[0.06]">
                  {activeGroup.balls.map((ball) => {
                    const v = ballVisual(ball);
                    return (
                      <li
                        key={ball.seq}
                        className={`flex items-start gap-3 border-l-2 px-4 py-3 ${v.rowAccent}`}
                      >
                        <div className="flex w-10 shrink-0 flex-col items-center pt-0.5">
                          <span className="font-mono-num text-[11px] font-medium text-zinc-400">
                            {ball.over - 1}.{ball.ball}
                          </span>
                          <span
                            className={`font-mono-num mt-1 flex h-6 min-w-6 items-center justify-center rounded-full px-1 text-[11px] font-bold ${v.chip}`}
                          >
                            {v.text}
                          </span>
                        </div>
                        <div className="min-w-0 flex-1">
                          <div className="flex items-baseline justify-between gap-2">
                            <span className="truncate text-xs font-medium text-zinc-400">
                              {ball.bowler} to{" "}
                              <span className="text-zinc-200">{ball.batter}</span>
                            </span>
                            <span className="font-mono-num shrink-0 text-[11px] text-zinc-400">
                              {ball.score.runs}/{ball.score.wickets}
                            </span>
                          </div>
                          <p className="mt-1 text-[13.5px] leading-relaxed text-zinc-100">
                            {ball.commentary}
                          </p>
                        </div>
                      </li>
                    );
                  })}
                </ul>

                {overGroups.length > 1 && (
                  <div className="flex items-center justify-between border-t border-white/[0.06] bg-[#161619] px-4 py-2.5">
                    <span className="font-mono-num text-[11px] text-[#71717A]">
                      {activeGroup.balls.length}{" "}
                      {activeGroup.balls.length === 1 ? "ball" : "balls"} · {overGroups.length} overs saved
                    </span>
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        disabled={!canGoOlder}
                        onClick={goOlder}
                        aria-label="Older over"
                        className="inline-flex h-8 items-center gap-1 rounded-md border border-white/[0.08] bg-[#18181B] px-2.5 text-[11px] font-medium text-zinc-200 transition hover:border-white/25 hover:text-white focus:outline-none focus-visible:ring-2 focus-visible:ring-white/40 disabled:cursor-not-allowed disabled:opacity-35"
                      >
                        <IconChevronLeft className="h-3.5 w-3.5" />
                        Prev
                      </button>
                      <button
                        type="button"
                        disabled={!canGoNewer}
                        onClick={goNewer}
                        aria-label="Newer over"
                        className="inline-flex h-8 items-center gap-1 rounded-md border border-white/[0.08] bg-[#18181B] px-2.5 text-[11px] font-medium text-zinc-200 transition hover:border-white/25 hover:text-white focus:outline-none focus-visible:ring-2 focus-visible:ring-white/40 disabled:cursor-not-allowed disabled:opacity-35"
                      >
                        Next
                        <IconChevronRight className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>
                )}
              </>
            )}
          </section>
        );
      })()}
    </div>
  );

  const renderHeroScoreboard = (compact) => (
    <section
      aria-label="Live scoreboard"
      className={`border border-white/[0.08] bg-[#111113] hero-radial ${
        compact ? "rounded-none border-x-0 border-t-0 px-4 py-2.5" : "rounded-2xl p-5"
      }`}
    >
      {/* Team monograms + Match meta */}
      <div className="flex items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-2.5">
          <div className="flex items-center gap-1.5" aria-label="Teams">
            <span
              className={`font-display flex ${
                compact ? "h-7 w-7 text-xs" : "h-9 w-9 text-sm"
              } items-center justify-center rounded-full font-extrabold tracking-wide ${
                activeInnings === 1
                  ? "bg-white text-[#09090B]"
                  : "border border-white/[0.14] bg-[#18181B] text-zinc-400"
              }`}
              title={teamA}
            >
              {monoA}
            </span>
            <span className="font-mono-num text-[10px] text-zinc-500">vs</span>
            <span
              className={`font-display flex ${
                compact ? "h-7 w-7 text-xs" : "h-9 w-9 text-sm"
              } items-center justify-center rounded-full font-extrabold tracking-wide ${
                activeInnings === 2
                  ? "bg-white text-[#09090B]"
                  : "border border-white/[0.14] bg-[#18181B] text-zinc-400"
              }`}
              title={teamB}
            >
              {monoB}
            </span>
          </div>
          <div className="min-w-0">
            <p className={`truncate font-medium text-zinc-100 ${compact ? "text-xs" : "text-sm"}`}>
              {battingTeam}
            </p>
            {!compact && (
              <p className="truncate text-xs text-zinc-400">
                {teamA} vs {teamB} · T20 · Match{" "}
                <span className="font-mono-num">#{match?.cycle ?? 1}</span>
              </p>
            )}
          </div>
        </div>

        <span className="font-mono-num shrink-0 rounded-md border border-white/[0.08] bg-[#18181B] px-2 py-0.5 text-[10px] font-medium text-zinc-300">
          INN {activeInnings}
        </span>
      </div>

      {/* Prominent broadcast score + telemetry */}
      <div className={`flex items-end justify-between gap-4 ${compact ? "mt-2" : "mt-4"}`}>
        <div className="flex items-baseline gap-2.5">
          <p
            className={`font-display font-extrabold leading-none tracking-tight text-white tabular-nums ${
              compact ? "text-4xl" : "text-6xl"
            }`}
          >
            {match ? `${match.runs}/${match.wickets}` : "—"}
          </p>
          <span
            className={`font-mono-num font-medium text-zinc-400 ${
              compact ? "text-sm" : "text-lg"
            }`}
          >
            ({match?.overs ?? "0.0"})
          </span>
        </div>

        <div className="flex items-end gap-4 text-right">
          {rrrValue && (
            <div>
              <p className="text-[10px] font-medium tracking-wider text-zinc-400 uppercase">
                RRR
              </p>
              <p
                className={`font-mono-num font-bold leading-none text-[#F59E0B] ${
                  compact ? "mt-0.5 text-sm" : "mt-1 text-xl"
                }`}
              >
                {rrrValue}
              </p>
            </div>
          )}
          <div>
            <p className="text-[10px] font-medium tracking-wider text-zinc-400 uppercase">
              CRR
            </p>
            <p
              className={`font-mono-num font-bold leading-none text-white ${
                compact ? "mt-0.5 text-sm" : "mt-1 text-xl"
              }`}
            >
              {match ? Number(match.runRate).toFixed(2) : "0.00"}
            </p>
          </div>
        </div>
      </div>

      {/* Structured striker / bowler / chase mini-row */}
      <div
        className={`flex flex-wrap items-center justify-between gap-x-4 gap-y-1 border-t border-white/[0.08] text-xs ${
          compact ? "mt-2 pt-2" : "mt-4 pt-3"
        }`}
      >
        <div className="flex min-w-0 items-center gap-3 text-zinc-300">
          {latestBall ? (
            <>
              <span className="truncate">
                <span className="text-zinc-400">Bat </span>
                <strong className="font-semibold text-white">{latestBall.batter}*</strong>
              </span>
              <span className="text-zinc-600" aria-hidden="true">|</span>
              <span className="truncate">
                <span className="text-zinc-400">Bowl </span>
                <span className="text-zinc-200">{latestBall.bowler}</span>
              </span>
            </>
          ) : (
            <span className="text-zinc-500">Awaiting live delivery…</span>
          )}
        </div>
        {chaseLine && (
          <p className="font-mono-num truncate text-[11px] font-medium text-[#F59E0B]">
            {chaseLine}
          </p>
        )}
      </div>
    </section>
  );

  return (
    <div className="min-h-screen bg-[#09090B] text-zinc-50">
      <div className="sr-only" aria-live="polite" aria-atomic="true">
        {announcement}
      </div>

      {/* Minimal sticky broadcast top bar */}
      <header className="sticky top-0 z-30 border-b border-white/[0.08] bg-[#09090B]/90 backdrop-blur-md">
        <div className="mx-auto flex h-14 max-w-6xl items-center justify-between gap-3 px-4 lg:px-6">
          <div className="flex min-w-0 items-center gap-3">
            <h1 className="font-display text-2xl font-extrabold tracking-tight text-white uppercase">
              Krikbuzz
            </h1>
            <span className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.08] bg-[#111113] px-2.5 py-0.5 text-[11px] font-semibold tracking-wider text-zinc-100 uppercase">
              <span
                className={`h-2 w-2 rounded-full ${
                  connState === "live"
                    ? "animate-pulse bg-[#EF4444]"
                    : connState === "reconnecting"
                    ? "bg-[#F59E0B]"
                    : "bg-zinc-500"
                }`}
                aria-hidden="true"
              />
              {connState === "live"
                ? "Live"
                : connState === "reconnecting"
                ? "Syncing"
                : "Connecting"}
            </span>
          </div>

          <div className="flex shrink-0 items-center gap-2">
            {auth?.user?.role === "admin" && (
              <button
                type="button"
                disabled={simBusy}
                onClick={handleAdminSimulate}
                className="hidden rounded-lg border border-white/[0.12] bg-[#18181B] px-2.5 py-1.5 text-[11px] font-semibold text-white transition hover:border-white/30 focus:outline-none focus:ring-2 focus:ring-white/40 disabled:opacity-50 sm:inline-flex"
              >
                {simBusy ? "Bowling…" : "Bowl +1"}
              </button>
            )}

            {auth ? (
              <button
                type="button"
                onClick={() => handleAuth(null)}
                title="Sign out"
                className="rounded-lg border border-white/[0.12] bg-[#18181B] px-3 py-1.5 text-xs font-medium text-zinc-100 transition hover:border-white/30 focus:outline-none focus:ring-2 focus:ring-white/40"
              >
                {auth.user.name.split(" ")[0]} · Out
              </button>
            ) : (
              <button
                type="button"
                onClick={() => setShowAuthModal(true)}
                className="rounded-lg bg-white px-3.5 py-1.5 text-xs font-semibold text-[#09090B] transition hover:bg-zinc-200 focus:outline-none focus:ring-2 focus:ring-white/50"
              >
                Sign in
              </button>
            )}
          </div>
        </div>
      </header>

      {/* Banners */}
      {(offline || error) && (
        <div className="mx-auto max-w-6xl space-y-2 px-4 pt-3 lg:px-6">
          {offline && (
            <div
              role="status"
              className="rounded-xl border border-[#F59E0B]/35 bg-[#F59E0B]/10 px-3.5 py-2 text-xs text-amber-200"
            >
              Offline mode — showing the last saved scorecard.
            </div>
          )}
          {error && (
            <div
              role="alert"
              className="rounded-xl border border-[#E11D48]/35 bg-[#E11D48]/10 px-3.5 py-2 text-xs text-rose-200"
            >
              {error}
            </div>
          )}
        </div>
      )}

      {/* MOBILE (<1024px): compact sticky scoreboard + active view + frosted bottom nav */}
      <div className="lg:hidden">
        <div className="sticky top-14 z-20 bg-[#09090B]/95 backdrop-blur-md">
          {renderHeroScoreboard(true)}
        </div>

        <main className="px-4 pt-4 pb-24">
          {auth?.user?.role === "admin" && (
            <div className="mb-3 flex justify-end sm:hidden">
              <button
                type="button"
                disabled={simBusy}
                onClick={handleAdminSimulate}
                className="rounded-lg border border-white/[0.12] bg-[#18181B] px-3 py-1.5 text-xs font-semibold text-white disabled:opacity-50"
              >
                {simBusy ? "Bowling…" : "Admin: Bowl +1"}
              </button>
            </div>
          )}

          {activeTab === "live" && renderLiveFeed()}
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

        <nav
          role="tablist"
          aria-label="Match sections"
          className="fixed inset-x-0 bottom-0 z-30 border-t border-white/[0.08] bg-[#09090B]/85 pb-[env(safe-area-inset-bottom)] backdrop-blur-xl"
        >
          <div className="grid grid-cols-6">
            {MOBILE_TABS.map(({ id, label, Icon }) => {
              const selected = activeTab === id;
              return (
                <button
                  key={id}
                  role="tab"
                  type="button"
                  aria-selected={selected}
                  onClick={() => selectMobileTab(id)}
                  className={`flex min-h-[56px] flex-col items-center justify-center gap-1 text-[10px] font-medium transition focus:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-white/50 ${
                    selected ? "text-white" : "text-zinc-400 hover:text-zinc-200"
                  }`}
                >
                  <Icon className="h-[18px] w-[18px]" />
                  <span>{label}</span>
                </button>
              );
            })}
          </div>
        </nav>
      </div>

      {/* DESKTOP (>=1024px): max-w-6xl 65% / 35% Broadcast Desk */}
      <main className="mx-auto hidden max-w-6xl gap-6 px-6 py-6 lg:grid lg:grid-cols-[minmax(0,13fr)_minmax(0,7fr)] lg:items-start">
        {/* Left rail (65%): Hero Scoreboard + underline tabs + Feed/Scorecard */}
        <div className="min-w-0 space-y-5">
          {renderHeroScoreboard(false)}

          <div
            role="tablist"
            aria-label="Match view"
            className="flex gap-6 border-b border-white/[0.08]"
          >
            {LEFT_TABS.map((tab) => {
              const selected = desktopLeftTab === tab.id;
              return (
                <button
                  key={tab.id}
                  role="tab"
                  type="button"
                  aria-selected={selected}
                  onClick={() => {
                    setDesktopLeftTab(tab.id);
                    setActiveTab(tab.id);
                  }}
                  className={`border-b-2 pb-2.5 text-sm font-semibold transition focus:outline-none focus-visible:ring-2 focus-visible:ring-white/40 ${
                    selected
                      ? "border-white text-white"
                      : "border-transparent text-zinc-400 hover:text-zinc-200"
                  }`}
                >
                  {tab.label}
                </button>
              );
            })}
          </div>

          {desktopLeftTab === "live" ? (
            renderLiveFeed()
          ) : (
            <ScorecardTab matchId={MATCH_ID} lastSeq={match?.lastSeq || 0} />
          )}
        </div>

        {/* Sticky right rail (35%): Predict, Chat, Ask AI, Leaderboard */}
        <aside
          aria-label="Interactive match desk"
          className="sticky top-20 overflow-hidden rounded-2xl border border-white/[0.08] bg-[#111113]"
        >
          <div
            role="tablist"
            aria-label="Interactive panels"
            className="flex items-center justify-between gap-2 overflow-x-auto border-b border-white/[0.08] px-4 pt-1 no-scrollbar"
          >
            {RIGHT_TABS.map((tab) => {
              const selected = desktopRightTab === tab.id;
              return (
                <button
                  key={tab.id}
                  role="tab"
                  type="button"
                  aria-selected={selected}
                  onClick={() => {
                    setDesktopRightTab(tab.id);
                    setActiveTab(tab.id);
                  }}
                  className={`whitespace-nowrap border-b-2 px-1 py-2.5 text-xs font-semibold transition focus:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-white/40 ${
                    selected
                      ? "border-white text-white"
                      : "border-transparent text-zinc-400 hover:text-zinc-200"
                  }`}
                >
                  {tab.label}
                </button>
              );
            })}
          </div>

          {desktopRightTab === "predict" && (
            <PredictTab
              matchId={MATCH_ID}
              nextOver={match?.nextOver}
              auth={auth}
              onRequireAuth={() => setShowAuthModal(true)}
              onUnauthorized={handleUnauthorized}
            />
          )}
          {desktopRightTab === "chat" && (
            <ChatTab
              matchId={MATCH_ID}
              messages={chatMessages}
              auth={auth}
              onRequireAuth={() => setShowAuthModal(true)}
              onUnauthorized={handleUnauthorized}
              onSent={addChatMessage}
            />
          )}
          {desktopRightTab === "ask" && (
            <AskTab
              matchId={MATCH_ID}
              auth={auth}
              onRequireAuth={() => setShowAuthModal(true)}
              onUnauthorized={handleUnauthorized}
            />
          )}
          {desktopRightTab === "table" && (
            <TableTab
              leaderboard={leaderboard}
              loading={boardLoading}
              currentUserId={auth?.user?.id}
            />
          )}
        </aside>
      </main>

      {showAuthModal && (
        <AuthModal onClose={() => setShowAuthModal(false)} onAuth={handleAuth} />
      )}
    </div>
  );
}
