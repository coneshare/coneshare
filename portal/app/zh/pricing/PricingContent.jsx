'use client';

import { Fragment, useState } from 'react';
import Link from 'next/link';
import {
  Check,
  X,
  ChevronDown,
  ArrowRight,
  ExternalLink,
} from 'lucide-react';

const CONTACT_EMAIL = 'dev@coneshare.com';

const FEATURE_COMPARISON_GROUPS = [
  {
    category: '数据室与文档管理',
    items: [
      { name: '不限团队成员数量', community: true, pro: true },
      { name: '不限文档数量', community: true, pro: true },
      { name: '不限文件夹数量', community: true, pro: true },
      { name: '不限数据室（Data Rooms）数量', community: true, pro: true },
      { name: '批量上传', community: true, pro: true },
      { name: '全文检索（PDF / Office / Markdown）', community: false, pro: true },
    ],
  },
  {
    category: '文档分析与追踪',
    items: [
      { name: '不限访问记录次数', community: true, pro: true },
      { name: '逐页阅读时长统计', community: true, pro: true },
      { name: '文档版本追踪', community: true, pro: true },
      { name: '访客地理位置追踪', community: true, pro: true },
      { name: '完整历史访问记录', community: true, pro: true },
      { name: '分析数据保留时长', community: '不限（自主保留）', pro: '不限（自主保留）' },
      { name: '分析数据导出', community: false, pro: true },
    ],
  },
  {
    category: '分享链接设置',
    items: [
      { name: '访问前收集访客邮箱', community: true, pro: true },
      { name: '接收访问邮件通知', community: true, pro: true },
      { name: '密码保护', community: true, pro: true },
      { name: '链接过期时间', community: true, pro: true },
      { name: '允许/禁止文档下载', community: true, pro: true },
      { name: '邮箱验证码验证', community: true, pro: true },
      { name: '指定用户白名单/黑名单访问控制', community: true, pro: true },
      { name: '动态水印', community: true, pro: true },
    ],
  },
  {
    category: '支持文件格式',
    items: [
      { name: 'PDF 文档（.pdf）', community: true, pro: true },
      { name: '图片（.png, .jpg, .jpeg, .gif, .webp, .heic, .heif）', community: true, pro: true },
      { name: '电子表格（.xls, .xlsx, .csv）', community: true, pro: true },
      { name: 'Word 文档（.doc, .docx）', community: true, pro: true },
      { name: '视频文件（.mp4, .mov, .avi, .webm, .ogg, .m4v, .3gp）', community: true, pro: true },
      { name: '演示文稿（.ppt, .pptx）', community: true, pro: true },
      { name: 'Markdown 文档（.md）', community: true, pro: true },
    ],
  },
  {
    category: '用户与身份管理',
    items: [
      { name: 'SSO 单点登录（基于 Dex）', community: true, pro: true },
      { name: 'SSO 与 AD/LDAP 目录同步', community: false, pro: true },
      { name: 'SSO 与 ADFS 集成', community: false, pro: true },
    ],
  },
  {
    category: '安全与审计',
    items: [
      { name: '合规审计日志（Audit Log）', community: false, pro: true },
    ],
  },
  {
    category: '品牌定制',
    items: [
      { name: '自定义组织 Logo', community: true, pro: true },
      { name: '自定义品牌名称', community: true, pro: true },
      { name: '自定义数据室独立 Logo', community: true, pro: true },
      { name: '自定义数据室横幅（Banners）', community: true, pro: true },
      { name: '完整白标（移除 Powered by 标识等）', community: false, pro: true },
    ],
  },
  {
    category: '技术支持',
    items: [
      { name: 'GitHub / 社区论坛支持', community: true, pro: true },
      { name: '邮件支持', community: false, pro: true },
      { name: '1 个工作日内响应支持', community: false, pro: true },
    ],
  },
];

function renderFeatureCell(value, planName, featureName) {
  if (typeof value === 'string') {
    return <span className="text-xs font-medium text-gray-700">{value}</span>;
  }
  if (value) {
    return (
      <span
        className="inline-flex h-6 w-6 items-center justify-center rounded-full bg-emerald-100 text-emerald-700"
        aria-label={`${planName} 支持 ${featureName}`}
      >
        <Check className="h-3.5 w-3.5" strokeWidth={2.75} aria-hidden="true" />
      </span>
    );
  }
  return (
    <span
      className="inline-flex h-6 w-6 items-center justify-center rounded-full bg-gray-100 text-gray-500"
      aria-label={`${planName} 不支持 ${featureName}`}
    >
      <X className="h-3.5 w-3.5" strokeWidth={2.5} aria-hidden="true" />
    </span>
  );
}

