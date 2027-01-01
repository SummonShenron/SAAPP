/** The order a reply's cards were shown in, so that they are drawn as they happened and not by their kind (pages/Chat.tsx). */

export function noteCard(order: string[] | undefined, key: string): string[] {
  return order?.includes(key) ? order : [...(order ?? []), key];
}

/** `cards` in the order their keys were noted. One that was never noted goes after them, in the order given. */
export function inArrivalOrder<T extends { key: string }>(cards: T[], order: string[] | undefined): T[] {
  const place = (key: string) => {
    const at = order ? order.indexOf(key) : -1;
    return at < 0 ? Number.MAX_SAFE_INTEGER : at;
  };
  return [...cards].sort((a, b) => place(a.key) - place(b.key));
}
