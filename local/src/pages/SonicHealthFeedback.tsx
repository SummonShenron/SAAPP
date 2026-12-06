import React from 'react';
import type { FeedbackSummary, GraphSummary } from '../api';
import { BarRow, StatTile } from './sonicHealthParts';
import { KB_LABELS, pct } from './sonicHealthFormat';

const TAG_LABELS: Record<string, string> = {
  hallucination: 'Made something up',
  incorrect_filter: 'Wrong filter or scope',
  formatting: 'Formatting',
  incomplete: 'Incomplete',
  code_wrong: 'Code was wrong or did not work',
  tool_failure: 'Tool or integration failed',
  forgot_context: 'Forgot earlier context',
  ignored_request: 'Did not do what I asked',
  tone_off: 'Tone felt off',
  repeated_me: 'Repeated back what I said',
  nothing_new: 'Nothing new in it',
  didnt_attune: 'Did not meet me where I was',
  too_long: 'Too long or wordy',
  other: 'Other',
};

const VOICE_LABELS: Record<string, string> = { flash: 'Standard voice (Flash)', haiku: 'Claude Haiku', lite: 'Gemini Lite', gpt: 'GPT', other: 'Other' };
/** How much the turn mattered, whichever model wrote the reply (backend/utils/reply_tier.py STAKES). */
const STAKES_LABELS: Record<string, string> = { safety: 'Safety context', emotional: 'Hurting or low', checkin: 'A check-in', companion: 'Personal or companion', identity: 'Asked about its feelings', frustration: 'Frustrated with it', none: 'A plain turn' };
/** Whether a case from Sonic's own record was used (backend/utils/experiences.py). */
const RECORD_LABELS: Record<string, string> = { none: 'No record case in the prompt', offered: 'Record case in the prompt, not used', cited: 'Record case used in the reply' };

const VoiceTable: React.FC<{ rows: { id?: string; label?: string; positive: number; negative: number }[]; first: string; name: (row: { id?: string; label?: string }) => string }> = ({ rows, first, name }) => (
  <table className="sh-table sh-table-tight">
    <thead><tr><th>{first}</th><th>Up</th><th>Down</th></tr></thead>
    <tbody>{rows.map(row => <tr key={row.id ?? row.label}><td>{name(row)}</td><td>{row.positive}</td><td className={row.negative > row.positive ? 'sh-err' : undefined}>{row.negative}</td></tr>)}</tbody>
  </table>
);

