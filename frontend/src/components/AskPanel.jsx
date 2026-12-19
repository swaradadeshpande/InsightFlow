import { useCallback, useEffect, useRef, useState } from "react";
import { api, streamExchange } from "../api/client.js";
import AnswerCard from "./AnswerCard.jsx";

const POLL_EVERY_MS = 2000;
const POLL_MAX_TRIES = 150; // about 5 minutes

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
// A question is still being answered, or an answer is still being double-checked
const isWorking = (e) => e.status === "running" || e.verification?.status === "running";

export default function AskPanel({ datasetId }) {
  const [status, setStatus] = useState(null); // { configured, provider, model }
  const [question, setQuestion] = useState("");
  const [exchanges, setExchanges] = useState([]); // newest first
  const [loadingChat, setLoadingChat] = useState(true);
  const [askError, setAskError] = useState("");
  const [starters, setStarters] = useState(null); // { source, questions, notice }
  const [startersBusy, setStartersBusy] = useState(false);
  const [showIdeas, setShowIdeas] = useState(false);
  const aborter = useRef(new AbortController());

  const busy = exchanges.some(isWorking);

  useEffect(() => {
    const controller = new AbortController();
    aborter.current = controller;
    return () => controller.abort(); // leaving the page stops listening (the job itself keeps going)
  }, [datasetId]);

  const patch = useCallback((id, changes) => {
    setExchanges((list) => list.map((e) => (e.id === id ? { ...e, ...changes } : e)));
  }, []);

  // Fallback when the live stream drops: ask the server every couple of seconds
  const pollUntilFinished = useCallback(async (id, signal) => {
    for (let i = 0; i < POLL_MAX_TRIES && !signal.aborted; i++) {
      try {
        const latest = await api.getExchange(id);
        if (!isWorking(latest)) return latest;
      } catch (err) {
        if (err.status === 404) return null; // chat was cleared
      }
      await wait(POLL_EVERY_MS);
    }
    return null;
  }, []);

  // Follow one running question until it finishes
  const follow = useCallback(
    async (id) => {
      const signal = aborter.current.signal;
      try {
        let finished = await streamExchange(id, {
          signal,
          onProgress: (event) =>
            setExchanges((list) => list.map((e) => (e.id === id ? { ...e, progress: [...(e.progress || []), event] } : e))),
        });
        if (!finished || isWorking(finished)) finished = await pollUntilFinished(id, signal);
        if (signal.aborted) return;
        if (finished) patch(id, finished);
        else patch(id, { status: "failed", error: "Lost track of this question. Reload the page to see if it finished." });
      } catch (err) {
        if (err.name !== "AbortError") patch(id, { status: "failed", error: "Lost track of this question." });
      }
    },
    [patch, pollUntilFinished]
  );

  // Load the assistant status and the saved chat when the page opens
  useEffect(() => {
    api.assistantStatus().then(setStatus).catch(() => setStatus({ configured: false }));
    setLoadingChat(true);
    api
      .getChat(datasetId)
      .then((saved) => {
        const newestFirst = saved.reverse().map((e) => ({ ...e, progress: [] }));
        setExchanges(newestFirst);
        newestFirst.filter(isWorking).forEach((e) => follow(e.id)); // page was reloaded mid-question or mid-check
      })
      .catch(() => {})
      .finally(() => setLoadingChat(false));
  }, [datasetId, follow]);

  // Load question ideas (the first time can take a few seconds while the AI thinks of some)
  useEffect(() => {
    setStarters(null);
    api.getStarters(datasetId).then(setStarters).catch(() => {});
  }, [datasetId]);

  async function newIdeas() {
    setStartersBusy(true);
    try {
      setStarters(await api.refreshStarters(datasetId));
    } catch (err) {
      setAskError(err.message);
    } finally {
      setStartersBusy(false);
    }
  }

  async function verify(id) {
    if (busy) return;
    setAskError("");
    try {
      const started = await api.verifyExchange(id);
      patch(id, { ...started, progress: [] });
      follow(id);
    } catch (err) {
      setAskError(err.message);
    }
  }

  async function submit(text) {
    if (busy) return;
    setAskError("");
    try {
      const started = await api.askDataset(datasetId, text);
      setExchanges((list) => [{ ...started, progress: [] }, ...list]);
      follow(started.id);
    } catch (err) {
      setAskError(err.message);
    }
  }

  function handleSubmit(event) {
    event.preventDefault();
    const text = question.trim();
    if (text.length < 3 || busy) return;
    setQuestion("");
    submit(text);
  }

  async function handleClear() {
    if (!window.confirm("Clear this chat? The questions and answers will be deleted.")) return;
    try {
      await api.clearChat(datasetId);
      setExchanges([]);
    } catch (err) {
      setAskError(err.message);
    }
  }

  if (status === null) return null;

  if (!status.configured) {
    return (
      <section className="rounded-lg border border-line bg-white px-4 py-4">
        <h2 className="text-xl font-bold">Ask a question</h2>
        <p className="mt-2 text-muted">
          The AI assistant isn't set up yet. In <code className="rounded bg-mist px-1">backend/.env</code> set{" "}
          <code className="rounded bg-mist px-1">LLM_PROVIDER</code>, <code className="rounded bg-mist px-1">LLM_API_KEY</code> and{" "}
          <code className="rounded bg-mist px-1">LLM_MODEL</code>, then restart the backend and refresh this page.
        </p>
      </section>
    );
  }

  return (
    <section>
      <div className="mb-1 flex items-center justify-between gap-3">
        <h2 className="text-xl font-bold">Ask a question</h2>
        {exchanges.length > 0 && (
          <button type="button" onClick={handleClear} disabled={busy} className="text-sm text-danger underline disabled:opacity-50">
            Clear chat
          </button>
        )}
      </div>
      <p className="mb-3 text-sm text-muted">
        Answers are written by an AI model ({status.model}) and can be wrong, so check the SQL. It remembers your last few
        questions in this chat, so follow-ups like "and for the South region?" work. You can also ask for a chart.
      </p>

      <form onSubmit={handleSubmit} className="flex flex-col gap-2 sm:flex-row">
        <label htmlFor="question" className="sr-only">
          Your question
        </label>
        <input
          id="question"
          className="field"
          maxLength={500}
          placeholder="Ask anything about your data, or pick an idea below"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
        />
        <button className="btn-primary shrink-0" disabled={busy || question.trim().length < 3}>
          {busy ? "Working…" : "Ask"}
        </button>
      </form>

      {askError && (
        <p role="alert" className="mt-3 rounded-md bg-danger-tint px-3 py-2 text-sm text-danger">
          {askError}
        </p>
      )}

      {(exchanges.length === 0 || showIdeas) && !loadingChat && (
        <div className="mt-3">
          {starters === null ? (
            <p className="text-sm text-muted">Thinking of questions to ask about your data…</p>
          ) : (
            <>
              <p className="mb-2 text-sm text-muted">
                Not sure what to ask?{" "}
                {starters.source === "ai"
                  ? "Ideas suggested by the AI. A few may not work perfectly."
                  : "Basic ideas based on your columns (no AI involved)."}{" "}
                {starters.notice}
              </p>
              <div className="flex flex-wrap gap-2">
                {starters.questions.map((idea) => (
                  <button key={idea} type="button" disabled={busy} onClick={() => submit(idea)}
                    className="rounded-full border border-line bg-white px-3 py-1.5 text-left text-sm hover:bg-brand-tint disabled:opacity-50">
                    {idea}
                  </button>
                ))}
                <button type="button" disabled={busy || startersBusy} onClick={newIdeas} className="px-2 py-1.5 text-sm text-brand underline disabled:opacity-50">
                  {startersBusy ? "Thinking…" : "New ideas"}
                </button>
              </div>
            </>
          )}
        </div>
      )}
      {exchanges.length > 0 && (
        <button type="button" onClick={() => setShowIdeas((v) => !v)} className="mt-3 text-sm text-brand underline">
          {showIdeas ? "Hide question ideas" : "Show question ideas"}
        </button>
      )}

      <div className="mt-4 flex flex-col gap-4">
        {loadingChat && exchanges.length === 0 && <p className="text-muted">Loading your chat…</p>}
        {exchanges.map((exchange) => (
          <AnswerCard key={exchange.id} exchange={exchange} busy={busy} onRetry={() => submit(exchange.question)} onVerify={() => verify(exchange.id)} />
        ))}
      </div>
    </section>
  );
}
