/**
 * Symboles techniques, dessinés pour flowmon dans l'esprit des normes de schémas : ISO 10628-2 / ISO 14617 (procédés), ISA-5.1 (instruments),
 * IEC 60617 (électricité). Ce ne sont pas des copies certifiées conformes. Ils ont la même signature que les pictogrammes Lucide, dans une
 * grille de 24 x 24, et portent le préfixe « tech- » dans le fichier d'usine (ex. `display: { icon: tech-tank }`).
 * Le corps d'un symbole est rempli par `--sym-fill` (transparent par défaut ; couleur du fond sur le schéma, pour cacher les lignes derrière).
 */
import type { LucideIcon, LucideProps } from 'lucide-react'
import { forwardRef, useId, type ReactNode } from 'react'
import type { TKey } from '../i18n/core'

interface TechSymbolDef {
  label: TKey
  draw: ReactNode
  /** Intérieur de la cuve (tracé fermé) : zone que le niveau remplit. */
  tank?: string
}

const FILL = 'var(--sym-fill, none)'
const body = (d: string) => <path d={d} fill={FILL} />
const ring = <circle cx="12" cy="12" r="9.5" fill={FILL} />
const text = (s: string, y = 15.1, size = 8.5) => (
  <text x="12" y={y} textAnchor="middle" fontSize={size} fontWeight="600" fontFamily="system-ui, sans-serif" fill="currentColor" stroke="none">{s}</text>
)
const instrument = (label: TKey, letters: string): TechSymbolDef => ({ label, draw: <>{ring}{text(letters)}</> })

const TANK = 'M4 6.5Q12 1.5 20 6.5V21.5H4Z'
const CONE_ROOF = 'M4 8L12 2.5L20 8V21.5H4Z'
const HORIZONTAL = 'M5.5 5.5H18.5C23 5.5 23 18.5 18.5 18.5H5.5C1 18.5 1 5.5 5.5 5.5Z'
const VESSEL = 'M5.5 7C5.5 .8 18.5 .8 18.5 7V17C18.5 23.2 5.5 23.2 5.5 17Z'
const SILO = 'M4 2.5H20V12.5L14 21.5H10L4 12.5Z'
const FLAME = 'M12 9C16.5 13.5 15.5 18.5 12 18.5C8.5 18.5 7.5 13.5 12 9Z'
const PIPE_ARROW = 'M4 3.5L21 12L4 20.5Z'

export interface SymbolGroup { label: TKey; symbols: Record<string, TechSymbolDef> }

