import { useEffect, useMemo, useRef, useState } from 'react'
import { useLang, useT } from '../../i18n'
import { fmtHour } from '../../lib/time'
import {
  NO_BAND, bandHours, emptyGrid, paint, presetGrid, removeBand, uncoveredHours, type Band, type Grid, type GridPreset,
} from './model'

const MAX_BANDS = 6
const LETTERS = 'ABCDEF'
const PRESET_KEY = { single: 'prices.grid.preset.single', dayNight: 'prices.grid.preset.dayNight', weekend: 'prices.grid.preset.weekend' } as const

/**
 * Éditeur de grille horaire : on définit des plages (nom + prix), puis on les « peint » sur la semaine (7 jours x 24 heures).
 * Rien n'est supposé : heures pleines / creuses, jour / nuit, semaine / week-end sont de simples exemples de départ. La grille doit être entièrement
 * remplie (168 heures) : un trou de prix serait un coût inconnu.
 */
export function PriceGrid({ bands, grid, onChange, unit, currencySymbol }: {
  bands: Band[]
  grid: Grid
  onChange: (next: { bands: Band[]; grid: Grid }) => void
  unit: string
  currencySymbol: string
}) {
  const t = useT()
  const { locale } = useLang()
  const [brush, setBrush] = useState(0)
  const drag = useRef<{ band: number } | null>(null)
  const gridRef = useRef(grid)
  gridRef.current = grid
  const bandsRef = useRef(bands)
  bandsRef.current = bands

  const dayNames = useMemo(() => {
    const f = new Intl.DateTimeFormat(locale, { weekday: 'short', timeZone: 'UTC' })
    return Array.from({ length: 7 }, (_, i) => f.format(new Date(Date.UTC(2024, 0, 1 + i))))
  }, [locale])

  useEffect(() => {
    const up = () => { drag.current = null }
    window.addEventListener('pointerup', up)
    window.addEventListener('pointercancel', up)
    return () => { window.removeEventListener('pointerup', up); window.removeEventListener('pointercancel', up) }
  }, [])

  const hours = bandHours(grid, bands.length)
  const missing = uncoveredHours(grid)
  const put = (days: number[], h0: number, h1: number, band: number) => onChange({ bands: bandsRef.current, grid: paint(gridRef.current, days, h0, h1, band) })

  function addBand(): number {
    const index = bands.length
    onChange({ bands: [...bands, { name: t('prices.grid.bandDefault', { letter: LETTERS[index] }), price: '' }], grid })
    setBrush(index)
    return index
  }

  function applyPreset(p: GridPreset) {
    const { grid: g, count } = presetGrid(p)
    const names: Record<GridPreset, string[]> = {
      single: [t('prices.grid.all')],
      dayNight: [t('prices.grid.day'), t('prices.grid.night')],
      weekend: [t('prices.grid.weekdays'), t('prices.grid.weekend')],
    }
    const next: Band[] = Array.from({ length: count }, (_, i) => ({ name: names[p][i], price: bands[i]?.price ?? '' }))
    onChange({ bands: next, grid: g })
    setBrush(0)
  }

  function remove(bi: number) {
    onChange({ bands: bands.filter((_, i) => i !== bi), grid: removeBand(grid, bi) })
    setBrush(Math.max(0, Math.min(brush, bands.length - 2)))
  }

  const setBand = (bi: number, patch: Partial<Band>) => onChange({ bands: bands.map((b, i) => (i === bi ? { ...b, ...patch } : b)), grid })
  const cls = (v: number) => (v === NO_BAND ? 'is-empty' : `band-${v % MAX_BANDS}`)

  return (
    <div className="price-grid">
      <div className="pg-presets" role="group" aria-label={t('prices.grid.presets')}>
        <span className="muted">{t('prices.grid.start')}</span>
        {(['single', 'dayNight', 'weekend'] as const).map((p) => (
          <button key={p} type="button" className="btn btn-small" onClick={() => applyPreset(p)}>{t(PRESET_KEY[p])}</button>
        ))}
        {grid.some((r) => r.some((v) => v !== NO_BAND)) && (
          <button type="button" className="link-btn" onClick={() => onChange({ bands, grid: emptyGrid() })}>{t('prices.grid.clear')}</button>
        )}
      </div>

      <ul className="pg-bands" aria-label={t('prices.grid.bands')}>
        {bands.map((b, bi) => (
          <li key={bi} className={`pg-band band-${bi % MAX_BANDS}${brush === bi ? ' is-brush' : ''}`}>
            <button type="button" className="pg-pick" aria-pressed={brush === bi} onClick={() => setBrush(bi)} title={t('prices.grid.pick')}>
              <span className="pg-letter" aria-hidden="true">{LETTERS[bi]}</span>
              <span className="sr-only">{t('prices.grid.pick')}</span>
            </button>
            <input className="pg-name" value={b.name} maxLength={40} aria-label={t('prices.grid.bandName')} onChange={(e) => setBand(bi, { name: e.target.value })} />
            <span className="refill-input pg-price">
              <input inputMode="decimal" autoComplete="off" value={b.price} aria-label={t('prices.grid.bandPrice', { name: b.name })}
                onChange={(e) => setBand(bi, { price: e.target.value })} />
              <span className="refill-unit">{currencySymbol}/{unit}</span>
            </span>
            <span className="pg-hours muted">{t('prices.grid.hours', { n: hours[bi] ?? 0 })}</span>
            <button type="button" className="icon-btn pg-x" onClick={() => remove(bi)} aria-label={t('prices.grid.removeBand', { name: b.name })}>×</button>
          </li>
        ))}
        {bands.length < MAX_BANDS && (
          <li><button type="button" className="btn btn-small" onClick={addBand}>{t('prices.grid.addBand')}</button></li>
        )}
      </ul>

      {bands.length > 0 && (
        <>
          <p className="muted pg-help">{t('prices.grid.help', { name: brush >= 0 && bands[brush] ? bands[brush].name : t('prices.grid.eraser') })}</p>
          <div className="pg-scroll">
            <table className="pg-table" role="grid" aria-label={t('prices.grid.table')}>
              <thead>
                <tr>
                  <th aria-hidden="true" />
                  {Array.from({ length: 24 }, (_, h) => (
                    <th key={h} scope="col" className={h % 3 === 0 ? 'is-tick' : ''}>
                      <button type="button" className="pg-head" tabIndex={-1} onClick={() => put([0, 1, 2, 3, 4, 5, 6], h, h + 1, brush)} aria-label={t('prices.grid.fillHour', { hour: fmtHour(h) })}>
                        {h % 3 === 0 ? h : ''}
                      </button>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {dayNames.map((day, d) => (
                  <tr key={d}>
                    <th scope="row"><button type="button" className="pg-head pg-day" onClick={() => put([d], 0, 24, brush)} aria-label={t('prices.grid.fillDay', { day })}>{day}</button></th>
                    {grid[d].map((v, h) => (
                      <td key={h}
                        className={`pg-cell ${cls(v)}`}
                        onPointerDown={(e) => { e.preventDefault(); drag.current = { band: brush }; put([d], h, h + 1, brush) }}
                        onPointerEnter={() => { if (drag.current) put([d], h, h + 1, drag.current.band) }}>
                        <button type="button" tabIndex={d === 0 && h === 0 ? 0 : -1} className="pg-cellbtn"
                          aria-label={`${day} ${fmtHour(h)} : ${v === NO_BAND ? t('prices.grid.none') : bands[v]?.name ?? ''}`}
                          onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); put([d], h, h + 1, brush) } }}>
                          {v === NO_BAND ? '' : LETTERS[v]}
                        </button>
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="pg-foot">
            <button type="button" className={`btn btn-small${brush === NO_BAND ? ' is-on' : ''}`} aria-pressed={brush === NO_BAND}
              onClick={() => setBrush(NO_BAND)}>{t('prices.grid.eraser')}</button>
            <span className={missing === 0 ? 'pg-ok' : 'pg-missing'} role="status">
              {missing === 0 ? t('prices.grid.complete') : t('prices.grid.missing', { n: missing })}
            </span>
          </div>
        </>
      )}
    </div>
  )
}
