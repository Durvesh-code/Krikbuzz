import { useState } from "react";
import { apiRequest } from "../api.js";
import { IconSend } from "./Icons.jsx";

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
    <section
      aria-label="Fan chat"
      className="flex flex-col overflow-hidden rounded-2xl border border-white/[0.08] bg-[#111113] lg:rounded-none lg:border-0 lg:bg-transparent"
    >
      <div className="flex items-baseline justify-between border-b border-white/[0.08] px-4 py-3">
        <h2 className="font-display text-lg font-bold tracking-wide text-white uppercase">
          Fan Chat
        </h2>
        <span className="font-mono-num text-[11px] text-zinc-400">5 msg / 10s</span>
      </div>

      <div className="max-h-[52vh] divide-y divide-white/[0.06] overflow-y-auto lg:max-h-[420px]">
        {messages.length === 0 ? (
          <p className="px-4 py-10 text-center text-sm text-zinc-400">
            No messages yet. Start the discussion.
          </p>
        ) : (
          messages.map((m) => (
            <div key={m.id} className="px-4 py-2.5 text-sm">
              <div className="flex items-baseline justify-between gap-2">
                <span className="truncate text-xs font-semibold text-white">{m.name}</span>
                <span className="font-mono-num shrink-0 text-[11px] text-zinc-400">
                  {new Date(m.createdAt).toLocaleTimeString([], {
                    hour: "2-digit",
                    minute: "2-digit",
                  })}
                </span>
              </div>
              <p className="mt-0.5 break-words text-[13px] leading-snug text-zinc-300">
                {m.text}
              </p>
            </div>
          ))
        )}
      </div>

      <div className="border-t border-white/[0.08] p-3">
        {error && (
          <p
            role="alert"
            className="mb-2.5 rounded-lg border border-[#E11D48]/35 bg-[#E11D48]/10 px-3 py-2 text-xs text-rose-200"
          >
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
            placeholder={auth ? "Write a message…" : "Sign in to chat…"}
            className="min-w-0 flex-1 rounded-lg border border-white/[0.08] bg-[#18181B] px-3 py-2.5 text-sm text-white placeholder:text-zinc-500 focus:border-white/40 focus:outline-none"
          />
          <button
            type="submit"
            disabled={busy || (auth && !text.trim())}
            aria-label={auth ? "Send message" : "Sign in to chat"}
            className="inline-flex min-h-[42px] shrink-0 items-center justify-center gap-1.5 rounded-lg bg-white px-3.5 text-xs font-semibold text-[#09090B] transition hover:bg-zinc-200 focus:outline-none focus:ring-2 focus:ring-white/50 disabled:opacity-40"
          >
            {busy ? "…" : auth ? <IconSend /> : "Sign in"}
          </button>
        </form>
      </div>
    </section>
  );
}
