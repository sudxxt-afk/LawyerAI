/**
 * Сумма прописью на русском — JS-порт backend/app/num2words_ru.py.
 * Та же грамматика: рубль/рубля/рублей, копейка/копейки/копеек,
 * тысяча/тысячи/тысяч (женский род), миллион/миллиард/триллион.
 * Округление копеек — half-up, как Decimal ROUND_HALF_UP в Python.
 * Возвращает null, если вход не является числом.
 */

const ONES_M = ['', 'один', 'два', 'три', 'четыре', 'пять', 'шесть', 'семь', 'восемь', 'девять']
const ONES_F = ['', 'одна', 'две', 'три', 'четыре', 'пять', 'шесть', 'семь', 'восемь', 'девять']
const TEENS = ['десять', 'одиннадцать', 'двенадцать', 'тринадцать', 'четырнадцать', 'пятнадцать', 'шестнадцать', 'семнадцать', 'восемнадцать', 'девятнадцать']
const TENS = ['', '', 'двадцать', 'тридцать', 'сорок', 'пятьдесят', 'шестьдесят', 'семьдесят', 'восемьдесят', 'девяносто']
const HUNDREDS = ['', 'сто', 'двести', 'триста', 'четыреста', 'пятьсот', 'шестьсот', 'семьсот', 'восемьсот', 'девятьсот']

// (именительный, родительный ед. 2-4, родительный мн. 5+)
type Forms = [string, string, string]
const FORMS: Record<string, Forms> = {
  ruble: ['рубль', 'рубля', 'рублей'],
  kopeck: ['копейка', 'копейки', 'копеек'],
  thousand: ['тысяча', 'тысячи', 'тысяч'],
  million: ['миллион', 'миллиона', 'миллионов'],
  billion: ['миллиард', 'миллиарда', 'миллиардов'],
  trillion: ['триллион', 'триллиона', 'триллионов'],
}

function pluralForm(n: number, forms: Forms): string {
  n = Math.abs(n) % 100
  if (n >= 11 && n <= 14) return forms[2]
  n %= 10
  if (n === 1) return forms[0]
  if (n >= 2 && n <= 4) return forms[1]
  return forms[2]
}

function triadWords(n: number, feminine: boolean): string[] {
  const ones = feminine ? ONES_F : ONES_M
  const out: string[] = []
  const h = Math.floor(n / 100)
  const rest = n % 100
  if (h) out.push(HUNDREDS[h])
  if (rest >= 10 && rest <= 19) {
    out.push(TEENS[rest - 10])
  } else {
    const t = Math.floor(rest / 10)
    const o = rest % 10
    if (t) out.push(TENS[t])
    if (o) out.push(ones[o])
  }
  return out
}

export function numberToWords(n: number): string {
  if (n === 0) return 'ноль'
  if (n < 0) return 'минус ' + numberToWords(-n)
  const scales: [number, string, boolean][] = [
    [10 ** 12, 'trillion', false],
    [10 ** 9, 'billion', false],
    [10 ** 6, 'million', false],
    [10 ** 3, 'thousand', true],
  ]
  const parts: string[] = []
  let rest = n
  for (const [value, key, feminine] of scales) {
    const triad = Math.floor(rest / value)
    rest = rest % value
    if (triad) {
      parts.push(...triadWords(triad, feminine))
      parts.push(pluralForm(triad, FORMS[key]))
    }
  }
  if (rest) parts.push(...triadWords(rest, false))
  return parts.join(' ')
}

/** Разобрать сумму строкой без float-ошибок и округлить копейки half-up. */
function parseAmount(amount: string | number): { rubles: number; kopecks: number } | null {
  const s = String(amount).trim().replace(',', '.')
  const m = /^(-?)(\d+)(?:\.(\d+))?$/.exec(s)
  if (!m) return null
  const negative = m[1] === '-'
  let rubles = parseInt(m[2], 10)
  const frac = (m[3] || '').padEnd(3, '0')
  let kopecks = parseInt(frac.slice(0, 2), 10)
  if (frac[2] >= '5') {
    kopecks += 1
    if (kopecks === 100) {
      kopecks = 0
      rubles += 1
    }
  }
  if (negative) {
    rubles = -rubles
    kopecks = -kopecks
  }
  return { rubles, kopecks }
}

/** Сумма прописью: 50000 -> «Пятьдесят тысяч рублей ноль копеек». */
export function sumToWords(amount: string | number): string | null {
  const parsed = parseAmount(amount)
  if (!parsed) return null
  const { rubles, kopecks } = parsed
  const rubWords = numberToWords(rubles)
  let result = `${rubWords} ${pluralForm(rubles, FORMS.ruble)}`
  const kopWords = numberToWords(kopecks)
  result += ` ${kopWords} ${pluralForm(kopecks, FORMS.kopeck)}`
  return result[0].toUpperCase() + result.slice(1)
}

/** Дата ISO «2026-11-28» или «28.11.2026» -> «28 ноября 2026 г.». */
export function formatRuDate(value: string): string {
  const iso = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value.trim())
  const dmy = /^(\d{1,2})\.(\d{1,2})\.(\d{4})$/.exec(value.trim())
  const months = ['января', 'февраля', 'марта', 'апреля', 'мая', 'июня', 'июля', 'августа', 'сентября', 'октября', 'ноября', 'декабря']
  if (iso) {
    const [, y, mo, d] = iso
    return `${parseInt(d, 10)} ${months[parseInt(mo, 10) - 1]} ${y} г.`
  }
  if (dmy) {
    const [, d, mo, y] = dmy
    return `${parseInt(d, 10)} ${months[parseInt(mo, 10) - 1]} ${y} г.`
  }
  return value
}