/** Symboles d'équipements, par famille : c'est l'ordre du choix dans la fiche d'édition. */
export const EQUIPMENT_SYMBOLS: SymbolGroup[] = [
  { label: 'symbols.group.storage', symbols: {
    'tech-tank': { label: 'symbol.tank', tank: TANK, draw: body(TANK) },
    'tech-tank-cone': { label: 'symbol.tankCone', tank: CONE_ROOF, draw: body(CONE_ROOF) },
    'tech-tank-open': { label: 'symbol.tankOpen', tank: 'M3 6V20.5H21V6Z', draw: <>{body('M3 4V20.5H21V4')}</> },
    'tech-tank-horizontal': { label: 'symbol.tankHorizontal', tank: HORIZONTAL, draw: body(HORIZONTAL) },
    'tech-vessel': { label: 'symbol.vessel', tank: VESSEL, draw: body(VESSEL) },
    'tech-vacuum': { label: 'symbol.vacuum', tank: VESSEL, draw: <>{body(VESSEL)}<path d="M8.7 9L12 16L15.3 9" /></> },
    'tech-steam-accumulator': { label: 'symbol.steamAccumulator', tank: HORIZONTAL, draw: <>{body(HORIZONTAL)}<path d="M2.6 13H21.4M8 10.5V7.5M12 10.5V7.5M16 10.5V7.5" /></> },
    'tech-silo': { label: 'symbol.silo', tank: SILO, draw: body(SILO) },
    'tech-pile': { label: 'symbol.pile', tank: 'M2 20.5L12 6L22 20.5Z', draw: body('M2 20.5L12 6L22 20.5Z') },
  } },
  { label: 'symbols.group.machines', symbols: {
    'tech-equipment': { label: 'symbol.equipment', draw: body('M3 4.5H21V19.5H3Z') },
    'tech-pump': { label: 'symbol.pump', draw: <>{ring}<path d="M12 2.5L21.5 12L12 21.5" /></> },
    'tech-compressor': { label: 'symbol.compressor', draw: <>{ring}<path d="M5.6 5L20.6 8M5.6 19L20.6 16" /></> },
    'tech-fan': { label: 'symbol.fan', draw: <>{ring}<path d="M12 12C7 4 17 4 12 12C7 20 17 20 12 12" /></> },
    'tech-motor': { label: 'symbol.motor', draw: <>{ring}{text('M')}</> },
    'tech-mixer': { label: 'symbol.mixer', tank: VESSEL, draw: <>{body(VESSEL)}<path d="M12 .8V15.5M8.5 13.5L15.5 17.5M8.5 17.5L15.5 13.5" /></> },
    'tech-press': { label: 'symbol.press', draw: <>{body('M3 2.5H21V21.5H3Z')}<path d="M12 2.5V8M6.5 8H17.5V11.5H6.5ZM6.5 14.5H17.5V18H6.5Z" /></> },
    'tech-conveyor': { label: 'symbol.conveyor', draw: <>{body('M5 8.5H19C23.5 8.5 23.5 15.5 19 15.5H5C.5 15.5 .5 8.5 5 8.5Z')}<circle cx="5" cy="12" r="1.6" /><circle cx="19" cy="12" r="1.6" /></> },
  } },
  { label: 'symbols.group.heat', symbols: {
    'tech-boiler': { label: 'symbol.boiler', draw: <>{body('M3.5 21.5V8.5L12 2.5L20.5 8.5V21.5Z')}<path d={FLAME} /></> },
    'tech-heat-exchanger': { label: 'symbol.heatExchanger', draw: <>{ring}<path d="M.5 12H7L10 7L14 17L17 12H23.5" /></> },
    'tech-cooling-tower': { label: 'symbol.coolingTower', draw: <>{body('M7 2.5H17C15.5 9 17 15 20.5 21.5H3.5C7 15 8.5 9 7 2.5Z')}<path d="M9 9.5H15M9 9.5L8 12.5M12 9.5V12.5M15 9.5L16 12.5" /></> },
    'tech-heating-element': { label: 'symbol.heatingElement', draw: <>{body('M2 8H22V16H2Z')}<path d="M7 8V16M12 8V16M17 8V16" /></> },
  } },
  { label: 'symbols.group.network', symbols: {
    'tech-filter': { label: 'symbol.filter', draw: <>{body('M3 4H21V20H3Z')}<path d="M12 4V20" strokeDasharray="2.4 2" /></> },
    'tech-softener': { label: 'symbol.softener', draw: <>{body(VESSEL)}<path d="M5.5 8.5H18.5M5.5 16H18.5M5.5 8.5L18.5 16M18.5 8.5L5.5 16" /></> },
    'tech-reverse-osmosis': { label: 'symbol.reverseOsmosis', draw: <>{body('M2 6H22V18H2Z')}<path d="M2 18L22 6" /></> },
    'tech-manifold': { label: 'symbol.manifold', draw: <>{body('M1.5 9.5H22.5V14.5H1.5Z')}<path d="M6 14.5V20M12 14.5V20M18 14.5V20M12 9.5V4" /></> },
    'tech-valve': { label: 'symbol.valve', draw: body('M2 6.5L22 17.5V6.5L2 17.5Z') },
    'tech-valve-motor': { label: 'symbol.valveMotor', draw: <>{body('M2 11L22 21V11L2 21Z')}<path d="M12 16V8.6" /><circle cx="12" cy="5" r="3.6" fill={FILL} />{text('M', 7, 5.5)}</> },
    'tech-check-valve': { label: 'symbol.checkValve', draw: <>{body('M3 6V18L21 6V18')}<circle cx="3" cy="6" r="1.6" fill="currentColor" stroke="none" /></> },
    'tech-well': { label: 'symbol.well', draw: <>{body('M8.5 3H15.5V21.5H8.5Z')}<path d="M2 7H8.5M15.5 7H22M12 18V8M9.9 10.5L12 8L14.1 10.5" /></> },
  } },
  { label: 'symbols.group.electricity', symbols: {
    'tech-transformer': { label: 'symbol.transformer', draw: <><circle cx="8.5" cy="12" r="6.5" fill={FILL} /><circle cx="15.5" cy="12" r="6.5" /></> },
    'tech-switchboard': { label: 'symbol.switchboard', draw: <><path d="M2 4H22V21H2Z" fill={FILL} stroke="none" /><path d="M2 5H22M2 4H22M6 5V21M12 5V21M18 5V21M4.5 11.5L7.5 14.5M7.5 11.5L4.5 14.5M10.5 11.5L13.5 14.5M13.5 11.5L10.5 14.5M16.5 11.5L19.5 14.5M19.5 11.5L16.5 14.5" /></> },
    'tech-solar': { label: 'symbol.solar', draw: <>{body('M2 9.5H22V21.5H2Z')}<path d="M2 9.5L12 15.5L22 9.5M6 1.5L8.5 6.5M8.7 4.3L8.5 6.5L6.6 5.4M12 1.5L14.5 6.5M14.7 4.3L14.5 6.5L12.6 5.4" /></> },
    'tech-generator': { label: 'symbol.generator', draw: <>{ring}{text('G')}</> },
    'tech-breaker': { label: 'symbol.breaker', draw: <path d="M1 15H7L16.5 8M16.5 15H23M15 13.5L18 16.5M18 13.5L15 16.5" /> },
  } },
  { label: 'symbols.group.instruments', symbols: {
    'tech-flow-meter': instrument('symbol.flowMeter', 'FT'),
    'tech-flow-counter': instrument('symbol.flowCounter', 'FQ'),
    'tech-level': instrument('symbol.level', 'LT'),
    'tech-temperature': instrument('symbol.temperature', 'TT'),
    'tech-pressure': instrument('symbol.pressure', 'PT'),
    'tech-energy-meter': { label: 'symbol.energyMeter', draw: <>{body('M2.5 3.5H21.5V20.5H2.5Z')}<path d="M2.5 8H21.5" />{text('Wh', 17)}</> },
  } },
  { label: 'symbols.group.limits', symbols: {
    'tech-arrival': { label: 'symbol.arrival', draw: body('M2 6.5H15.5L22 12L15.5 17.5H2Z') },
    'tech-departure': { label: 'symbol.departure', draw: body('M2 6.5H22V17.5H2L7.5 12Z') },
    'tech-drain': { label: 'symbol.drain', draw: <>{body('M4 4.5H20L12 14Z')}<path d="M12 14V21.5" /></> },
    'tech-vent': { label: 'symbol.vent', draw: <path d="M12 21.5V4M7.5 8.5L12 3L16.5 8.5M5 21.5H19" /> },
  } },
]

