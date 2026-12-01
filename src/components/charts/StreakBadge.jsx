/**
 * Streak display — no emoji, clean typographic treatment.
 */
export function StreakBadge({ current = 0, best = 0 }) {
  return (
    <div className="flex items-center gap-8">
      <div>
        <div className="font-display text-5xl font-bold text-strawberry-700 dark:text-strawberry-300 leading-none">
          {current}
        </div>
        <div className="label-caps mt-2">Day streak</div>
      </div>
      {best > 0 && (
        <div className="border-l border-strawberry-200 dark:border-strawberry-800 pl-8">
          <div className="font-display text-3xl font-semibold text-[var(--color-muted)] leading-none">
            {best}
          </div>
          <div className="label-caps mt-2">Best</div>
        </div>
      )}
    </div>
  )
}
