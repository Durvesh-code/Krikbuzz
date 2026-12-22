import { useMemo, useRef, useState } from "react";
import { apiRequest } from "../api.js";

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
    <section aria-label="Ask the match" className="space-y-4">
      <div className="rounded-2xl border border-slate-800 bg-slate-900 p-4">
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-xs font-semibold tracking-wider text-emerald-400 uppercase">
            Ask the Match
          </h2>
          {canSpeak && (
            <button
              type="button"
              onClick={() => setSpeakReplies((v) => !v)}
              aria-pressed={speakReplies}
              className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium focus:outline-none focus:ring-2 focus:ring-emerald-400 ${
                speakReplies
                  ? "bg-emerald-500/20 text-emerald-300"
                  : "bg-slate-800 text-slate-400"
              }`}
            >
              {speakReplies ? "Voice reply: On" : "Voice reply: Off"}
            </button>
          )}
        </div>
        <p className="mt-1 text-xs text-slate-400">
          Every number is computed directly from stored balls—never guessed by the AI.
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
            placeholder={auth ? "Who is the top scorer?" : "Sign in to ask the match…"}
            className="flex-1 rounded-xl border border-slate-700 bg-slate-950 px-3 py-2.5 text-sm text-white focus:border-emerald-400 focus:outline-none"
          />
          {SpeechRecognitionCtor && (
            <button
              type="button"
              onClick={toggleVoice}
              aria-label={listening ? "Stop voice input" : "Ask with voice"}
              aria-pressed={listening}
              className={`rounded-xl border px-3 py-2.5 text-sm font-semibold focus:outline-none focus:ring-2 focus:ring-emerald-400 ${
                listening
                  ? "border-rose-400 bg-rose-500/20 text-rose-200"
                  : "border-slate-700 bg-slate-950 text-slate-200 hover:bg-slate-800"
              }`}
            >
              {listening ? "Stop" : "Mic"}
            </button>
          )}
          <button
            type="submit"
            disabled={busy || (auth && !question.trim())}
            className="rounded-xl bg-emerald-500 px-4 py-2.5 text-sm font-bold text-slate-950 hover:bg-emerald-400 focus:outline-none focus:ring-2 focus:ring-emerald-300 disabled:opacity-50"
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
              className="rounded-full border border-slate-700 bg-slate-950 px-2.5 py-1 text-[11px] text-slate-300 hover:border-emerald-400 hover:text-emerald-300 focus:outline-none focus:ring-2 focus:ring-emerald-400"
            >
              {s}
            </button>
          ))}
        </div>

        {error && (
          <p role="alert" className="mt-3 rounded-lg bg-rose-500/15 px-3 py-2 text-xs text-rose-200">
            {error}
          </p>
        )}
      </div>

      <div className="space-y-2.5">
        {history.length === 0 ? (
          <p className="py-6 text-center text-xs text-slate-500">
            Tap a starter question or ask your own (10 questions/min).
          </p>
        ) : (
          history.map((item) => (
            <article
              key={item.id}
              className="rounded-2xl border border-slate-800 bg-slate-900/80 p-3.5 text-sm"
            >
              <p className="text-xs font-medium text-slate-400">Q: {item.q}</p>
              <p className="mt-1.5 leading-snug text-emerald-200">{item.a}</p>
            </article>
          ))
        )}
      </div>
    </section>
  );
}