/** Symboles de ressources (ce qui circule). */
export const RESOURCE_SYMBOLS: SymbolGroup[] = [
  { label: 'symbols.group.fluids', symbols: {
    'tech-ac': { label: 'symbol.ac', draw: <><circle cx="12" cy="12" r="9.5" /><path d="M6.5 12C8.5 6.5 10.5 6.5 12 12C13.5 17.5 15.5 17.5 17.5 12" /></> },
    'tech-fuel': { label: 'symbol.fuel', draw: <><path d={TANK} /><path d={FLAME} /></> },
    'tech-steam': { label: 'symbol.steam', draw: <path d="M7 21C3 16 11 13 7 8S9 3 7 3M12 21C8 16 16 13 12 8S14 3 12 3M17 21C13 16 21 13 17 8S19 3 17 3" /> },
    'tech-heat': { label: 'symbol.heat', draw: <path d="M2 12L6 6L10 18L14 6L18 12H22M19.5 9.5L22 12L19.5 14.5" /> },
    'tech-gas': { label: 'symbol.gas', draw: <path d={PIPE_ARROW} /> },
    'tech-liquid': { label: 'symbol.liquid', draw: <path d={PIPE_ARROW} fill="currentColor" /> },
    'tech-liquid-treated': { label: 'symbol.liquidTreated', draw: <><path d={PIPE_ARROW} fill="currentColor" fillOpacity="0.35" /></> },
    'tech-liquid-membrane': { label: 'symbol.liquidMembrane', draw: <><path d={PIPE_ARROW} /><path d="M4 20.5L12.5 7.7" /></> },
    'tech-waste-water': { label: 'symbol.wasteWater', draw: <path d="M4 4.5H20L12 14ZM12 14V21.5" /> },
    'tech-granules': { label: 'symbol.granules', draw: <path strokeWidth="4" d="M7 17h.01M12 17h.01M17 17h.01M9.5 12h.01M14.5 12h.01M12 7h.01" /> },
    'tech-beads': { label: 'symbol.beads', draw: <><circle cx="7" cy="16" r="4" /><circle cx="16.5" cy="16" r="4" /><circle cx="12" cy="7.5" r="4" /></> },
    'tech-part': { label: 'symbol.part', draw: <path d="M3 7.5L12 3L21 7.5V16.5L12 21L3 16.5ZM3 7.5L12 12L21 7.5M12 12V21" /> },
    'tech-bulk': { label: 'symbol.bulk', draw: <path d="M2 20.5L12 6L22 20.5Z" /> },
  } },
]

