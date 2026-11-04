import { useT } from '../i18n'

export function BrandMark({ size = 30 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
      <rect width="32" height="32" rx="7" fill="var(--accent)" />
      <path d="M6 11h13M6 16h20M6 21h9" stroke="#fff" strokeWidth="3" strokeLinecap="round" fill="none" />
      <path d="M21 8l5 3-5 3z" fill="#f5a623" />
    </svg>
  )
}

export function Brand({ name }: { name: string }) {
  const t = useT()
  return (
    <div className="brand">
      <BrandMark />
      <div>
        <h1>{name}</h1>
        <p>{t('app.tagline')}</p>
      </div>
    </div>
  )
}
