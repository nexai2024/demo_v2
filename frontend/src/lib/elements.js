// Controls returned by Capture next. The same rules turn one control into the
// recorder selector and a readable label, so the element chips and the
// condition pick-list agree.

export const elementLabel = (el) => (el?.text || el?.aria || el?.placeholder || el?.tag || "element").slice(0, 42);

export function elementSelector(el) {
  if (!el) return "";
  if (el.selector) return el.selector;
  if (el.testid) return `[data-testid=${JSON.stringify(el.testid)}]`;
  if (el.id) return /^[A-Za-z][\w-]*$/.test(el.id) ? `#${el.id}` : `[id=${JSON.stringify(el.id)}]`;
  if (el.text) return `text=${JSON.stringify(String(el.text).slice(0, 60))}`;
  if (el.aria) return `[aria-label=${JSON.stringify(el.aria)}]`;
  return el.tag || "";
}

export function elementOptions(elements) {
  const seen = new Set();
  const out = [];
  for (const el of elements || []) {
    const selector = elementSelector(el);
    if (!selector || seen.has(selector)) continue;
    seen.add(selector);
    const label = elementLabel(el);
    out.push({ selector, label: el.tag ? `${label} · ${el.tag}` : label });
  }
  return out;
}
