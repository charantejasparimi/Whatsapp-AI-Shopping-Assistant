import { useTranslation } from 'react-i18next';

import { SideScreen } from '@/components/side-screen';
import { Txt } from '@/components/txt';
import { colors } from '@/theme';

// Phase 2 builds the stock list here.
export default function Stock() {
  const { t } = useTranslation();
  return (
    <SideScreen title={t('stock.title')} color={colors.stock} deep={colors.stockDeep}>
      <Txt style={{ color: colors.muted }}>{t('common.comingSoon')}</Txt>
    </SideScreen>
  );
}
