import { useState } from "react";
import { apiRequest } from "../api.js";

export default function ChatTab({ matchId, messages, auth, onRequireAuth, onUnauthorized, onSent }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function handleSubmit(e) {
    e.preventDefault();
    if (!auth?.token) {
      onRequireAuth();
      return;
    }
    const trimmed = text.trim();
    if (!trimmed) return;
    setBusy(true);
    setError("");
    try {
      const msg = await apiRequest(`/api/matches/${matchId}/chat`, {
        method: "POST",
        token: auth.token,
        body: { text: trimmed },
      });
      onSent(msg);
      setText("");
    } catch (err) {
      if (err.status === 401 && onUnauthorized) {
        onUnauthorized();
        return;
      }
      setError(err.message || "Could not send message.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-label="Fan chat" className="flex flex-col gap-3">
      <div className="max-h-[55vh] space-y-2 overflow-y-auto rounded-2xl border border-slate-800 bg-slate-900 p-3">
        {messages.length === 0 ? (
          <p className="py-8 text-center text-sm text-slate-400">
            No messages yet. Say hello!
          </p>
        ) : (
          messages.map((m) => (
            <div key={m.id} className="rounded-xl bg-slate-950/80 px-3 py-2 text-sm">
              <div className="flex items-center justify-between gap-2 text-[11px] text-slate-400">
                <span className="font-semibold text-emerald-300">{m.name}</span>
                <span>
                  {new Date(m.createdAt).toLocaleTimeString([], {
                    hour: "2-digit",
                    minute: "2-digit",
                  })}
                </span>
              </div>
              <p className="mt-0.5 break-words text-slate-100">{m.text}</p>
            </div>
          ))
        )}
      </div>

      {error && (
        <p role="alert" className="rounded-lg bg-rose-500/15 px-3 py-2 text-xs text-rose-200">
          {error}
        </p>
      )}

      <form onSubmit={handleSubmit} className="flex gap-2">
        <label htmlFor="chat-input" className="sr-only">
          Chat message
        </label>
        <input
          id="chat-input"
          type="text"
          maxLength={300}
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder={auth ? "Cheer your team (max 300 chars)…" : "Sign in to chat…"}
          className="flex-1 rounded-xl border border-slate-700 bg-slate-900 px-3 py-2.5 text-sm text-white focus:border-emerald-400 focus:outline-none"
        />
        <button
          type="submit"
          disabled={busy || (auth && !text.trim())}
          className="rounded-xl bg-emerald-500 px-4 py-2.5 text-sm font-bold text-slate-950 hover:bg-emerald-400 focus:outline-none focus:ring-2 focus:ring-emerald-300 disabled:opacity-50"
        >
          {busy ? "…" : auth ? "Send" : "Sign in"}
        </button>
      </form>
      <p className="text-[11px] text-slate-500">
        Rate limit: 5 messages per 10s. Moderated automatically.
      </p>
    </section>
  );
}
