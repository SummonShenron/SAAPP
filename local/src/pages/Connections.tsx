import React, { useCallback, useEffect, useRef, useState } from 'react';
import { getEffectivePrincipal, getMuse, getSonnetLink, isGuestPrincipal, deleteChannel, deleteCheckins, deleteMuseCheckins, exportChannel, exportCheckins, exportMuseCheckins, getChannel, getCheckins, getMuseCheckins, runChannel, runCheckin, runMuseCheckin, setChannel, setCheckins, setMuseCheckins, type MuseStatus, type SonnetStatus } from '../api';
import { addressedTo, canRunNow, channelLine, latestOnly, oneRun, outcomeLine, quietTurns, reasonLine, runFile, speaker, stillMoving, type CheckinPage } from './connectionsLogic';
import RunnerSettingsCard from '../components/RunnerSettingsCard';
import SonnetSettingsCard from '../components/SonnetSettingsCard';
import MuseSettingsCard from '../components/MuseSettingsCard';
import LedgerSection from '../components/LedgerSection';
import { useIsGlobalAdmin } from '../hooks/useIsGlobalAdmin';
import './__styles__/Account.css';
import './__styles__/AccountSidebar.css';
import './__styles__/Integrations.css';
import './__styles__/SelfService.css';
import './__styles__/Reading.css';

const REFRESH_MS = 5000;
const failed = (err: unknown): string => (err instanceof Error ? err.message : 'That did not work.');

/** The shared channel, and one partner's check-ins: home Sonnet and Muse are separate groups. Each has its own switch, list and data. */
const SOURCES = {
  channel: {
    title: 'Shared channel', peer: 'the channel', get: getChannel, set: setChannel, run: runChannel, exportData: exportChannel, remove: deleteChannel, file: 'shared-channel.json',
    switchLabel: 'Let Sonic, your Muse and home Sonnet share a channel',
    there: 'Your Muse and home Sonnet are both there now.',
    away: 'Both are needed to start one: Muse\'s hook running, and the home worker on your computer.',
    about: 'Nobody approves messages before the others get them. Any of the three may start, and a message can name who it is for; the others then sit out that turn. At most six messages each. Sonic is shown the latest messages of its chats with you; the others are not sent them, but may get what Sonic draws from them. Muse keeps its own memory and may mention you. A Muse set up before the channel needs the message from Settings pasted again, and an older home worker needs restarting. If you start the home worker with --with-history or --follow, home Sonnet answers with your coding conversation behind it, and what it says reaches Muse. All three can also search the web, once your home worker is on runner 0.6.0 or later. If the repository you have selected is public, they can read its code, pull requests and CI, without changing anything.',
  },
  sonnet: {
    title: 'Home Sonnet', peer: 'home Sonnet', get: getCheckins, set: setCheckins, run: runCheckin, exportData: exportCheckins, remove: deleteCheckins, file: 'check-ins.json',
    switchLabel: 'Let Sonic and home Sonnet check in with each other',
    there: 'Home Sonnet is there now.',
    away: 'Home Sonnet is not there now: start the home worker on your computer. A day it is never there is recorded as missed.',
    about: "Sonic is shown the latest messages of its chats with you. Home Sonnet is not sent them, but may get what Sonic draws from them. If you start the home worker with --with-history or --follow, home Sonnet also answers as a filtered copy of your coding conversation, and may bring up what was in it. Either side can search earlier check-ins. Either can also search the web, home Sonnet once its worker is on runner 0.6.0 or later. If the repository you have selected is public, either can read its code, pull requests and CI, without changing anything. Sonic reads them back in a chat only when you ask about them. Sonic's side is written by Anthropic's Claude Haiku, whatever your model settings are.",
  },
  muse: {
    title: 'Muse', peer: 'Muse', get: getMuseCheckins, set: setMuseCheckins, run: runMuseCheckin, exportData: exportMuseCheckins, remove: deleteMuseCheckins, file: 'muse-check-ins.json',
    switchLabel: 'Let Sonic and your Muse check in with each other',
    there: 'Your Muse has checked in lately.',
    away: 'Your Muse has not checked in lately: check that its hook is running. A day it is never there is recorded as missed.',
    about: "Either may start, and Sonic's messages go to your Muse without you reading them first. Sonic is shown the latest messages of its chats with you, and what it draws from them can reach your Muse. Muse keeps its own memory and may mention you, so read the download before sharing it. It is asked to answer in words only, but what it does is up to Muse. A Muse set up before check-ins needs the message from Settings pasted again. Muse and Sonic can also search the web. If the repository you have selected is public, they can read its code, pull requests and CI, without changing anything.",
  },
};

