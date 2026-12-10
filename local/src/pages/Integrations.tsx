import React, { useState, useEffect } from 'react';
import CalendarHeadsUps from '../components/CalendarHeadsUps';
import ApiWorkbench from '../components/ApiWorkbench';
import { api, getEffectivePrincipal, isGuestPrincipal, type CalendarConnectionStatus, type GitHubTokenStatus } from '../api';
import '../pages/__styles__/SelfService.css';
import '../pages/__styles__/Integrations.css';

// Reads query params off the hash fragment (HashRouter — see local/src/main.tsx — puts the route
// after '#', so a post-redirect '?connected=google' lands in location.hash, not location.search).
// Same idiom already used by getEmbeddedMode()/Layout.tsx/Chat.tsx for embed-mode detection.
function getHashQueryParams(): URLSearchParams {
  const hashSearch = window.location.hash.includes('?') ? window.location.hash.split('?')[1] : '';
  return new URLSearchParams(window.location.search || hashSearch);
}

// The full set of scopes this connection now requests — used only to detect whether an
// already-connected account predates the Drive/Docs/Gmail expansion and needs to reconnect.
// Calendar's own scope isn't included here since a Calendar-only connection is still fully
// functional for Calendar itself; this is specifically about the newer capabilities.
const EXPANDED_SCOPES = [
  'https://www.googleapis.com/auth/drive',
  'https://www.googleapis.com/auth/documents',
  'https://www.googleapis.com/auth/gmail.readonly',
  'https://www.googleapis.com/auth/gmail.send',
];

