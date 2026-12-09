import { useId, useRef, useState } from 'react';
import { MessageSquare } from 'lucide-react';
import { askAssistant } from '../api';
import { errorMessage, isAbortError, useRequestGuard } from '../hooks';
import type { AssistantAnswer } from '../types';

export function Assistant({ scenarioId, onError }: { scenarioId: string; onError: (m: string) => void }) {
  const [question, setQuestion] = useState('Where are the biggest shortages?');
  const [answer, setAnswer] = useState<AssistantAnswer | null>(null);
  const [asking, setAsking] = useState(false);
  const inputId = useId();
  const begin = useRequestGuard();
  const pending = useRef(false);

  async function ask() {
    if (pending.current || !question.trim()) return;
    pending.current = true;
    const signal = begin();
    setAsking(true); onError('');
    try {
      const result = await askAssistant(scenarioId, question, signal);
      if (!signal.aborted) setAnswer(result);
    } catch (e) {
      if (!signal.aborted && !isAbortError(e)) onError(errorMessage(e, 'Assistant request failed.'));
    } finally {
      if (!signal.aborted) { pending.current = false; setAsking(false); }
    }
  }

  return (
    <section className="panel assistant" id="assistant" aria-labelledby="assistant-heading">
      <div className="panelhead"><div><h2 id="assistant-heading">Decision assistant</h2><p>Read-only answers grounded in this scenario's replay data</p></div><MessageSquare aria-hidden="true" /></div>
      <form className="ask" onSubmit={e => { e.preventDefault(); void ask(); }}>
        <label htmlFor={inputId} className="sr">Question for the decision assistant</label>
        <input id={inputId} value={question} maxLength={1000} onChange={e => setQuestion(e.target.value)} />
        <button type="submit" disabled={asking}>{asking ? 'Thinking…' : 'Ask'}</button>
      </form>
      <div aria-live="polite">
        {answer && <div className="answer">{answer.answer}<pre>{JSON.stringify(answer.evidence, null, 2)}</pre></div>}
      </div>
    </section>
  );
}
