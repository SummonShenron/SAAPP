import React, { useCallback, useEffect, useState } from 'react';
import { api, type HttpHost } from '../api';

/**
 * The hosts Sonic may send changes to (POST, PUT, PATCH, DELETE) when someone asks it to try an API. Reads (GET, HEAD, OPTIONS) go to any public host and need no entry. A change goes only to a host
 * listed here, and only after the person presses Send on a card. One list for everyone, edited here and never by a conversation (backend/utils/http_hosts.py).
 */
export const ApiHostsTab: React.FC = () => {
  const [hosts, setHosts] = useState<HttpHost[] | null>(null);
  const [most, setMost] = useState(100);
  const [host, setHost] = useState('');
  const [note, setNote] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const view = await api.getHttpHosts();
      setHosts(view.hosts);
      setMost(view.max);
      setError('');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not load the list.');
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  const add = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!host.trim() || busy) return;
    setBusy(true);
    setError('');
    try {
      await api.addHttpHost(host.trim(), note.trim());
      setHost('');
      setNote('');
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'That did not work.');
    } finally {
      setBusy(false);
    }
  };

  const remove = async (name: string) => {
    if (!window.confirm(`Take ${name} off the list? Sonic will no longer be able to send changes to it.`)) return;
    setBusy(true);
    setError('');
    try {
      await api.removeHttpHost(name);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'That did not work.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <section className="service-card sh-card">
        <div className="card-badge">{hosts ? `${hosts.length} OF ${most}` : '...'}</div>
        <h2>Hosts Sonic may send changes to</h2>
        <p className="card-description">
          When someone asks Sonic to try an API, a read (GET, HEAD, OPTIONS) goes to any public host. A change (POST, PUT, PATCH, DELETE) goes only to a host on this list, and only after the person
          presses Send on a card showing the exact request. Add a host only if it is yours, or its owner has agreed to be tested. Exact host names only: no wildcards, no address, no port. A shared host
          such as something.vercel.app is one name for many people, so think before adding one. Private and internal addresses are always refused, whatever is listed.
        </p>
        <form className="sh-row-buttons" onSubmit={event => void add(event)}>
          <input className="sh-input" type="text" value={host} placeholder="api.example.com" aria-label="Host name" onChange={event => setHost(event.target.value)} maxLength={300} />
          <input className="sh-input" type="text" value={note} placeholder="What it is (optional)" aria-label="Note" onChange={event => setNote(event.target.value)} maxLength={120} />
          <button type="submit" className="sh-btn sh-btn-primary" disabled={busy || !host.trim()}>Add</button>
        </form>
        {error && <div className="account-error" role="alert">{error}</div>}
        {!hosts ? <p className="card-description">{error ? '' : 'Loading...'}</p> : hosts.length === 0 ? (
          <p className="card-description">None yet, so Sonic can run reads but cannot send a change anywhere.</p>
        ) : (
          <ul className="sh-list">
            {hosts.map(item => (
              <li key={item.host} className="sh-row">
                <div className="sh-row-body">
                  <div className="sh-row-text">{item.host}</div>
                  {item.note && <div className="sh-row-meta">{item.note}</div>}
                  <div className="sh-row-buttons">
                    <button type="button" className="sh-btn" disabled={busy} onClick={() => void remove(item.host)}>Remove</button>
                  </div>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
};