const ALL: Record<string, TechSymbolDef> = Object.assign({}, ...[...EQUIPMENT_SYMBOLS, ...RESOURCE_SYMBOLS].map((g) => g.symbols))

/** Trait plus fin que les pictogrammes : les symboles ont plus de détails. */
const THIN = 0.75

/** Dessin d'un symbole ; `level` (0..1) remplit la cuve de la couleur donnée. */
export function TechSymbol({ name, size, stroke, level = null, levelColor }: {
  name: string; size: number; stroke: number; level?: number | null; levelColor?: string
}) {
  const id = useId()
  const s = ALL[name]
  if (!s) return null
  // Le remplissage suit la hauteur utile du dessin (de 2,5 à 21,5), pas celle de la grille.
  const top = level === null ? 0 : 21.5 - 19 * Math.max(0, Math.min(1, level))
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={stroke} strokeLinecap="round" strokeLinejoin="round" overflow="visible" aria-hidden="true">
      {s.draw}
      {level !== null && s.tank && (
        <>
          <clipPath id={id}><path d={s.tank} /></clipPath>
          <rect className="sym-level" x="0" y={top} width="24" height={24 - top} clipPath={`url(#${id})`} fill={levelColor} fillOpacity="0.4" stroke="none" />
        </>
      )}
    </svg>
  )
}

const asIcon = (s: TechSymbolDef): LucideIcon =>
  forwardRef<SVGSVGElement, LucideProps>(({ size = 24, strokeWidth = 2, className, ...rest }, ref) => (
    <svg ref={ref} width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={Number(strokeWidth) * THIN}
      strokeLinecap="round" strokeLinejoin="round" className={className} {...rest}>{s.draw}</svg>
  )) as unknown as LucideIcon

export const SYMBOL_ICONS: Record<string, LucideIcon> = Object.fromEntries(Object.entries(ALL).map(([name, s]) => [name, asIcon(s)]))

/** Symbole équivalent d'un pictogramme : une usine déjà configurée passe au schéma technique sans rien ressaisir. */
const EQUIVALENT: Record<string, string> = {
  flame: 'tech-boiler', 'flask-conical': 'tech-softener', filter: 'tech-filter', expand: 'tech-mixer', stamp: 'tech-press', heater: 'tech-heat-exchanger',
  fan: 'tech-fan', cog: 'tech-equipment', 'plug-zap': 'tech-transformer', sun: 'tech-solar', 'circuit-board': 'tech-switchboard',
  barrel: 'tech-tank-horizontal', cylinder: 'tech-tank', container: 'tech-tank-open', network: 'tech-manifold', 'cloud-fog': 'tech-steam-accumulator',
  truck: 'tech-arrival', 'arrow-up-from-line': 'tech-well', waves: 'tech-drain', 'thermometer-sun': 'tech-vent', wind: 'tech-vent',
}

/**
 * Symbole d'un équipement sur le schéma. Un symbole technique choisi passe toujours ; un pictogramme est remplacé par son équivalent ; à défaut le
 * symbole vient du rôle déduit des flux (limite de l'usine, stock). Null = pictogramme sans équivalent, dessiné tel quel.
 */
export function schemaSymbol(icon: string | null | undefined, role: { boundary: 'in' | 'out' | null; stock?: 'material' | 'other' | null }): string | null {
  if (icon && ALL[icon]) return icon
  if (role.boundary === 'in') return icon === 'plug-zap' || icon === 'arrow-up-from-line' ? EQUIVALENT[icon] : 'tech-arrival'
  if (role.boundary === 'out') return icon === 'waves' || icon === 'thermometer-sun' || icon === 'wind' ? EQUIVALENT[icon] : 'tech-departure'
  if (role.stock === 'material') return 'tech-silo'
  if (icon && EQUIVALENT[icon]) return EQUIVALENT[icon]
  if (role.stock) return 'tech-tank'
  return icon ? null : 'tech-equipment'
}
