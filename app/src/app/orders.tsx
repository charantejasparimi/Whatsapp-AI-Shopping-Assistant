import { useTranslation } from 'react-i18next';

import { SideScreen } from '@/components/side-screen';
import { Txt } from '@/components/txt';
import { colors } from '@/theme';

// Phase 6 builds the orders list here.
export default function Orders() {
  const { t } = useTranslation();
  return (
    <SideScreen title={t('orders.title')} color={colors.orders} deep={colors.ordersDeep}>
      <Txt style={{ color: colors.muted, padding: 20 }}>{t('common.comingSoon')}</Txt>
    </SideScreen>
  );
}
