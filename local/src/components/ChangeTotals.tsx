import { totalParts } from './changesLogic';
import './__styles__/ChangesBlade.css';

export default function ChangeTotals({ text }: { text: string }) {
  return <>{totalParts(text).map((part, index) => part.tone ? <span key={index} className={part.tone === 'add' ? 'cb-plus' : 'cb-minus'}>{part.text}</span> : part.text)}</>;
}
