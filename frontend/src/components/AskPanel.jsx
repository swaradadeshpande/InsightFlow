import { useEffect, useState } from "react";
import { api } from "../api/client.js";
import AnswerCard from "./AnswerCard.jsx";

export default function AskPanel({ datasetId }) {
  const [status, setStatus] = useState(null); // { configured, provider, model }
  const [question, setQuestion] = useState("");
  const [exchanges, setExchanges] = useState([]); // newest first; kept in this page only
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api
      .assistantStatus()
      .then(setStatus)
      .catch(() => setStatus({ configured: false }));
  }, []);

  // Ask a question. If `retryId` is given, the existing card is re-used instead of adding a new one.
  async function submitQuestion(text, retryId) {
    if (busy) return;
    const id = retryId ?? Date.now();
    const pendingCard = { id, question: text, pending: true };
    setExchanges((list) => (retryId ? list.map((e) => (e.id === id ? pendingCard : e)) : [pendingCard, ...list]));
    setBusy(true);
    try {
      const result = await api.askDataset(datasetId, text);
      setExchanges((list) => list.map((e) => (e.id === id ? { id, question: text, result } : e)));
    } catch (err) {
      setExchanges((list) => list.map((e) => (e.id === id ? { id, question: text, error: err.message } : e)));
    } finally {
      setBusy(false);
    }
  }

  function handleSubmit(event) {
    event.preventDefault();
    const text = question.trim();
    if (text.length < 3 || busy) return;
    setQuestion("");
    submitQuestion(text);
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
      <h2 className="mb-1 text-xl font-bold">Ask a question</h2>
      <p className="mb-3 text-sm text-muted">
        Answers are written by an AI model ({status.model}) and can be wrong, so check the SQL. Each question is answered
        on its own: it doesn't remember earlier ones yet, and answers disappear when you leave this page.
      </p>

      <form onSubmit={handleSubmit} className="flex flex-col gap-2 sm:flex-row">
        <label htmlFor="question" className="sr-only">
          Your question
        </label>
        <input
          id="question"
          className="field"
          maxLength={500}
          placeholder="For example: which region has the highest total sales?"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
        />
        <button className="btn-primary shrink-0" disabled={busy || question.trim().length < 3}>
          {busy ? "Working…" : "Ask"}
        </button>
      </form>

      <div className="mt-4 flex flex-col gap-4">
        {exchanges.map((exchange) => (
          <AnswerCard key={exchange.id} exchange={exchange} busy={busy} onRetry={() => submitQuestion(exchange.question, exchange.id)} />
        ))}
      </div>
    </section>
  );
}
