import { PricingContent } from './PricingContent';

export const metadata = {
  title: '方案定价 - 开源虚拟数据室 (VDR) 与企业受控文件外发私有化部署 | Coneshare',
  description:
    '不按席位收费，也没有团队人数限制。Coneshare 提供社区开源版永久免费自建、¥1,999 一次性私有化部署服务、专属私有云托管（¥14,900/年），支持国内企业对公转账与增值税发票，以及系统集成商合作与企业定制方案。',
  keywords: [
    'Coneshare 定价',
    '开源虚拟数据室',
    '虚拟数据室价格',
    '企业受控文件外发平台',
    'DocSend 开源替代',
    '自托管数据室',
    '私有化部署服务',
    '专属私有云托管',
    'VDR 价格对比',
  ],
  alternates: {
    canonical: '/zh/pricing',
  },
};

export default function ZhPricingPage() {
  return <PricingContent />;
}