export const IntegrationsPage: React.FC = () => {
  const principal = getEffectivePrincipal();
  const isGuest = isGuestPrincipal(principal);

  const [status, setStatus] = useState<CalendarConnectionStatus | null>(null);
  const [msStatus, setMsStatus] = useState<CalendarConnectionStatus | null>(null);
  const [msBusy, setMsBusy] = useState(false);
  const [msBanner, setMsBanner] = useState<{ success: boolean; message: string } | null>(null);
  const [loading, setLoading] = useState(true);
  const [connecting, setConnecting] = useState(false);
  const [disconnecting, setDisconnecting] = useState(false);
  const [redirectBanner, setRedirectBanner] = useState<{ success: boolean; message: string } | null>(null);
  const [githubTokenInput, setGithubTokenInput] = useState('');
  const [githubStatus, setGithubStatus] = useState<GitHubTokenStatus>({ configured: false, last4: null, github_login: null });
  const [savingToken, setSavingToken] = useState(false);
  const [tokenSaveMessage, setTokenSaveMessage] = useState<{ success: boolean; message: string } | null>(null);
  const [activeTab, setActiveTab] = useState<'google' | 'outlook' | 'github' | 'apis' | 'settings'>('google');

  const [targetDocInput, setTargetDocInput] = useState('');
  const [savingDoc, setSavingDoc] = useState(false);
  const [docSaveMessage, setDocSaveMessage] = useState<{ success: boolean; message: string } | null>(null);
  // The server only ever reports WHETHER a token is saved (and its last 4 characters), so the field
  // is never pre-filled and a saved token can't be read back out of the page.
  const refreshGitHubToken = async () => {
    try {
      setGithubStatus(await api.getGitHubToken());
    } catch (err) {
      console.error('Failed to fetch GitHub token setting:', err);
    }
  };

  const handleSaveGitHubToken = async () => {
    setSavingToken(true);
    setTokenSaveMessage(null);
    try {
      const status = await api.updateGitHubToken(githubTokenInput.trim());
      setGithubStatus(status);
      setGithubTokenInput('');
      setTokenSaveMessage({
        success: true,
        message: status.github_login ? `Verified with GitHub as ${status.github_login} and saved.` : 'GitHub token saved.',
      });
    } catch (err) {
      setTokenSaveMessage({ success: false, message: err instanceof Error && err.message ? err.message : 'Failed to save GitHub token.' });
    } finally {
      setSavingToken(false);
    }
  };

  const handleRemoveGitHubToken = async () => {
    if (!window.confirm('Remove your GitHub token? Sonic will go back to the shared server token.')) return;
    setSavingToken(true);
    setTokenSaveMessage(null);
    try {
      setGithubStatus(await api.updateGitHubToken(null));
      setGithubTokenInput('');
      setTokenSaveMessage({ success: true, message: 'GitHub token removed.' });
    } catch (err) {
      setTokenSaveMessage({ success: false, message: err instanceof Error && err.message ? err.message : 'Failed to remove GitHub token.' });
    } finally {
      setSavingToken(false);
    }
  };

  const refreshStatus = async () => {
    try {
      const result = await api.getCalendarStatus();
      setStatus(result);
    } catch (err) {
      console.error('Failed to fetch Google connection status:', err);
    }
  };

  const refreshMicrosoft = async () => {
    try {
      setMsStatus(await api.getMicrosoftStatus());
    } catch (err) {
      console.error('Failed to fetch Microsoft connection status:', err);
    }
  };

  const handleMicrosoftConnect = async () => {
    setMsBusy(true);
    setMsBanner(null);
    try {
      const { authorization_url } = await api.startMicrosoftConnection(window.location.href);
      window.location.href = authorization_url;
    } catch (err: any) {
      setMsBanner({ success: false, message: err.message || 'Failed to start the Microsoft connection.' });
      setMsBusy(false);
    }
  };

  const handleMicrosoftDisconnect = async () => {
    if (!window.confirm('Disconnect Microsoft? The assistant will no longer be able to access your Outlook mail, Outlook calendar, or OneDrive.')) return;
    setMsBusy(true);
    try {
      await api.disconnectMicrosoft();
      await refreshMicrosoft();
    } catch (err) {
      console.error('Failed to disconnect Microsoft:', err);
      setMsBanner({ success: false, message: 'Failed to disconnect Microsoft.' });
    } finally {
      setMsBusy(false);
    }
  };

  const refreshTargetDoc = async () => {
    try {
      const result = await api.getTargetDoc();
      setTargetDocInput(result.target_doc_id || '');
    } catch (err) {
      console.error('Failed to fetch target document setting:', err);
    }
  };

  useEffect(() => {
    const params = getHashQueryParams();
    if (params.get('connected') === 'google') {
      setRedirectBanner({ success: true, message: 'Google account connected successfully.' });
    } else if (params.get('calendar_error')) {
      const reason = params.get('calendar_error');
      const message =
        reason === 'access_denied'
          ? 'Google authorization was cancelled.'
          : reason === 'expired'
          ? 'That connection attempt expired — please try again.'
          : 'Could not complete the Google connection — please try again.';
      setRedirectBanner({ success: false, message });
    }

    if (params.get('connected') === 'microsoft') {
      setMsBanner({ success: true, message: 'Microsoft account connected successfully.' });
    } else if (params.get('microsoft_error')) {
      const reason = params.get('microsoft_error');
      setMsBanner({
        success: false,
        message:
          reason === 'access_denied'
            ? 'Microsoft authorization was cancelled.'
            : reason === 'expired'
            ? 'That connection attempt expired — please try again.'
            : 'Could not complete the Microsoft connection — please try again.',
      });
    }

    Promise.all([refreshStatus(), refreshMicrosoft(), refreshTargetDoc(), refreshGitHubToken()]).finally(() => setLoading(false));
  }, []);

  
  const handleConnect = async () => {
    setConnecting(true);
    setRedirectBanner(null);
    try {
      const { authorization_url } = await api.startCalendarConnection(window.location.href);
      window.location.href = authorization_url;
    } catch (err: any) {
      setRedirectBanner({ success: false, message: err.message || 'Failed to start the Google connection.' });
      setConnecting(false);
    }
  };

  const handleDisconnect = async () => {
    if (!window.confirm('Disconnect Google? The assistant will no longer be able to access your Calendar, Gmail, or Drive.')) return;
    setDisconnecting(true);
    try {
      await api.disconnectCalendar();
      await refreshStatus();
    } catch (err) {
      console.error('Failed to disconnect Google:', err);
      alert('Failed to disconnect Google.');
    } finally {
      setDisconnecting(false);
    }
  };

  const handleSaveTargetDoc = async () => {
    setSavingDoc(true);
    setDocSaveMessage(null);
    try {
      const result = await api.updateTargetDoc(targetDocInput.trim() || null);
      setTargetDocInput(result.target_doc_id || '');
      if (result.warning) {
        setDocSaveMessage({ success: false, message: result.warning });
      } else if (result.target_doc_id) {
        setDocSaveMessage({ success: true, message: 'Default document saved.' });
      } else {
        setDocSaveMessage({ success: true, message: 'Default document cleared.' });
      }
    } catch (err: any) {
      setDocSaveMessage({ success: false, message: err.message || 'Failed to save default document.' });
    } finally {
      setSavingDoc(false);
    }
  };

  if (loading) {
    return <div className="self-service-loading">Checking your connections...</div>;
  }

  const missingExpandedScopes = status?.connected
    ? EXPANDED_SCOPES.filter(scope => !(status.scopes || []).includes(scope))
    : [];

  const googlePill = isGuest
    ? { label: 'Unavailable', tone: 'muted' }
    : status?.connected
      ? missingExpandedScopes.length > 0
        ? { label: 'Needs reconnect', tone: 'warn' }
        : { label: 'Connected', tone: 'ok' }
      : { label: 'Not connected', tone: 'muted' };

  const microsoftPill = isGuest
    ? { label: 'Unavailable', tone: 'muted' }
    : msStatus?.connected
      ? { label: 'Connected', tone: 'ok' }
      : { label: 'Not connected', tone: 'muted' };

  return (
    <div className="self-service-container">
      <header className="self-service-header">
        <h1>Integrations</h1>
      </header>

      <div className="integrations-layout">
        <nav className="integrations-sidebar" aria-label="Integrations sections" data-help="integrations.tabs">
          {(['google', 'outlook', 'github', 'apis', 'settings'] as const).filter(tab => tab !== 'apis' || !isGuest).map(tab => (
            <button
              key={tab}
              type="button"
              className={`integrations-tab ${activeTab === tab ? 'active' : ''}`}
              onClick={() => setActiveTab(tab)}
            >
              {tab === 'google' ? 'Google' : tab === 'outlook' ? 'Outlook' : tab === 'github' ? 'GitHub' : tab === 'apis' ? 'APIs' : 'Settings'}
            </button>
          ))}
        </nav>
        <div className="integrations-main">
      <h2 className="integrations-group" style={{ margin: '0 0 1rem' }}>Accounts</h2>
      <div className="integrations-grid">
        {activeTab === 'google' && (
        <section className="service-card integration-card" data-help="integrations.google">
          <div className="card-badge">GOOGLE</div>
          <div className="integration-card-head">
            <h2>Google (Calendar, Gmail, Drive, Docs)</h2>
            <span className={`status-pill ${googlePill.tone}`}>{googlePill.label}</span>
          </div>
          <p className="card-description">
            Connect your Google account and Sonic can look things up for you when you ask:
          </p>
          <details className="integration-details">
            <summary>What Sonic can use, and privacy</summary>
            <ul className="card-description" style={{ margin: '0 0 0.75rem', paddingLeft: '1.2rem' }}>
              <li>Your calendar: what's coming up and when you're free.</li>
              <li>Your email: find and summarize messages.</li>
              <li>Your Drive and Docs: find and read your files.</li>
            </ul>
            <p className="card-description">
              Sonic only sends an email, adds an event, or changes a document after you approve
              that exact action. It doesn't keep a copy of your mailbox, and the connection is private
              to your account. Disconnect any time and it stops right away.{' '}
              <a href="#/privacy">Read the details</a>.
            </p>
          </details>
          {!isGuest && !status?.connected && (
            <p className="card-description">
              Google may show a notice that this app isn't verified yet. That's expected while
              Sonic is in early access: choose "Advanced", then continue.
            </p>
          )}

          {isGuest ? (
            <div className="security-warning-lockout">
              Google integrations aren't available for guest sessions — sign in with a real account to connect one.
            </div>
          ) : status?.connected ? (
            <>
              <p className="card-description">
                Connected as <strong>{status.account_email || 'your Google account'}</strong>.
              </p>
              {missingExpandedScopes.length > 0 && (
                <div className="status-banner error">
                  This connection predates Gmail/Drive/Docs access — reconnect to enable those
                  capabilities.
                  <div style={{ marginTop: '0.5rem' }}>
                    <button className="action-button" onClick={handleConnect} disabled={connecting}>
                      {connecting ? 'Redirecting to Google...' : 'Reconnect Google'}
                    </button>
                  </div>
                </div>
              )}
              <button className="action-button" onClick={handleDisconnect} disabled={disconnecting}>
                {disconnecting ? 'Disconnecting...' : 'Disconnect'}
              </button>
            </>
          ) : (
            <button className="action-button" onClick={handleConnect} disabled={connecting}>
              {connecting ? 'Redirecting to Google...' : 'Connect Google'}
            </button>
          )}

          {redirectBanner && (
            <div className={`status-banner ${redirectBanner.success ? 'success' : 'error'}`}>
              {redirectBanner.message}
            </div>
          )}
        </section>
        )}
        {!isGuest && status?.connected && activeTab === 'settings' && <CalendarHeadsUps />}

        {activeTab === 'outlook' && (
        <section className="service-card integration-card" data-help="integrations.microsoft">
          <div className="card-badge">MICROSOFT</div>
          <div className="integration-card-head">
            <h2>Microsoft (Outlook, Calendar, OneDrive)</h2>
            <span className={`status-pill ${microsoftPill.tone}`}>{microsoftPill.label}</span>
          </div>
          <details className="integration-details">
            <summary>About this connection</summary>
            <p className="card-description">
              Connect a personal Microsoft account (Outlook.com, Hotmail, Live) and Sonic can search
              and read your mail, check your calendar, and find files in OneDrive. It only sends an
              email or changes your calendar after you approve that exact action. Disconnect any time.
            </p>
          </details>
          {isGuest ? (
            <div className="security-warning-lockout">
              Microsoft isn't available for guest sessions — sign in with a real account to connect one.
            </div>
          ) : msStatus?.connected ? (
            <>
              <p className="card-description">
                Connected as <strong>{msStatus.account_email || 'your Microsoft account'}</strong>.
              </p>
              <button className="action-button" onClick={handleMicrosoftDisconnect} disabled={msBusy}>
                {msBusy ? 'Disconnecting...' : 'Disconnect'}
              </button>
            </>
          ) : (
            <button className="action-button" onClick={handleMicrosoftConnect} disabled={msBusy}>
              {msBusy ? 'Redirecting to Microsoft...' : 'Connect Microsoft'}
            </button>
          )}
          {msBanner && (
            <div className={`status-banner ${msBanner.success ? 'success' : 'error'}`}>{msBanner.message}</div>
          )}
        </section>
        )}
      </div>

      {!isGuest && <h2 className="integrations-group" style={{ margin: '1.5rem 0 0' }}>Advanced</h2>}
      <div className="integrations-grid">
        {!isGuest && activeTab === 'google' && (
          <section className="service-card integration-card" data-help="integrations.targetDoc">
            <div className="card-badge">DEFAULT DOCUMENT (OPTIONAL)</div>
            <h2>Default Document</h2>
            <p className="card-description">
              You don't need this. Sonic can find any of your Google Docs by name, create new ones, and
              change them, and you approve each change on a card first. If you'd like "add this to my
              doc" to mean one particular document without naming it, paste its URL or ID below.
            </p>

            <div className="form-group">
              <input
                type="text"
                value={targetDocInput}
                onChange={(e) => setTargetDocInput(e.target.value)}
                placeholder="https://docs.google.com/document/d/..."
                className="manifest-search-input"
                style={{ width: '100%', boxSizing: 'border-box', marginBottom: '0.5rem' }}
                
              />
            </div>
            <button className="action-button" onClick={handleSaveTargetDoc} disabled={savingDoc}>
              {savingDoc ? 'Saving...' : 'Save'}
            </button>

            {docSaveMessage && (
              <div className={`status-banner ${docSaveMessage.success ? 'success' : 'error'}`}>
                {docSaveMessage.message}
              </div>
            )}
          </section>
        )}
        {!isGuest && activeTab === 'github' && (
          <section className="service-card integration-card" data-help="integrations.github">
            <div className="card-badge">GITHUB TOKEN</div>
            <h2>GitHub Token</h2>
            <p className="card-description">
              Your own personal access token, so Sonic can read, review and open pull requests and issues on
              your repositories as you. It is verified with GitHub, stored encrypted, and never shown again after
              you save it. Without one, Sonic uses the shared server token.
            </p>

            {githubStatus.configured && (
              <div className="status-banner success">
                Token saved (ends in …{githubStatus.last4})
                {githubStatus.github_login ? ` — connected as ${githubStatus.github_login}` : ''}
              </div>
            )}

            <div className="form-group">
              <input
                type="password"
                autoComplete="off"
                spellCheck={false}
                value={githubTokenInput}
                onChange={(e) => setGithubTokenInput(e.target.value)}
                placeholder={githubStatus.configured ? 'Paste a new token to replace it' : 'ghp_… or github_pat_…'}
                className="manifest-search-input"
                style={{ width: '100%', boxSizing: 'border-box', marginBottom: '0.5rem' }}
              />
            </div>
            <button
              className="action-button"
              onClick={handleSaveGitHubToken}
              disabled={savingToken || !githubTokenInput.trim()}
            >
              {savingToken ? 'Working…' : githubStatus.configured ? 'Replace token' : 'Save token'}
            </button>
            {githubStatus.configured && (
              <button
                className="action-button"
                onClick={handleRemoveGitHubToken}
                disabled={savingToken}
                style={{ marginLeft: 8 }}
              >
                Remove
              </button>
            )}

            {tokenSaveMessage && (
              <div className={`status-banner ${tokenSaveMessage.success ? 'success' : 'error'}`}>
                {tokenSaveMessage.message}
              </div>
            )}
          </section>
        )}
        {!isGuest && activeTab === 'apis' && <ApiWorkbench />}
      </div>
        </div>
      </div>
    </div>
  );
};
