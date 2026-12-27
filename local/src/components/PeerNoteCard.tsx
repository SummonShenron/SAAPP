import type { PeerNote } from './peerNotes';

/** One message another agent passed to Sonic, with Sonic's answer. Both are drawn as plain text: the words are someone else's, so they get no links, pictures or buttons. */
export default function PeerNoteCard({ note }: { note: PeerNote }) {
  const when = new Date(note.at);
  return (
    <div className="message-bubble ai peer-note">
      <div className="message-initiated-note">
        {note.name} passed this to Sonic{Number.isNaN(when.getTime()) ? '' : ` · ${when.toLocaleString([], { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })}`}
      </div>
      <p className="peer-note-text">{note.text}</p>
      <div className="message-sender">SONIC</div>
      <p className="peer-note-text">{note.reply}</p>
    </div>
  );
}
