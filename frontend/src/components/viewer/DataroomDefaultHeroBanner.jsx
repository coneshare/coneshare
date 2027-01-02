import { Clock } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { formatRelativeTime } from '../../utils/formatters';

export function DataroomDefaultHeroBanner({
  dataroomName = '',
  description = '',
  updatedAt = null,
}) {
  const { t } = useTranslation();

  return (
    <section
      data-testid="dataroom-default-hero"
      className="flex flex-col sm:flex-row sm:items-baseline sm:justify-between gap-1.5 sm:gap-6 pt-1"
    >
      <div className="min-w-0 flex-1">
        <h2
          className="text-xl sm:text-2xl font-semibold tracking-tight truncate"
          style={{ color: 'var(--viewer-primary, #111827)' }}
          title={dataroomName}
        >
          {dataroomName}
        </h2>
        {description && (
          <p className="text-xs sm:text-sm text-gray-500 mt-1 leading-relaxed max-w-2xl">
            {description}
          </p>
        )}
      </div>

      {updatedAt ? (
        <div className="flex items-center gap-1.5 text-gray-500 text-xs shrink-0">
          <Clock className="h-3.5 w-3.5 text-gray-400" aria-hidden="true" />
          <span>{t('common.updated')} {formatRelativeTime(updatedAt)}</span>
        </div>
      ) : null}
    </section>
  );
}
