/** Exact display geometry for a bounded daily series. Null amounts stay visibly absent. */
export function takingsGeometry(amounts: readonly (number | null)[]) {
  const maximum = Math.max(0, ...amounts.filter((value): value is number => value !== null));
  const minimum = Math.min(0, ...amounts.filter((value): value is number => value !== null));
  const span = maximum - minimum || 1;
  const step = 570 / Math.max(1, amounts.length);
  const gap = Math.min(14, step * 0.25);
  const baseline = 35 + (maximum / span) * 160;

  return {
    baseline,
    bars: amounts.map((amount, index) => {
      const end = amount === null ? baseline : 35 + ((maximum - amount) / span) * 160;

      return {
        x: 45 + index * step,
        width: step - gap,
        y: Math.min(end, baseline),
        height: amount === null ? null : Math.abs(end - baseline),
        showLabel:
          index % Math.max(1, Math.ceil(amounts.length / 7)) === 0 || index === amounts.length - 1,
      };
    }),
  };
}
