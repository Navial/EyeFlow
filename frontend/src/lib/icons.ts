/**
 * Catalogue des pictogrammes. Les noms (en minuscules, avec tirets) sont ceux du fichier de configuration de l'usine :
 *   resources: [{ code: elec, icon: zap, ... }]      entities: [{ code: chaudiere, display: { icon: flame }, ... }]
 * Un nom inconnu n'est pas une erreur : l'interface retombe sur un pictogramme choisi d'après la catégorie ou le type.
 * Pour en ajouter un : l'importer de lucide-react ci-dessous et le déclarer dans PICTOGRAMS (https://lucide.dev/icons).
 * Les symboles techniques (« tech-... ») sont dans lib/symbols.tsx.
 */
import {
  ArrowDownToLine, ArrowUpFromLine, Barrel, Boxes, Box, Building2, CircuitBoard, Cloud, CloudFog, CloudRain, Cog, Container, Cylinder,
  Droplet, DropletOff, Droplets, Expand, Factory, Fan, Filter, FlaskConical, Flame, Fuel, GlassWater, Gauge, Grip, Heater, Layers,
  Network, Package, PackageCheck, PlugZap, Popcorn, Recycle, Snowflake, Stamp, Sun, ThermometerSun, Trash2, Truck, Warehouse, Waves,
  Wind, Wrench, Zap, type LucideIcon,
} from 'lucide-react'
import { translate, type TKey } from '../i18n/core'
import { SYMBOL_ICONS } from './symbols'

export const PICTOGRAMS: Record<string, LucideIcon> = {
  // ressources
  zap: Zap, fuel: Fuel, 'cloud-fog': CloudFog, 'thermometer-sun': ThermometerSun, wind: Wind, droplet: Droplet, droplets: Droplets,
  'glass-water': GlassWater, 'droplet-off': DropletOff, grip: Grip, popcorn: Popcorn, package: Package, snowflake: Snowflake,
  // machines et installations
  flame: Flame, gauge: Gauge, 'flask-conical': FlaskConical, filter: Filter, expand: Expand, stamp: Stamp, heater: Heater, fan: Fan,
  cog: Cog, wrench: Wrench, factory: Factory, layers: Layers,
  // sources, stockage, distribution
  'plug-zap': PlugZap, 'building-2': Building2, 'cloud-rain': CloudRain, cloud: Cloud, barrel: Barrel, truck: Truck, sun: Sun,
  'circuit-board': CircuitBoard, cylinder: Cylinder, container: Container, warehouse: Warehouse, network: Network,
  // sorties
  waves: Waves, 'trash-2': Trash2, 'package-check': PackageCheck, recycle: Recycle, 'arrow-down-to-line': ArrowDownToLine,
  'arrow-up-from-line': ArrowUpFromLine, boxes: Boxes, box: Box,
}

/** Tous les noms acceptés : pictogrammes et symboles techniques. */
export const ICONS: Record<string, LucideIcon> = { ...PICTOGRAMS, ...SYMBOL_ICONS }

/** Un nœud est soit une entité (une icône générique unique, personnalisable), soit une zone repliée. */
export type NodeKind = 'entity' | 'group'
const KIND_ICON: Record<NodeKind, string> = { entity: 'cog', group: 'layers' }
const CATEGORY_ICON: Record<string, string> = { energy: 'zap', water: 'droplet', utility: 'wind', material: 'boxes' }

/** Libellé (traduit) de chaque groupe de ressources = catégorie de la configuration. */
export const GROUP_LABEL_KEY: Record<string, TKey> = {
  energy: 'group.energy', water: 'group.water', utility: 'group.utility', material: 'group.material',
}
/** Ordre d'affichage des groupes de ressources ; les catégories inconnues passent ensuite, par ordre alphabétique. */
export const GROUP_ORDER = ['energy', 'utility', 'water', 'material']

/** Groupe dans la langue courante ; une catégorie inconnue s'écrit telle quelle, avec une majuscule. */
export function groupLabel(category: string): string {
  const key = GROUP_LABEL_KEY[category]
  return key ? translate(key) : category.charAt(0).toUpperCase() + category.slice(1)
}

export function iconFor(name: string | null | undefined, fallback: string): LucideIcon {
  return (name && ICONS[name]) || ICONS[fallback] || Cog
}
export const resourceIcon = (r: { icon?: string | null; category: string }): LucideIcon =>
  iconFor(r.icon, CATEGORY_ICON[r.category] ?? 'boxes')
export const entityIcon = (kind: NodeKind, icon?: string | null): LucideIcon => iconFor(icon, KIND_ICON[kind])
