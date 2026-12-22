import { useMemo, useRef, useState } from "react";
import { apiRequest } from "../api.js";
import { IconMic } from "./Icons.jsx";

const SUGGESTIONS = [
  "What's the score?",
  "Who is the top scorer?",
  "Who is the best bowler?",
  "Last wicket?",
  "How many boundaries?",
  "What is the run rate?",
];

export default function AskTab({ matchId, auth, onRequireAuth, onUnauthorized }) {
  const [question, setQuestion] = useState("");
  const [history, setHistory] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [listening, setListening] = useState(false);
  const [speakReplies, setSpeakReplies] = useState(false);
  const recognitionRef = useRef(null);

  const SpeechRecognitionCtor = useMemo(() => {
    if (typeof window === "undefined") return null;
    return window.SpeechRecognition || window.webkitSpeechRecognition || null;
  }, []);

  const canSpeak =
    typeof window !== "undefined" && "speechSynthesis" in window;

  async function askQuestion(rawText) {
    if (!auth?.token) {
      onRequireAuth();
      return;
    }
    const q = rawText.trim();
    if (!q) return;
    setBusy(true);
    setError("");
    try {
      const data = await apiRequest(`/api/matches/${matchId}/ask`, {
        method: "POST",
        token: auth.token,
        body: { question: q },
      });
      setHistory((prev) => [{ id: Date.now(), q, a: data.answer }, ...prev].slice(0, 12));
      setQuestion("");
      if (speakReplies && canSpeak) {
        try {
          window.speechSynthesis.cancel();
          window.speechSynthesis.speak(new SpeechSynthesisUtterance(data.answer));
        } catch {
          // ignore speech errors
        }
      }
    } catch (err) {
      if (err.status === 401 && onUnauthorized) {
        onUnauthorized();
        return;
      }
      setError(err.message || "Could not answer that question.");
    } finally {
      setBusy(false);
    }
  }

  function handleSubmit(e) {
    e.preventDefault();
    askQuestion(question);
  }

  function toggleVoice() {
    if (!SpeechRecognitionCtor) return;
    if (!auth?.token) {
      onRequireAuth();
      return;
    }
    if (listening && recognitionRef.current) {
      recognitionRef.current.stop();
      setListening(false);
      return;
    }
    const rec = new SpeechRecognitionCtor();
    rec.lang = "en-IN";
    rec.interimResults = false;
    rec.maxAlternatives = 1;
    rec.onstart = () => setListening(true);
    rec.onend = () => setListening(false);
    rec.onerror = () => {
      setListening(false);
      setError("Voice input failed or was cancelled.");
    };
    rec.onresult = (event) => {
      const transcript = event.results?.[0]?.[0]?.transcript || "";
      if (transcript) {
        setQuestion(transcript);
        askQuestion(transcript);
      }
    };
    recognitionRef.current = rec;
    rec.start();
  }

  return (
    <section
      aria-label="Ask the match"
      className="overflow-hidden rounded-2xl border border-white/[0.08] bg-[#111113] lg:rounded-none lg:border-0 lg:bg-transparent"
    >
      <div className="p-4">
        <div className="flex items-center justify-between gap-2">
          <h2 className="font-display text-lg font-bold tracking-wide text-white uppercase">
            Ask the Match
          </h2>
          {canSpeak && (
            <button
              type="button"
              onClick={() => setSpeakReplies((v) => !v)}
              aria-pressed={speakReplies}
              className={`rounded-md border px-2 py-0.5 text-[11px] font-medium transition focus:outline-none focus:ring-2 focus:ring-white/40 ${
                speakReplies
                  ? "border-white bg-white text-[#09090B]"
                  : "border-white/[0.08] bg-[#18181B] text-zinc-400 hover:text-white"
              }`}
            >
              {speakReplies ? "Audio on" : "Audio off"}
            </button>
          )}
        </div>
        <p className="mt-1 text-xs leading-relaxed text-zinc-400">
          Stats computed directly from stored deliveries.
        </p>

        <form onSubmit={handleSubmit} className="mt-3 flex gap-2">
          <label htmlFor="ask-input" className="sr-only">
            Ask a question about the match
          </label>
          <input
            id="ask-input"
            type="text"
            maxLength={300}
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder={auth ? "Who is the top scorer?" : "Sign in to ask…"}
            className="min-w-0 flex-1 rounded-lg border border-white/[0.08] bg-[#18181B] px-3 py-2.5 text-sm text-white placeholder:text-zinc-500 focus:border-white/40 focus:outline-none"
          />
          {SpeechRecognitionCtor && (
            <button
              type="button"
              onClick={toggleVoice}
              aria-label={listening ? "Stop voice input" : "Ask with voice"}
              aria-pressed={listening}
              className={`inline-flex min-h-[42px] w-10 shrink-0 items-center justify-center rounded-lg border transition focus:outline-none focus:ring-2 focus:ring-white/40 ${
                listening
                  ? "border-[#EF4444] bg-[#EF4444]/15 text-[#EF4444]"
                  : "border-white/[0.08] bg-[#18181B] text-zinc-300 hover:text-white"
              }`}
            >
              <IconMic />
            </button>
          )}
          <button
            type="submit"
            disabled={busy || (auth && !question.trim())}
            className="min-h-[42px] shrink-0 rounded-lg bg-white px-3.5 text-xs font-semibold text-[#09090B] transition hover:bg-zinc-200 focus:outline-none focus:ring-2 focus:ring-white/50 disabled:opacity-40"
          >
            {busy ? "…" : auth ? "Ask" : "Sign in"}
          </button>
        </form>

        <div className="mt-3 flex flex-wrap gap-1.5">
          {SUGGESTIONS.map((s) => (
            <button
              key={s}
              type="button"
              onClick={() => askQuestion(s)}
              className="rounded-md border border-white/[0.08] bg-[#18181B] px-2.5 py-1 text-[11px] text-zinc-300 transition hover:border-white/30 hover:text-white focus:outline-none focus:ring-2 focus:ring-white/40"
            >
              {s}
            </button>
          ))}
        </div>

        {error && (
          <p
            role="alert"
            className="mt-3 rounded-lg border border-[#E11D48]/35 bg-[#E11D48]/10 px-3 py-2 text-xs text-rose-200"
          >
            {error}
          </p>
        )}
      </div>

      <div className="divide-y divide-white/[0.08] border-t border-white/[0.08]">
        {history.length === 0 ? (
          <p className="px-4 py-8 text-center text-xs text-zinc-400">
            Select a prompt above or ask your own question.
          </p>
        ) : (
          history.map((item) => (
            <article key={item.id} className="border-l-2 border-l-[#F59E0B] px-4 py-3 text-sm">
              <p className="text-xs text-zinc-400">{item.q}</p>
              <p className="mt-1 leading-snug text-zinc-100">{item.a}</p>
            </article>
          ))
        )}
      </div>
    </section>
  );
}