export function PricingContent() {
  const [activeFaq, setActiveFaq] = useState(null);

  const toggleFaq = (index) => {
    setActiveFaq(activeFaq === index ? null : index);
  };

  const renderEmailHint = () => (
    <p className="mt-2.5 text-center text-xs text-gray-500">
      或直接发邮件至 <span className="font-mono text-gray-700 select-all">{CONTACT_EMAIL}</span>
    </p>
  );

  const faqs = [
    {
      q: '既然社区开源版已经通过 MIT 协议开源，为什么还要选择私有化部署服务或专属私有云托管？',
      a: '社区开源版已完整开放核心 VDR 功能，包括动态水印、NDA 签署门禁、Q&A 与逐页分析，且不限席位。如果您不想花时间折腾 Linux 服务器、HTTPS 证书、企业发信 SMTP 与视频转码调优，可以选择 ¥1,999 一次性私有化部署服务（1–2 个工作日交付后完全归您自主运维），或选择专属私有云托管（¥14,900/年 或 ¥1,490/月，3 个月起订 ¥4,470），由开发团队持续负责升级、备份验证与运维支持。',
    },
    {
      q: '私有化部署服务（¥1,999）和专属私有云托管（¥14,900/年）有什么区别？',
      a: '两者均在您自己的云账号（阿里云 / 腾讯云 / 华为云 / AWS / GCP 或独立 VPS）中部署完整开源版，不限团队人数与访客席位；即使手头暂无服务器，也会先花约 10 分钟协助您自己在云厂商名下开一台约 ¥100–¥150/月 的独立云主机。区别在于：私有化部署服务是一次性交付（¥1,999），包含生产部署、域名 SSL、SMTP、存储与网盘导入配置、1 次管理员指导与 14 天交付排障保障，后续由贵司自行维护；专属私有云托管则是持续托管运维服务，由我们长期负责安全升级、大文件/视频性能调优、定期数据库备份验证与 1 个工作日内邮件运维支持。',
    },
    {
      q: '如果未来我们停止续订专属私有云托管，系统与数据会受到影响吗？提供退款保证吗？',
      a: '托管部署后的前 14 天内，如果因为网络或存储环境问题无法顺利运行，支持全额退款。由于系统和数据都在您自己的云账号里，即使未来停止续订托管服务，服务也不会被关停，历史文件和访问链接依然正常可用。我们把部署凭据交接给内部运维后，团队可以随时自行接管。',
    },
    {
      q: '我们底层的云主机资源每月大概需要多少花费？服务器规格如何选型？',
      a: '机器配置主要取决于外发文档和视频的数量，跟团队人数关系不大。中小团队以 PDF / Office 文档分享为主时，2–4 核 / 4GB 内存的独立云主机（如阿里云 / 腾讯云 / Hetzner 约 ¥100–¥200/月，或 AWS / GCP 约 ¥300–¥450/月）即可流畅运行；如果有大量高清视频需要转码，建议选配 8 vCPU / 16GB 内存（约 ¥800–¥1,100/月）。云厂商的账单由您直接支付，我们不收中间费用。',
    },
    {
      q: 'Pro 企业版、私有化定制及系统集成商合作如何对接？',
      a: 'Pro 企业版（含完整白标、AD/LDAP/ADFS、全库全文搜索与合规审计日志）与私有化定制方案（多租户、高可用集群、纯内网离线部署及定制开发）支持评估一次性买断、年度维保及系统集成商（ISV）项目集成合作。欢迎邮件联系 dev@coneshare.com 告知贵司场景与上线时间表，我们会安排核心研发直接对接。',
    },
    {
      q: '付款与开票流程是怎样的？',
      a: '国内企业与集成商客户支持对公银行转账，签署正式采购合同并开具增值税发票；小额单次服务也支持便捷在线支付。海外客户支持 PayPal 账单在线支付（可直接刷 Visa/Mastercard 信用卡）及企业跨境电汇（SWIFT），并开具正式英文商业发票（Commercial Invoice）。',
    },
  ];

  return (
    <div className="bg-white">
      {/* Hero Section */}
      <div className="px-6 pt-12 pb-16 sm:pt-16 sm:pb-20 lg:px-8">
        <div className="mx-auto max-w-4xl text-center">
          <h1 className="text-4xl font-bold tracking-tight text-gray-900 sm:text-5xl">
            透明定价，告别按席位收费
          </h1>

          <p className="mt-4 text-base leading-7 text-gray-600 max-w-2xl mx-auto">
            所有方案均<strong>不限团队成员与外部访客数量</strong>，文件与实例 100% 留在您自己的服务器或云账号内。您可以免费 Docker 自建，也可以选择 ¥1,999 一次性私有化部署服务，或选择专属私有云托管由我们持续运维，支持国内企业对公结算与增值税发票。
          </p>
        </div>

        {/* Pricing Cards Grid */}
        <div className="mx-auto mt-14 grid max-w-7xl grid-cols-1 gap-8 lg:grid-cols-3 lg:items-stretch">
          {/* Tier 1: Community */}
          <div className="flex flex-col justify-between rounded-2xl border border-gray-200 bg-white p-8 shadow-sm transition hover:border-gray-300">
            <div>
              <h3 className="text-xl font-bold tracking-tight text-gray-900">社区开源版</h3>
              <p className="mt-2 text-sm text-gray-600 min-h-[40px]">
                适合具备运维能力的技术团队，MIT 协议完全开源，自主可控。
              </p>

              <div className="mt-6 flex items-baseline whitespace-nowrap">
                <span className="text-4xl font-bold tracking-tight text-gray-900">¥0</span>
                <span className="ml-1.5 text-sm font-medium text-gray-500">/ 永久免费</span>
              </div>
              <p className="mt-1 text-xs text-gray-400">MIT 开源许可协议 • Docker 一键自主部署</p>

              <div className="mt-8 border-t border-gray-100 pt-6">
                <p className="text-xs font-semibold text-gray-900">包含完整核心功能：</p>
                <ul className="mt-4 space-y-3 text-sm text-gray-600">
                  <li className="flex items-start gap-2.5">
                    <Check className="h-4 w-4 text-emerald-600 flex-shrink-0 mt-0.5" />
                    <span>完整 VDR 功能：虚拟数据室、动态水印、NDA 签署、Q&A 问答与逐页分析</span>
                  </li>
                  <li className="flex items-start gap-2.5">
                    <Check className="h-4 w-4 text-emerald-600 flex-shrink-0 mt-0.5" />
                    <span>不限成员席位、数据室与分享链接数量</span>
                  </li>
                  <li className="flex items-start gap-2.5">
                    <Check className="h-4 w-4 text-emerald-600 flex-shrink-0 mt-0.5" />
                    <span>默认本地磁盘存储，支持从 Nextcloud、Google Drive、Dropbox 一键导入与刷新版本</span>
                  </li>
                  <li className="flex items-start gap-2.5">
                    <Check className="h-4 w-4 text-emerald-600 flex-shrink-0 mt-0.5" />
                    <span>原生远程 MCP Server，支持 Claude / Cursor / ChatGPT 接入</span>
                  </li>
                  <li className="flex items-start gap-2.5">
                    <Check className="h-4 w-4 text-emerald-600 flex-shrink-0 mt-0.5" />
                    <span>社区论坛与 GitHub 开源支持</span>
                  </li>
                </ul>
              </div>
            </div>

            <div className="mt-8 pt-4 border-t border-gray-100">
              <a
                href="https://github.com/coneshare/coneshare-compose"
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex w-full items-center justify-center rounded-md border border-gray-300 bg-white px-4 py-2.5 text-sm font-semibold text-gray-900 shadow-sm hover:bg-gray-50 transition"
              >
                通过 Docker 免费部署
                <ExternalLink className="ml-1.5 h-3.5 w-3.5 text-gray-400" />
              </a>
              <div className="mt-2.5 text-center">
                <a
                  href="https://github.com/coneshare/coneshare"
                  target="_blank"
                  rel="noopener noreferrer"
                  className="text-xs font-medium text-gray-500 hover:text-gray-900 inline-flex items-center gap-1"
                >
                  前往 GitHub 查看源码 &rarr;
                </a>
              </div>
            </div>
          </div>

          {/* Tier 2: Done-For-You Setup */}
          <div className="relative flex flex-col justify-between rounded-2xl border-2 border-gray-900 bg-white p-8 shadow-md">
            <div>
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-xl font-bold tracking-tight text-gray-900">私有化部署服务</h3>
                <span className="rounded-full bg-emerald-50 px-2.5 py-0.5 text-xs font-semibold text-emerald-700">
                  最快上线
                </span>
              </div>
              <p className="mt-2 text-sm text-gray-600 min-h-[40px]">
                一次性官方交付部署，帮您在自有云主机上 1–2 天跑通生产环境，无持续订阅绑定。
              </p>

              <div className="mt-6 flex items-baseline whitespace-nowrap">
                <span className="text-4xl font-bold tracking-tight text-gray-900">¥1,999</span>
                <span className="ml-1.5 text-sm font-medium text-gray-500">/ 一次性付费</span>
              </div>
              <p className="mt-1 text-xs text-gray-500">
                不限团队席位与访客 • 交付后完全归您自主掌控
              </p>

              <div className="mt-8 border-t border-gray-100 pt-6">
                <p className="text-xs font-semibold text-gray-900">
                  官方工程师端到端交付：
                </p>
                <ul className="mt-4 space-y-3 text-sm text-gray-600">
                  <li className="flex items-start gap-2.5">
                    <Check className="h-4 w-4 text-emerald-600 flex-shrink-0 mt-0.5" />
                    <span>在您自有的云主机上完成生产部署（暂无服务器也没关系，先花 10 分钟协助您在自己名下开一台约 ¥100–¥150/月 的阿里云 / 腾讯云等独立云主机）</span>
                  </li>
                  <li className="flex items-start gap-2.5">
                    <Check className="h-4 w-4 text-emerald-600 flex-shrink-0 mt-0.5" />
                    <span>配置专属域名、自动 HTTPS/SSL 证书与企业发信 SMTP</span>
                  </li>
                  <li className="flex items-start gap-2.5">
                    <Check className="h-4 w-4 text-emerald-600 flex-shrink-0 mt-0.5" />
                    <span>存储与网盘导入配置（本地存储 / Nextcloud / Google Drive / Dropbox）及水印预览调优</span>
                  </li>
                  <li className="flex items-start gap-2.5">
                    <Check className="h-4 w-4 text-emerald-600 flex-shrink-0 mt-0.5" />
                    <span>1 次管理员远程上手指导 + 14 天交付后部署排障保障</span>
                  </li>
                  <li className="flex items-start gap-2.5">
                    <Check className="h-4 w-4 text-emerald-600 flex-shrink-0 mt-0.5" />
                    <span>零厂商锁定：数据与实例 100% 留在您的服务器内</span>
                  </li>
                </ul>
              </div>
            </div>

            <div className="mt-8 pt-4 border-t border-gray-100">
              <a
                href="mailto:dev@coneshare.com?subject=Coneshare%20Done-For-You%20Setup"
                className="inline-flex w-full items-center justify-center rounded-md bg-gray-900 px-4 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-gray-800 transition"
              >
                预约私有化部署（¥1,999）
                <ArrowRight className="ml-1.5 h-4 w-4" />
              </a>
              {renderEmailHint()}
              <p className="mt-2 text-center text-xs text-gray-500">
                1–2 个工作日交付 • 支持国内对公转账与增值税发票（海外支持 PayPal / 信用卡）
              </p>
            </div>
          </div>

          {/* Tier 3: Managed BYOC */}
          <div className="flex flex-col justify-between rounded-2xl border border-gray-200 bg-white p-8 shadow-sm transition hover:border-gray-300">
            <div>
              <h3 className="text-xl font-bold tracking-tight text-gray-900">专属私有云托管</h3>
              <p className="mt-2 text-sm text-gray-600 min-h-[40px]">
                系统部署在您自己的云账号内，由官方团队持续负责升级、备份与运维支持。
              </p>

              <div className="mt-6 flex items-baseline whitespace-nowrap">
                <span className="text-4xl font-bold tracking-tight text-gray-900">¥14,900</span>
                <span className="ml-1.5 text-sm font-medium text-gray-500">/ 年</span>
                <span className="ml-2 rounded bg-emerald-50 px-1.5 py-0.5 text-[11px] font-semibold text-emerald-700">
                  折合 ¥1,242/月
                </span>
              </div>
              <p className="mt-1 text-xs text-gray-500">
                或按月 <strong className="text-gray-700">¥1,490 / 月</strong>（3 个月起订 ¥4,470）• 14 天退款保证
              </p>

              <div className="mt-8 border-t border-gray-100 pt-6">
                <p className="text-xs font-semibold text-gray-900">
                  包含私有化部署服务的全部交付内容，并增加：
                </p>
                <ul className="mt-4 space-y-3 text-sm text-gray-600">
                  <li className="flex items-start gap-2.5">
                    <Check className="h-4 w-4 text-emerald-600 flex-shrink-0 mt-0.5" />
                    <span>大文件转码、视频流播放与日志统一收集调优</span>
                  </li>
                  <li className="flex items-start gap-2.5">
                    <Check className="h-4 w-4 text-emerald-600 flex-shrink-0 mt-0.5" />
                    <span>业务低峰期安全升级维护与定期数据库备份验证</span>
                  </li>
                  <li className="flex items-start gap-2.5">
                    <Check className="h-4 w-4 text-emerald-600 flex-shrink-0 mt-0.5" />
                    <span>运维邮件支持：部署、升级与故障 1 个工作日内由开发团队回复</span>
                  </li>
                  <li className="flex items-start gap-2.5">
                    <Check className="h-4 w-4 text-emerald-600 flex-shrink-0 mt-0.5" />
                    <span>无厂商锁定：取消托管后实例与数据仍在您的云端正常运行</span>
                  </li>
                </ul>
              </div>
            </div>

            <div className="mt-8 pt-4 border-t border-gray-100">
              <a
                href="mailto:dev@coneshare.com?subject=Coneshare%20Managed%20BYOC%20Inquiry"
                className="inline-flex w-full items-center justify-center rounded-md border border-gray-300 bg-white px-4 py-2.5 text-sm font-semibold text-gray-900 shadow-sm hover:bg-gray-50 transition"
              >
                申请专属私有云托管
                <ArrowRight className="ml-1.5 h-4 w-4" />
              </a>
              {renderEmailHint()}
              <p className="mt-2 text-center text-xs text-gray-500">
                不限席位 • 支持国内对公采购合同与增值税发票（海外支持跨境电汇）
              </p>
            </div>
          </div>
        </div>

        {/* Pro & Enterprise Early Access Banner */}
        <div className="mx-auto mt-10 max-w-7xl rounded-2xl border border-gray-200 bg-gray-50/70 p-8 shadow-sm">
          <div className="flex flex-col gap-6 lg:flex-row lg:items-center lg:justify-between">
            <div className="flex-1">
              <div className="flex flex-wrap items-center gap-2.5">
                <h3 className="text-xl font-bold tracking-tight text-gray-900">
                  Pro 企业版、私有化定制与系统集成商合作
                </h3>
              </div>

              <p className="mt-3 text-sm leading-6 text-gray-600 max-w-3xl">
                面向有严格合规与定制需求的中大型机构及系统集成商（ISV）：<strong>Pro 企业版（¥19,900 / 年起，支持评估一次性买断与年度维保）</strong>涵盖完整白标（移除 Powered by）、AD/LDAP/ADFS 目录同步、跨文档全文检索与合规审计日志导出；<strong>私有化定制与系统集成商合作（¥69,900 / 年起或按项目报价）</strong>提供多租户（Multi-Org）、多节点高可用、纯内网离线（Air-gapped）交付及 OEM 集成支持。
              </p>
            </div>

            <div className="lg:w-72 lg:flex-shrink-0">
              <a
                href="mailto:dev@coneshare.com?subject=Coneshare%20Pro%20%2F%20Enterprise%20Inquiry"
                className="inline-flex w-full items-center justify-center rounded-md border border-gray-300 bg-white px-4 py-2.5 text-sm font-semibold text-gray-900 shadow-sm hover:bg-gray-50 transition"
              >
                联系技术团队预约
                <ArrowRight className="ml-1.5 h-4 w-4" />
              </a>
              {renderEmailHint()}
              <p className="mt-2 text-center text-xs text-gray-500">
                或加入管理员交流 QQ 群：<span className="font-mono font-medium text-gray-700 select-all">1129742148</span>
              </p>
            </div>
          </div>
        </div>
      </div>

      {/* Feature Comparison Table */}
      <div className="bg-white pt-12 pb-20 sm:pt-16 sm:pb-24 border-t border-gray-100">
        <div className="mx-auto max-w-7xl px-6 lg:px-8">
          <div className="mx-auto max-w-3xl text-center">
            <h2 className="text-2xl font-bold tracking-tight text-gray-900 sm:text-3xl">
              功能对比
            </h2>
          </div>

          <div className="mt-12 overflow-x-auto rounded-xl border border-gray-200 shadow-sm">
            <table className="min-w-full divide-y divide-gray-200 text-left text-sm">
              <thead className="bg-gray-50">
                <tr>
                  <th scope="col" className="px-6 py-4 font-semibold text-gray-900">
                    功能特性
                  </th>
                  <th scope="col" className="w-44 px-6 py-4 text-center font-semibold text-gray-900">
                    社区开源版
                    <span className="block text-xs font-normal text-gray-500">开源免费自建</span>
                  </th>
                  <th scope="col" className="w-44 px-6 py-4 text-center font-semibold text-gray-900">
                    Pro 企业版
                    <span className="block text-xs font-normal text-gray-500">企业合规授权</span>
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-200 bg-white">
                {FEATURE_COMPARISON_GROUPS.map((group) => (
                  <Fragment key={group.category}>
                    <tr className="bg-gray-50/80">
                      <th
                        colSpan={3}
                        scope="colgroup"
                        className="px-6 py-3 text-xs font-semibold tracking-wide text-gray-900"
                      >
                        {group.category}
                      </th>
                    </tr>
                    {group.items.map((item) => (
                      <tr key={`${group.category}-${item.name}`} className="hover:bg-gray-50/50">
                        <td className="px-6 py-3.5 text-gray-700">{item.name}</td>
                        <td className="px-6 py-3.5 text-center">
                          {renderFeatureCell(item.community, '社区开源版', item.name)}
                        </td>
                        <td className="px-6 py-3.5 text-center">
                          {renderFeatureCell(item.pro, 'Pro 企业版', item.name)}
                        </td>
                      </tr>
                    ))}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>

          {/* Paid Support Info Card */}
          <div className="mt-10 rounded-2xl border border-gray-200 bg-gray-50/70 p-8 shadow-sm">
            <div className="flex flex-col gap-8 lg:flex-row lg:items-center lg:justify-between">
              <div className="flex-1">
                <h3 className="text-xl font-bold tracking-tight text-gray-900">
                  按需技术支持
                </h3>
                <p className="mt-3 text-sm leading-6 text-gray-600 max-w-3xl">
                  面向开源自建或需要额外工程协助的团队，提供由核心研发团队直接交付的单次按小时付费技术支持服务。
                </p>

                <ul className="mt-5 grid grid-cols-1 gap-3 text-sm text-gray-700 md:grid-cols-3">
                  <li className="flex items-start gap-2.5">
                    <Check className="h-4 w-4 text-emerald-600 flex-shrink-0 mt-0.5" />
                    <span>覆盖邮件、在线沟通与远程连线协助</span>
                  </li>
                  <li className="flex items-start gap-2.5">
                    <Check className="h-4 w-4 text-emerald-600 flex-shrink-0 mt-0.5" />
                    <span>涵盖私有云部署指导、性能调优与故障排查</span>
                  </li>
                  <li className="flex items-start gap-2.5">
                    <Check className="h-4 w-4 text-emerald-600 flex-shrink-0 mt-0.5" />
                    <span>按实际工时单次预约，灵活计费无需长期订阅绑定</span>
                  </li>
                </ul>
              </div>

              <div className="rounded-xl border border-gray-200 bg-white p-6 lg:w-80 lg:flex-shrink-0">
                <div className="flex items-baseline whitespace-nowrap">
                  <span className="text-3xl font-bold tracking-tight text-gray-900">¥1,000</span>
                  <span className="ml-1.5 text-sm font-medium text-gray-500">/ 小时</span>
                </div>
                <p className="mt-2 text-xs text-gray-500">
                  支持按小时单次预约 • 支持对公转账与增值税发票（海外支持 PayPal / 信用卡）
                </p>
                <p className="mt-1 text-xs text-gray-500">
                  覆盖邮件、在线沟通与远程协助
                </p>
                <div className="mt-4">
                  <a
                    href="mailto:dev@coneshare.com?subject=Coneshare%20Support%20Pack%20Inquiry"
                    className="inline-flex w-full items-center justify-center rounded-md bg-gray-900 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-gray-800 transition"
                  >
                    预约技术支持
                    <ArrowRight className="ml-1.5 h-4 w-4" />
                  </a>
                  {renderEmailHint()}
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* Cost Comparison vs. Competitors */}
      <div className="bg-white py-20 sm:py-24">
        <div className="mx-auto max-w-7xl px-6 lg:px-8">
          <div className="mx-auto max-w-3xl text-center">
            <h2 className="text-2xl font-bold tracking-tight text-gray-900 sm:text-3xl">
              支出测算对比
            </h2>
            <p className="mt-3 text-sm text-gray-600">
              基于开启完整数据室（VDR）功能、动态水印与 NDA 签署门禁的年度真实开销测算（海外竞品按实时汇率折算为人民币参考值）
            </p>
          </div>

          <div className="mt-12 overflow-x-auto rounded-xl border border-gray-200 shadow-sm">
            <table className="min-w-full divide-y divide-gray-200 text-left text-sm">
              <thead className="bg-gray-50">
                <tr>
                  <th className="px-6 py-4 font-semibold text-gray-900">对比维度</th>
                  <th className="px-6 py-4 font-semibold text-gray-900">
                    DocSend
                    <span className="block text-xs font-normal text-gray-500">Advanced Data Rooms</span>
                  </th>
                  <th className="px-6 py-4 font-semibold text-gray-900">
                    Papermark
                    <span className="block text-xs font-normal text-gray-500">Cloud Data Rooms (EUR 原价)</span>
                  </th>
                  <th className="px-6 py-4 font-semibold text-gray-900 bg-gray-50">
                    Coneshare
                    <span className="block text-xs font-normal text-gray-500">专属私有云托管</span>
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-200 bg-white">
                <tr>
                  <td className="px-6 py-4 font-medium text-gray-900">计费模式（年付基础）</td>
                  <td className="px-6 py-4 text-gray-600">$180/月 (含3人) + $60/人/月</td>
                  <td className="px-6 py-4 text-gray-600">约 $107/月 (€99, 含3人) + ~$36/人/月</td>
                  <td className="px-6 py-4 font-medium text-gray-900">
                    ¥14,900 / 年 托管开源版（不限席位）
                    <span className="block text-xs font-normal text-gray-500">
                      如需 Pro 企业版功能另加 ¥19,900 / 年起
                    </span>
                  </td>
                </tr>
                <tr>
                  <td className="px-6 py-4 font-medium text-gray-900">
                    10 人团队年支出
                    <span className="block text-xs text-gray-400">3 基础席位 + 7 增购席位</span>
                  </td>
                  <td className="px-6 py-4 text-gray-700">
                    约 ¥5.2 万 / 年
                    <span className="block text-xs text-gray-400">$7,200/年；按月约 ¥8.0 万</span>
                  </td>
                  <td className="px-6 py-4 text-gray-700">
                    约 ¥3.1 万 / 年
                    <span className="block text-xs text-gray-400">€3,960/年；按月约 ¥4.3 万</span>
                  </td>
                  <td className="px-6 py-4 text-gray-900">
                    <span>¥14,900 / 年</span>
                    <span className="text-xs text-gray-500"> + 约 ¥3,500 云资源 ≈ </span>
                    <strong>约 ¥1.84 万 / 年</strong>
                  </td>
                </tr>
                <tr>
                  <td className="px-6 py-4 font-medium text-gray-900">
                    25 人团队年支出
                    <span className="block text-xs text-gray-400">3 基础席位 + 22 增购席位</span>
                  </td>
                  <td className="px-6 py-4 text-gray-700">
                    约 ¥13.0 万 / 年
                    <span className="block text-xs text-gray-400">$18,000/年；按月约 ¥19.7 万</span>
                  </td>
                  <td className="px-6 py-4 text-gray-700">
                    约 ¥7.7 万 / 年
                    <span className="block text-xs text-gray-400">€9,900/年；按月约 ¥10.6 万</span>
                  </td>
                  <td className="px-6 py-4 text-gray-900">
                    <span>¥14,900 / 年</span>
                    <span className="text-xs text-gray-500"> + 约 ¥4,300 云资源 ≈ </span>
                    <strong>约 ¥1.92 万 / 年</strong>
                    <span className="block text-xs text-gray-500">比 DocSend 节省约 85%</span>
                  </td>
                </tr>
                <tr>
                  <td className="px-6 py-4 font-medium text-gray-900">
                    50 人团队年支出
                    <span className="block text-xs text-gray-400">3 基础席位 + 47 增购席位</span>
                  </td>
                  <td className="px-6 py-4 text-gray-700">
                    约 ¥25.9 万 / 年
                    <span className="block text-xs text-gray-400">$36,000/年；按月约 ¥39.1 万</span>
                  </td>
                  <td className="px-6 py-4 text-gray-700">
                    约 ¥15.4 万 / 年
                    <span className="block text-xs text-gray-400">€19,800/年；按月约 ¥21.2 万</span>
                  </td>
                  <td className="px-6 py-4 text-gray-900">
                    <span>¥14,900 / 年</span>
                    <span className="text-xs text-gray-500"> + 约 ¥6,900 云资源 ≈ </span>
                    <strong>约 ¥2.18 万 / 年</strong>
                    <span className="block text-xs text-gray-500">比 DocSend 节省约 92%</span>
                  </td>
                </tr>
                <tr>
                  <td className="px-6 py-4 font-medium text-gray-900">开源自建版是否包含 VDR？</td>
                  <td className="px-6 py-4 text-gray-500">闭源 SaaS，无自建选项</td>
                  <td className="px-6 py-4 text-gray-500">免费自托管版不包含 Data Rooms</td>
                  <td className="px-6 py-4 text-gray-900 font-medium">
                    开源版包含完整 VDR 功能
                  </td>
                </tr>
                <tr>
                  <td className="px-6 py-4 font-medium text-gray-900">数据物理存储位置</td>
                  <td className="px-6 py-4 text-gray-600">DocSend 平台</td>
                  <td className="px-6 py-4 text-gray-600">Papermark 平台</td>
                  <td className="px-6 py-4 text-gray-900 font-medium">
                    客户自有的阿里云 / 腾讯云 / AWS / GCP 等独立服务器或 VPC 内
                  </td>
                </tr>
                <tr>
                  <td className="px-6 py-4 font-medium text-gray-900">数据与环境迁移自由</td>
                  <td className="px-6 py-4 text-gray-600">依赖厂商平台</td>
                  <td className="px-6 py-4 text-gray-600">依赖厂商平台</td>
                  <td className="px-6 py-4 text-gray-900 font-medium">
                    无厂商锁定，可随时移交内部自主维护
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
      </div>

      {/* FAQ Section */}
      <div className="bg-gray-50 py-20 sm:py-24 border-t border-gray-200">
        <div className="mx-auto max-w-4xl px-6 lg:px-8">
          <div className="text-center">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-gray-500">常见问题与解答</h2>
            <p className="mt-2 text-3xl font-bold tracking-tight text-gray-900">常见疑问（FAQ）</p>
          </div>

          <div className="mt-12 space-y-4">
            {faqs.map((faq, index) => {
              const isOpen = activeFaq === index;
              return (
                <div
                  key={faq.q}
                  className="rounded-xl border border-gray-200 bg-white transition shadow-sm overflow-hidden"
                >
                  <button
                    type="button"
                    onClick={() => toggleFaq(index)}
                    className="flex w-full items-center justify-between px-6 py-4 text-left text-base font-semibold text-gray-900 hover:bg-gray-50/80 transition"
                  >
                    <span>{faq.q}</span>
                    <ChevronDown
                      className={`h-5 w-5 text-gray-500 transition-transform duration-200 ${
                        isOpen ? 'rotate-180 text-gray-900' : ''
                      }`}
                    />
                  </button>
                  {isOpen && (
                    <div className="px-6 pb-5 pt-1 text-sm text-gray-600 leading-relaxed border-t border-gray-100 bg-gray-50/40">
                      {faq.a}
                    </div>
                  )}
                </div>
              );
            })}
          </div>

          {/* Bottom Help Box */}
          <div className="mt-16 rounded-xl border border-gray-200 bg-white p-8 text-center shadow-sm">
            <h3 className="text-lg font-semibold text-gray-900">仍有其他架构或合规疑问？</h3>
            <p className="mt-2 text-sm text-gray-600">
              无论是云主机选型、网盘导入配置还是合规要求，欢迎直接与技术团队沟通。
            </p>
            <div className="mt-6 flex justify-center gap-4">
              <a
                href="mailto:dev@coneshare.com?subject=Coneshare%20Architecture%20Inquiry"
                className="inline-flex items-center justify-center rounded-md bg-gray-900 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-gray-800 transition"
              >
                邮件联系技术团队
              </a>
              <Link
                href="/zh/demo"
                className="inline-flex items-center justify-center rounded-md border border-gray-300 bg-white px-4 py-2 text-sm font-semibold text-gray-700 shadow-sm hover:bg-gray-50 transition"
              >
                体验线上展示环境
              </Link>
            </div>
            {renderEmailHint()}
          </div>
        </div>
      </div>
    </div>
  );
}
