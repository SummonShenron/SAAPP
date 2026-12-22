import React, { useEffect, useState } from 'react';
import { getSonnetThread } from '../api';
import { LOOK_GIVE_UP_MS, LOOK_NONE, LOOK_POLL_MS, LOOK_WAITING, lookOf, type Look } from './sonnetLookLogic.ts';
import './__styles__/SonnetSecondLook.css';

/**
 * Home Sonnet's second look at a change Sonic proposes, inside that change's card (LocalEditCard). It arrives after the card: the card never waits for it, and Apply and Decline work the whole time. It is
 * advice from another model, shown as plain text, never as markup, and it never reaches Sonic's model.
 */
const SonnetSecondLook: React.FC<{ threadId: string }> = ({ threadId }) => {
  const [look, setLook] = useState<Look>({ state: 'waiting' });

  useEffect(() => {
    let gone = false;
    let timer = 0;
    const until = Date.now() + LOOK_GIVE_UP_MS;
    const ask = async () => {
      // A request that fails is asked again: only the server saying there is none, or the time running out, ends the waiting.
      const next = await getSonnetThread(threadId).then(lookOf).catch((): Look => ({ state: 'waiting' }));
      if (gone) return;
      if (next.state === 'waiting' && Date.now() < until) {
        timer = window.setTimeout(() => void ask(), LOOK_POLL_MS);
        setLook(next);
      } else {
        setLook(next.state === 'waiting' ? { state: 'none' } : next);
      }
    };
    void ask();
    return () => { gone = true; window.clearTimeout(timer); };
  }, [threadId]);

  return (
    <div className="sonnet-look" role="status">
      <div className="sonnet-look-head"><strong>Home Sonnet's second look</strong> <span>advice only</span></div>
      <div className="sonnet-look-text">{look.state === 'done' ? look.text : look.state === 'waiting' ? LOOK_WAITING : LOOK_NONE}</div>
    </div>
  );
};

export default SonnetSecondLook;