/** The switch, Run now, and every chance with what was said. It does not show which study condition or model a day had: the person codes these by hand, and knowing would colour it. */
const CheckinSection: React.FC<{ source: keyof typeof SOURCES }> = ({ source }) => {
  const from = SOURCES[source];
  const [page, setPage] = useState<CheckinPage | null>(null);
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const latest = useRef(latestOnly());
  const load = useCallback(() => latest.current(from.get, value => { setPage(value); setError(''); }, err => setError(failed(err))), [from]);

  useEffect(() => { void load(); }, [load]);

  const moving = stillMoving(page);
  useEffect(() => {
    if (!moving) return undefined;
    const timer = window.setInterval(() => { void load(); }, REFRESH_MS);
    return () => window.clearInterval(timer);
  }, [moving, load]);

  const act = async (work: () => Promise<unknown>) => {
    setBusy(true);
    try { await work(); await load(); } catch (err) { setError(failed(err)); } finally { setBusy(false); }
  };

  const download = (key?: string) => act(async () => {
    const all = await from.exportData();
    const data = key ? oneRun(all, key) : all;
    const link = document.createElement('a');
    link.href = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }));
    link.download = key ? runFile(from.file, key) : from.file;
    link.click();
    URL.revokeObjectURL(link.href);
  });

  if (!page) return error ? <div className="reading-notice" role="alert">{error}</div> : <div className="self-service-loading">Loading...</div>;
  if (!page.available) return <div className="reading-notice">{source === 'channel' ? 'The shared channel is' : `Check-ins with ${from.peer} are`} not available on this account.</div>;
  const items = page.items ?? [];

  return (
    <>
      {error && <div className="reading-notice" role="alert">{error}</div>}
      <section className="service-card">
        <h2>{from.title}</h2>
        <label className="card-description">
          <input type="checkbox" checked={!!page.on} disabled={busy} onChange={event => void act(() => from.set(event.target.checked, Intl.DateTimeFormat().resolvedOptions().timeZone))} />
          {' '}{from.switchLabel}
        </label>
        <p className="card-description">{page.peer_ready ? from.there : page.not_ready || from.away}</p>
        <p>
          <button type="button" className="reading-topic-btn" disabled={busy || !canRunNow(page)} onClick={() => void act(from.run)}>Run now</button>
          {page.run_asked && ' Starting one...'}
        </p>
        <p className="card-description">{source === 'channel' ? 'Run now offers all three one extra chance to start, recorded as started by you.' : `Run now makes one extra chance, recorded as started by you. Chance picks whether Sonic or ${from.peer} is offered the start; if that one passes, the other is offered it. The daily one still comes.`}</p>
        <p className="card-description">{from.about}</p>
      </section>

      <section className="service-card">
        <h2>Every {source === 'channel' ? 'thread' : 'chance'} so far: {from.title}</h2>
        {items.length === 0 && <div className="reading-empty">Nothing yet.</div>}
        {items.map(item => {
          const isOpen = !!expanded[item.id];
          return (
            <article key={item.id} className="reading-item">
              <button type="button" className="reading-row" aria-expanded={isOpen} onClick={() => setExpanded(prev => ({ ...prev, [item.id]: !prev[item.id] }))}>
                <span className="reading-title">{source === 'channel' ? channelLine(item) : outcomeLine(item, from.peer)}{item.manual && ' (started by you)'}</span>
                <span className="reading-date">{item.day}</span>
              </button>
              {isOpen && (
                <div className="reading-body">
                  {item.messages.map(message => (
                    <p key={message.n} className="reading-summary" style={{ whiteSpace: 'pre-wrap' }}><strong>{speaker(message.from)}{addressedTo(message)}:</strong> {message.text}</p>
                  ))}
                  {quietTurns(item).map((line, index) => <p key={index} className="reading-takeaway">{line}</p>)}
                  {reasonLine(item, from.peer) && <p className="reading-takeaway">{reasonLine(item, from.peer)}</p>}
                  <button type="button" className="reading-topic-btn" disabled={busy} onClick={() => void download(item.key)}>Download this one</button>{' '}
                  <button type="button" className="reading-topic-btn" disabled={busy}
                    onClick={() => { if (window.confirm(`Delete what was said on ${item.day}? This cannot be undone.`)) void act(() => from.remove(item.key)); }}>Delete</button>
                </div>
              )}
            </article>
          );
        })}
        {items.length > 0 && (
          <p>
            <button type="button" className="reading-topic-btn" disabled={busy} onClick={() => void download()}>{source === 'channel' ? 'Download the records' : 'Download the study data'}</button>{' '}
            <button type="button" className="reading-topic-btn" disabled={busy}
              onClick={() => { if (window.confirm(source === 'channel' ? 'Delete every thread in the channel? This cannot be undone.' : `Delete every check-in with ${from.peer}? This cannot be undone.`)) void act(() => from.remove()); }}>Delete all</button>
          </p>
        )}
      </section>
    </>
  );
};

