function isCalendarDate(value) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value) || value.startsWith("0000-")) return false;
  const date = new Date(value);
  return Number.isFinite(date.valueOf()) && date.toISOString().slice(0, 10) === value;
}

export function parseHistoryScope(args) {
  const flags = args.filter(arg => arg.startsWith("--history="));
  if (!flags.length) return { args, scope: null };
  const dates = flags[0].slice("--history=".length).split("..");
  const [from, through] = dates;
  if (flags.length !== 1 || dates.length !== 2 || !dates.every(isCalendarDate) || from > through) {
    throw new Error("Use one --history=YYYY-MM-DD..YYYY-MM-DD with a valid, inclusive date range.");
  }

  const remaining = args.filter(arg => arg !== flags[0]);
  if (remaining.length && (remaining.length !== 1 || remaining[0] !== "--changed")) {
    throw new Error("Historical scope supports preview or --changed; it cannot start collection.");
  }
  return { args: remaining, scope: { from, through } };
}

export function withinHistoryScope(purchased, scope) {
  return !scope || (isCalendarDate(purchased) && purchased >= scope.from && purchased <= scope.through);
}
