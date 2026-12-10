import { translateOptional } from '../../i18n'

/** Plage tarifaire (HP, HC, spot, unique...) dans la langue courante ; une plage inconnue s'écrit telle quelle. */
export const periodLabel = (period: string): string => translateOptional(`tariff.period.${period}`) ?? period