export const FeedbackTab: React.FC<{ feedback: FeedbackSummary | null | undefined }> = ({ feedback }) => {
  if (!feedback) return <div className="sh-hint">Feedback could not be read just now.</div>;
  const { period, stored, applied, by_tag: byTag, daily } = feedback;
  const given = period.positive + period.negative;
  const biggestTag = byTag.length ? byTag[0].count : 0;
  const activeDays = daily.filter(d => d.positive + d.negative > 0).slice(-14).reverse();

  return (
    <div className="sh-stack">
      <section className="service-card sh-card">
        <h2>Feedback</h2>
        <div className="sh-hint">
          Feedback is not just a report card. When a later question from the same person is close in meaning to one that got their feedback, the model is shown
          a thumbs-down as a guardrail ("do not answer like this") and a thumbs-up as a preferred example. So it can change what Sonic says.
        </div>
        <div className="sh-stat-grid">
          <StatTile value={period.user_positive} label="thumbs-up from people" />
          <StatTile value={period.user_negative} label="thumbs-down from people" warn={period.user_negative > 0} />
          <StatTile value={period.evaluator_negative} label="answers the checker made Sonic redo" warn={period.evaluator_negative > 0} />
          <StatTile value={pct(period.negative_share)} label={`of ${given} pieces of feedback were negative`} />
        </div>
        <div className="sh-hint">
          The answer checker judges grounded answers and has Sonic rewrite one that fails. Each redo is counted here, so most of the negative count can be
          the checker and not people, but it is not shown to the model: nobody has confirmed it was right. {period.people} {period.people === 1 ? 'person' : 'people'} gave feedback in this period.
        </div>
      </section>

      <section className="service-card sh-card">
        <h2>What can reach the model (people's feedback only)</h2>
        <div className="sh-stat-grid">
          <StatTile value={stored.total} label={`pieces of feedback stored (${stored.positive} up, ${stored.negative} down)`} />
          <StatTile value={stored.matchable} label="can be matched to a new question by meaning" />
          <StatTile value={stored.unmatchable} label="can only match near-identical wording" warn={stored.unmatchable > stored.matchable} />
          <StatTile value={applied.turns} label={`turns it was shown on${applied.share !== null ? ` (${pct(applied.share)} of turns)` : ''}`} />
        </div>
        {stored.unmatchable > 0 && (
          <div className="sh-hint">
            {stored.unmatchable} older record(s) have no embedding, so they are only ever used when a question starts with nearly the same words.
          </div>
        )}
        {stored.positives_old_rule_misread > 0 && (
          <div className="sh-hint">
            {stored.positives_old_rule_misread} thumbs-up were stored in a form that an earlier rule read as negative, so they could have been shown to
            the model as things to avoid. They are read correctly now, and new thumbs-up are stored as positive.
          </div>
        )}
      </section>

      {feedback.by_voice && (
        <section className="service-card sh-card">
          <h2>By voice</h2>
          <div className="sh-hint">
            Each reply is stamped with the voice that wrote it and the voice examples and people notes it was shown (labels and ids only, no text), and a thumb you give is counted against that stamp. Thumbs on
            replies written before stamping began have no stamp and are only counted here as "not stamped".
          </div>
          <div className="sh-stat-grid">
            <StatTile value={feedback.by_voice.stamped} label="thumbs on a stamped reply" />
            <StatTile value={feedback.by_voice.unstamped} label="thumbs with no stamp (older replies)" />
          </div>
          {feedback.by_voice.stamped === 0 ? <div className="sh-hint">No stamped feedback yet. Give a thumb on a new reply and it will show here.</div> : (
            <div className="sh-two">
              <div>
                <h3 className="sh-subhead">By voice</h3>
                <VoiceTable rows={feedback.by_voice.labels} first="Voice" name={row => VOICE_LABELS[row.label ?? ''] ?? row.label ?? ''} />
              </div>
              <div>
                <h3 className="sh-subhead">By voice example</h3>
                {feedback.by_voice.examples.length === 0 ? <div className="sh-hint">No example was shown on a rated reply yet.</div> : <VoiceTable rows={feedback.by_voice.examples} first="Example" name={row => row.id ?? ''} />}
                <h3 className="sh-subhead">By people note</h3>
                {feedback.by_voice.notes.length === 0 ? <div className="sh-hint">No note was shown on a rated reply yet.</div> : <VoiceTable rows={feedback.by_voice.notes} first="Note" name={row => row.id ?? ''} />}
              </div>
            </div>
          )}
          {feedback.by_voice.stamped > 0 && (
            <div className="sh-two">
              <div>
                <h3 className="sh-subhead">By how much the turn mattered</h3>
                {!feedback.by_voice.stakes || feedback.by_voice.stakes.length === 0 ? <div className="sh-hint">No rated reply carries this yet.</div> : <VoiceTable rows={feedback.by_voice.stakes} first="Turn" name={row => STAKES_LABELS[row.label ?? ''] ?? row.label ?? ''} />}
                <div className="sh-hint">Whichever model wrote the reply: a hurting person's turns are counted here even on the Haiku setting, which never routes them.</div>
              </div>
              <div>
                <h3 className="sh-subhead">By use of a case from its own record</h3>
                {!feedback.by_voice.record || feedback.by_voice.record.length === 0 ? <div className="sh-hint">No rated reply carries this yet.</div> : <VoiceTable rows={feedback.by_voice.record} first="Record" name={row => RECORD_LABELS[row.label ?? ''] ?? row.label ?? ''} />}
                <h3 className="sh-subhead">By joke told</h3>
                {!feedback.by_voice.jokes || feedback.by_voice.jokes.length === 0 ? <div className="sh-hint">No rated reply carries this yet.</div> : <VoiceTable rows={feedback.by_voice.jokes} first="Joke" name={row => (row.id === 'none' ? 'No joke' : row.id ?? '')} />}
                <h3 className="sh-subhead">By situation fact</h3>
                {!feedback.by_voice.facts || feedback.by_voice.facts.length === 0 ? <div className="sh-hint">No fact was shown on a rated reply yet.</div> : <VoiceTable rows={feedback.by_voice.facts} first="Fact" name={row => row.id ?? ''} />}
              </div>
            </div>
          )}
          {feedback.by_voice.reasons && feedback.by_voice.reasons.length > 0 && (
            <div>
              <h3 className="sh-subhead">Thumbs-downs about the voice itself, by voice</h3>
              <table className="sh-table sh-table-tight">
                <thead><tr><th>Voice</th><th>{TAG_LABELS.repeated_me}</th><th>{TAG_LABELS.nothing_new}</th><th>{TAG_LABELS.didnt_attune}</th></tr></thead>
                <tbody>{feedback.by_voice.reasons.map(row => <tr key={row.label}><td>{VOICE_LABELS[row.label] ?? row.label}</td><td>{row.repeated_me}</td><td>{row.nothing_new}</td><td>{row.didnt_attune}</td></tr>)}</tbody>
              </table>
              <div className="sh-hint">Compare each voice's count here with its total thumbs-down above: the share is how often it repeats you, adds nothing or misses how you feel.</div>
            </div>
          )}
        </section>
      )}

      <section className="service-card sh-card sh-two">
        <div>
          <h3 className="sh-subhead">What the negative feedback was about</h3>
          {byTag.length === 0 ? <div className="sh-hint">No negative feedback in this period.</div> : byTag.map(row => (
            <BarRow key={row.tag} label={TAG_LABELS[row.tag] ?? row.tag} value={row.count} fraction={biggestTag > 0 ? row.count / biggestTag : 0} tone="notice" />
          ))}
        </div>
        <div>
          <h3 className="sh-subhead">Recent days</h3>
          {activeDays.length === 0 ? <div className="sh-hint">No feedback in this period.</div> : (
            <table className="sh-table sh-table-tight">
              <thead><tr><th>Day</th><th>Up</th><th>Down</th></tr></thead>
              <tbody>{activeDays.map(d => <tr key={d.day}><td>{d.day}</td><td>{d.positive}</td><td>{d.negative}</td></tr>)}</tbody>
            </table>
          )}
        </div>
      </section>
    </div>
  );
};

export const KnowledgeTab: React.FC<{ graph: GraphSummary | null | undefined }> = ({ graph }) => {
  if (!graph) return <div className="sh-hint">The knowledge graph could not be read just now.</div>;
  const empty = graph.edges_total === 0 && graph.documents_total > 0;
  return (
    <div className="sh-stack">
      <section className="service-card sh-card">
        <h2>Knowledge graph</h2>
        <div className="sh-hint">
          When someone asks a question, retrieval adds the relationships between the things it names (from the knowledge bases they may use) to the
          answer's context, next to the matching passages. The edges are built when a document is ingested. A graph with nothing in it looks exactly
          like a graph that found nothing, so this page counts them: every document that has passages but no edges is listed.
        </div>
        <div className="sh-stat-grid">
          <StatTile value={graph.edges_total} label="relationships stored" warn={empty} />
          <StatTile value={graph.documents_total} label="documents indexed" />
          <StatTile value={graph.documents_without_edges} label="documents with no relationships" warn={graph.documents_without_edges > 0} />
        </div>
        {empty && <div className="sh-hint sh-err">There are no relationships at all, so graph retrieval is adding nothing to any answer.</div>}
      </section>

      <section className="service-card sh-card">
        <h2>By knowledge base</h2>
        <table className="sh-table">
          <thead><tr><th>Knowledge base</th><th>Documents</th><th>Passages</th><th>Relationships</th><th>Without any</th></tr></thead>
          <tbody>
            {graph.by_affiliate.map(row => (
              <tr key={row.affiliate}>
                <td>{KB_LABELS[row.affiliate] ?? row.affiliate}</td>
                <td>{row.documents}</td>
                <td>{row.chunks}</td>
                <td>{row.edges}</td>
                <td className={row.documents_without_edges > 0 ? 'sh-err' : undefined}>{row.documents_without_edges}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {graph.by_affiliate.filter(row => row.missing.length > 0).map(row => (
          <div key={row.affiliate} className="sh-hint">
            {KB_LABELS[row.affiliate] ?? row.affiliate}, no relationships: {row.missing.join(', ')}{row.documents_without_edges > row.missing.length ? ' and more' : ''}.
          </div>
        ))}
        {graph.documents_without_edges > 0 && (
          <div className="sh-hint">
            To build them for existing documents: <code>python -m backend.utils.graph_backfill</code> shows what it would do, and adding <code>--apply</code> does it.
          </div>
        )}
      </section>
    </div>
  );
};