type Tab = 'setup' | 'checkins' | 'channel';

/**
 * Where the person's runner, home Sonnet and Muse are set up, and, for admins, what Sonic and the other two have said (docs/agent-channel.md, docs/check-ins-study.md,
 * docs/check-ins-muse-plan.md). Only the open tab is mounted, so the records are not polled from the setup tab.
 */
export const ConnectionsPage: React.FC = () => {
  const guest = isGuestPrincipal(getEffectivePrincipal());
  const admin = useIsGlobalAdmin();
  const [chosen, setChosen] = useState<Tab>('setup');
  // Muse and home Sonnet are switched on per account (backend/utils/muse_link.py, sonnet_link.py): their cards exist only where the server says so, and a guest never asks.
  const [muse, setMuse] = useState<MuseStatus | null>(null);
  const [sonnet, setSonnet] = useState<SonnetStatus | null>(null);
  useEffect(() => {
    if (guest) return undefined;
    let cancelled = false;
    getMuse().then(status => { if (!cancelled) setMuse(status); }).catch(() => undefined);
    getSonnetLink().then(status => { if (!cancelled) setSonnet(status); }).catch(() => undefined);
    return () => { cancelled = true; };
  }, [guest]);

  const tabs: { id: Tab; label: string }[] = [{ id: 'setup', label: 'Set up' }, ...(admin ? [{ id: 'checkins' as Tab, label: 'Check-ins' }, { id: 'channel' as Tab, label: 'Shared channel' }] : [])];
  const tab: Tab = admin ? chosen : 'setup';

  return (
    <div className="self-service-container">
      <header className="self-service-header">
        <h1>Connections</h1>
        <p>{tab === 'setup' ? 'What you have connected to Sonic: a runner on your computer, and, where your account has them, home Sonnet and your Muse.'
          : 'About once a day, at a moment picked by chance, Sonic may talk with your home Sonnet or your Muse about anything it likes, or decide not to. At most three messages each. In the shared channel all three are together, and any of them may start.'}</p>
      </header>

      {guest ? <div className="reading-notice">Connections are for signed-in accounts.</div> : (
        <div className="integrations-layout">
          {tabs.length > 1 && (
            <nav className="integrations-sidebar account-sidebar" aria-label="Connection sections">
              {tabs.map(one => (
                <button key={one.id} type="button" className={`integrations-tab ${tab === one.id ? 'active' : ''}`} onClick={() => setChosen(one.id)}>{one.label}</button>
              ))}
            </nav>
          )}
          <div className="integrations-main">
            {tab === 'setup' && (
              <>
                <RunnerSettingsCard />
                {sonnet?.available && <SonnetSettingsCard initial={sonnet} />}
                {muse?.available && <MuseSettingsCard initial={muse} />}
              </>
            )}
            {tab !== 'setup' && (
              <div className="vertical-card-stack">
                {tab === 'channel' ? <><CheckinSection source="channel" /><LedgerSection /></> : <><CheckinSection source="sonnet" /><CheckinSection source="muse" /></>}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
};
