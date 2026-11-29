/** Russian plural form: plural(1, ['день', 'дня', 'дней']) → 'день',
 *  plural(2, …) → 'дня', plural(5, …) → 'дней', plural(21, …) → 'день'.
 *  Handles the 11–14 exception that a naive `n === 1 / n < 5` check gets
 *  wrong (21 день, 22 дня, 25 дней). */
export function plural(n: number, forms: [string, string, string]): string {
  const m = Math.abs(n) % 100
  const d = m % 10
  if (m > 10 && m < 20) return forms[2]
  if (d > 1 && d < 5) return forms[1]
  if (d === 1) return forms[0]
  return forms[2]
}

/** Local (MSK wall-clock) date as YYYY-MM-DD. `toISOString()` is UTC,
 *  so near midnight in Moscow it returns yesterday's date. */
export function localIsoDate(d = new Date()): string {
  const y = d.getFullYear()
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  return `${y}-${m}-${day}`
}
