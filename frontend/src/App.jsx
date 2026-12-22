import { useEffect, useRef, useState } from "react";

function getWsUrl() {
  const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${protocol}//${window.location.host}/ws`;
}

export default function App() {
  const [health, setHealth] = useState({ state: "loading", status: "", instanceId: "" });
  const [wsState, setWsState] = useState("connecting");
  const [input, setInput] = useState("hello krikbuzz");
  const [echoes, setEchoes] = useState([]);
  const socketRef = useRef(null);

  useEffect(() => {
    let active = true;
    fetch("/api/health")
      .then(async (res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        if (!active) return;
        setHealth({
          state: "ok",
          status: data.status,
          instanceId: res.headers.get("X-Instance-Id") || "unknown",
        });
      })
      .catch((err) => {
        if (!active) return;
        setHealth({ state: "error", status: err.message, instanceId: "" });
      });

    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    const ws = new WebSocket(getWsUrl());
    socketRef.current = ws;

    ws.onopen = () => {
      setWsState("connected");
      ws.send("ping from client");
    };
    ws.onmessage = (event) => {
      setEchoes((prev) => [event.data, ...prev].slice(0, 5));
    };
    ws.onerror = () => setWsState("error");
    ws.onclose = () => setWsState("closed");

    return () => {
      ws.close();
      socketRef.current = null;
    };
  }, []);

  function sendEcho(event) {
    event.preventDefault();
    const text = input.trim();
    const ws = socketRef.current;
    if (!text || !ws || ws.readyState !== WebSocket.OPEN) return;
    ws.send(text);
    setInput("");
  }

  return (
    <main className="mx-auto flex min-h-screen max-w-md flex-col gap-5 px-4 py-8">
      <header className="flex items-center justify-between border-b border-slate-800 pb-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-emerald-400">
            Krikbuzz Live
          </h1>
          <p className="text-sm text-slate-400">Phase 1 skeleton check</p>
        </div>
        <span className="inline-flex items-center gap-1.5 rounded-full bg-emerald-500/15 px-3 py-1 text-xs font-semibold text-emerald-300">
          <span className="h-2 w-2 rounded-full bg-emerald-400" aria-hidden="true" />
          Online
        </span>
      </header>

      <section className="rounded-2xl border border-slate-800 bg-slate-900 p-4" aria-label="API health">
        <h2 className="text-xs font-semibold tracking-wider text-slate-400 uppercase">
          API Health
        </h2>
        {health.state === "loading" && (
          <p className="mt-2 text-sm text-slate-300">Checking /api/health…</p>
        )}
        {health.state === "error" && (
          <p className="mt-2 text-sm text-rose-400">Error: {health.status}</p>
        )}
        {health.state === "ok" && (
          <dl className="mt-2 grid grid-cols-2 gap-2 text-sm">
            <dt className="text-slate-400">Status</dt>
            <dd className="font-mono text-emerald-300">{health.status}</dd>
            <dt className="text-slate-400">Instance</dt>
            <dd className="truncate font-mono text-slate-200">{health.instanceId}</dd>
          </dl>
        )}
      </section>

      <section className="rounded-2xl border border-slate-800 bg-slate-900 p-4" aria-label="WebSocket echo">
        <div className="flex items-center justify-between">
          <h2 className="text-xs font-semibold tracking-wider text-slate-400 uppercase">
            WebSocket /ws Echo
          </h2>
          <span className="font-mono text-xs text-slate-300">{wsState}</span>
        </div>

        <form onSubmit={sendEcho} className="mt-3 flex gap-2">
          <label htmlFor="ws-input" className="sr-only">
            Echo message
          </label>
          <input
            id="ws-input"
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Send a test message"
            className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 focus:border-emerald-400 focus:outline-none"
          />
          <button
            type="submit"
            disabled={wsState !== "connected"}
            className="rounded-lg bg-emerald-500 px-4 py-2 text-sm font-semibold text-slate-950 hover:bg-emerald-400 focus:outline-none focus:ring-2 focus:ring-emerald-300 disabled:opacity-50"
          >
            Send
          </button>
        </form>

        <ul className="mt-3 space-y-2 text-xs font-mono text-slate-300">
          {echoes.length === 0 ? (
            <li className="text-slate-500">Waiting for echo frame…</li>
          ) : (
            echoes.map((msg, i) => (
              <li key={i} className="break-all rounded-lg bg-slate-950 px-3 py-2">
                {msg}
              </li>
            ))
          )}
        </ul>
      </section>
    </main>
  );
}
