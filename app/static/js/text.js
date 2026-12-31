/* User text in the browser, drawn the way the server draws it.

   `app/services/text.py` is the other half: escape everything, keep the
   line breaks in the stylesheet, and let a web address become a link.
   This builds the same result out of DOM nodes rather than a string, so
   nothing here ever goes near innerHTML and the escaping is the
   browser's own. A comment redrawn from the API therefore reads exactly
   like the one that came with the page.

   Only http and https become links. `javascript:` and `data:` stay as
   the words somebody typed, which is the whole point of the rule. */

const URL_PATTERN = /(https?:\/\/[^\s<>"']+)/gi;
const TRAILING = '.,;:!?)]}\'"';

/* Punctuation after an address belongs to the sentence, not the link —
   unless the address opened a bracket of its own. */
function splitTrailing(url) {
  let tail = '';
  let rest = url;
  while (rest.length) {
    const last = rest[rest.length - 1];
    if (!TRAILING.includes(last)) break;
    if (last === ')' && (rest.match(/\(/g) || []).length >= (rest.match(/\)/g) || []).length) break;
    tail = last + tail;
    rest = rest.slice(0, -1);
  }
  return [rest, tail];
}

/* Fill `node` with `value`, linking any address in it. Returns the node. */
export function writeText(node, value) {
  node.textContent = '';
  const text = value == null ? '' : String(value);
  const pieces = text.split(URL_PATTERN);

  pieces.forEach((piece, index) => {
    if (!piece) return;
    if (index % 2 === 0) {
      node.append(document.createTextNode(piece));
      return;
    }
    const [url, tail] = splitTrailing(piece);
    if (!url) {
      node.append(document.createTextNode(piece));
      return;
    }
    const link = document.createElement('a');
    link.href = url;
    link.rel = 'noopener noreferrer nofollow';
    link.target = '_blank';
    link.textContent = url;
    node.append(link);
    if (tail) node.append(document.createTextNode(tail));
  });

  return node;
}

/* Up to two letters for an avatar. `initials` in text.py is its twin. */
export function initials(name) {
  const words = String(name || '').split(/\s+/).filter(Boolean);
  if (!words.length) return '?';
  const last = words.length > 1 ? Array.from(words[words.length - 1])[0] : '';
  return (Array.from(words[0])[0] + last).toUpperCase();
}

/* How long since: "5m", "3h", "2d", then the date. `ago` in clock.py is its
   twin. */
export function ago(iso) {
  const when = new Date(iso);
  const minutes = Math.floor((Date.now() - when.getTime()) / 60000);
  if (minutes < 1) return 'Just now';
  if (minutes < 60) return `${minutes}m`;
  if (minutes < 24 * 60) return `${Math.floor(minutes / 60)}h`;
  if (minutes < 7 * 24 * 60) return `${Math.floor(minutes / (24 * 60))}d`;
  return when.toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' });
}
