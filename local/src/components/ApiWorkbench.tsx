import React, { useCallback, useEffect, useState } from 'react';
import { api, type ApiSavedRequest, type ApiVariable } from '../api';

/**
 * The person's own workbench for Sonic's request tool (backend/utils/api_collection.py): variables used in requests as {{name}}, and the requests Sonic saved for them.
 * A secret (an API key or token) is set only here, never in a chat: it is stored encrypted, sent only to the one host given, and never shown again, to them or to Sonic.
 */
const ApiWorkbench: React.FC = () => {
  const [variables, setVariables] = useState<ApiVariable[] | null>(null);
  const [saved, setSaved] = useState<ApiSavedRequest[]>([]);
  const [limits, setLimits] = useState({ variables: 50, saved: 100 });
  const [name, setName] = useState('');
  const [value, setValue] = useState('');
  const [secret, setSecret] = useState(false);
  const [host, setHost] = useState('');
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ success: boolean; text: string } | null>(null);

  const load = useCallback(async () => {
    try {
      const view = await api.getApiWorkbench();
      setVariables(view.variables);
      setSaved(view.saved);
      setLimits({ variables: view.max_variables, saved: view.max_saved });
    } catch (err) {
      setMessage({ success: false, text: err instanceof Error ? err.message : 'Could not load your API settings.' });
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  const save = async (event: React.FormEvent) => {
    event.preventDefault();
    if (busy || !name.trim() || !value || (secret && !host.trim())) return;
    setBusy(true);
    setMessage(null);
    try {
      const record = await api.setApiVariable(name.trim(), value, secret, secret ? host.trim() : '');
      setName('');
      setValue('');
      setHost('');
      setMessage({ success: true, text: record.secret ? `Saved the secret {{${record.name}}}. It is sent only to ${record.host}.` : `Saved {{${record.name}}}.` });
      await load();
    } catch (err) {
      setMessage({ success: false, text: err instanceof Error ? err.message : 'That did not work.' });
    } finally {
      setBusy(false);
    }
  };

  const remove = async (kind: 'variable' | 'request', itemName: string) => {
    const what = kind === 'variable' ? `the variable {{${itemName}}}` : `the saved request "${itemName}"`;
    if (!window.confirm(`Remove ${what}? This cannot be undone.`)) return;
    setBusy(true);
    setMessage(null);
    try {
      if (kind === 'variable') await api.removeApiVariable(itemName);
      else await api.removeApiSavedRequest(itemName);
      await load();
    } catch (err) {
      setMessage({ success: false, text: err instanceof Error ? err.message : 'That did not work.' });
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <section className="service-card integration-card" data-help="integrations.apis">
        <div className="card-badge">{variables ? `${variables.length} OF ${limits.variables} VARIABLES` : 'VARIABLES'}</div>
        <h2>API variables and secrets</h2>
        <p className="card-description">
          When Sonic sends a request for you, it can use these as <code>{'{{name}}'}</code>, for example <code>{'{{base_url}}/pets'}</code>. Mark a value
          as secret for an API key or token: it is stored encrypted, sent only to the one host you give, and never shown again, to you or to Sonic. Use
          it as <code>{'Authorization: Bearer {{name}}'}</code>. Never paste a secret into a chat.
        </p>
        <form onSubmit={event => void save(event)}>
          <div className="form-group">
            <input className="manifest-search-input" type="text" value={name} onChange={event => setName(event.target.value)} placeholder="name, like base_url or github_token"
              aria-label="Variable name" maxLength={40} style={{ width: '100%', boxSizing: 'border-box', marginBottom: '0.5rem' }} />
            <input className="manifest-search-input" type={secret ? 'password' : 'text'} autoComplete="off" spellCheck={false} value={value} onChange={event => setValue(event.target.value)}
              placeholder={secret ? 'the secret value' : 'value'} aria-label="Value" maxLength={4000} style={{ width: '100%', boxSizing: 'border-box', marginBottom: '0.5rem' }} />
            <label style={{ display: 'block', marginBottom: '0.5rem' }}>
              <input type="checkbox" checked={secret} onChange={event => setSecret(event.target.checked)} /> This is a secret (an API key, token or password)
            </label>
            {secret && (
              <input className="manifest-search-input" type="text" value={host} onChange={event => setHost(event.target.value)} placeholder="the only host it is sent to, like api.github.com"
                aria-label="Host the secret is sent to" maxLength={300} style={{ width: '100%', boxSizing: 'border-box', marginBottom: '0.5rem' }} />
            )}
          </div>
          <button type="submit" className="action-button" disabled={busy || !name.trim() || !value || (secret && !host.trim())}>
            {busy ? 'Working…' : secret ? 'Save secret' : 'Save variable'}
          </button>
        </form>
        {message && <div className={`status-banner ${message.success ? 'success' : 'error'}`} role={message.success ? 'status' : 'alert'}>{message.text}</div>}
        {variables && variables.length > 0 && (
          <ul className="api-workbench-list">
            {variables.map(item => (
              <li key={item.name}>
                <code>{`{{${item.name}}}`}</code>{' '}
                {item.secret ? <span>secret, sent only to {item.host}</span> : <span title={item.value}>= {(item.value ?? '').length > 80 ? `${(item.value ?? '').slice(0, 77)}...` : item.value}</span>}
                {item.source === 'response' && <span className="api-workbench-source"> (saved from a response)</span>}
                {item.source === 'sonic' && <span className="api-workbench-source"> (set by Sonic)</span>}
                <button type="button" className="action-button" style={{ marginLeft: 8 }} disabled={busy} onClick={() => void remove('variable', item.name)}>Remove</button>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="service-card integration-card">
        <div className="card-badge">{`${saved.length} OF ${limits.saved} SAVED`}</div>
        <h2>Saved requests</h2>
        <p className="card-description">
          Ask Sonic to save a request by name ("save that as create pet"), then run it again later. A saved request that changes something still shows you a card before it is sent.
        </p>
        {saved.length === 0 ? <p className="card-description">None yet.</p> : (
          <ul className="api-workbench-list">
            {saved.map(item => (
              <li key={item.name}>
                <strong>{item.name}</strong>: <code>{item.method} {item.url}</code>
                {item.checks.length > 0 && <span className="api-workbench-source"> ({item.checks.length} {item.checks.length === 1 ? 'check' : 'checks'})</span>}
                <button type="button" className="action-button" style={{ marginLeft: 8 }} disabled={busy} onClick={() => void remove('request', item.name)}>Remove</button>
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
};

export default ApiWorkbench;
