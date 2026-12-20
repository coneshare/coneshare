'use client';

import { Fragment, useEffect, useState } from 'react';
import Image from 'next/image';
import Link from 'next/link';
import {
  Check,
  X,
  ChevronDown,
  ArrowRight,
  ExternalLink,
  Copy,
} from 'lucide-react';

const CONTACT_EMAIL = 'dev@coneshare.com';
const QQ_GROUP = '1129742148';

const KEY_DIFF_ITEMS = [
  { name: '核心 VDR 功能（数据室、动态水印、NDA、逐页分析、不限席位）', community: true, pro: true },
  { name: '跨文档全文检索（PDF / Office / Markdown）', community: false, pro: true },
  { name: '分析数据批量导出', community: false, pro: true },
  { name: 'AD / LDAP / ADFS 企业目录同步', community: false, pro: true },
  { name: '合规审计日志（Audit Log）', community: false, pro: true },
  { name: '完整白标（移除 Powered by 标识）', community: false, pro: true },
  { name: '官方邮件支持与 1 个工作日内响应', community: false, pro: true },
];

const FULL_FEATURE_GROUPS = [
  {
    category: '数据室与文档管理',
    items: [
      { name: '不限团队成员、文档、文件夹与数据室数量', community: true, pro: true },
      { name: '批量上传与版本追踪', community: true, pro: true },
      { name: '支持 PDF / Office / 图片 / 视频 / Markdown', community: true, pro: true },
      { name: '全文检索（PDF / Office / Markdown）', community: false, pro: true },
    ],
  },
  {
    category: '分享控制与防泄密',
    items: [
      { name: '密码保护、有效期与下载开关', community: true, pro: true },
      { name: '邮箱验证码、邮箱/域名白名单与 NDA 门禁', community: true, pro: true },
      { name: '动态水印（允许下载时服务端烧录进 PDF）', community: true, pro: true },
      { name: '逐页阅读时长、地理位置与完整访问记录', community: true, pro: true },
      { name: '分析数据批量导出', community: false, pro: true },
    ],
  },
  {
    category: '身份、安全与品牌',
    items: [
      { name: 'SSO 单点登录（基于 Dex）', community: true, pro: true },
      { name: '自定义组织 Logo、品牌名称与数据室横幅', community: true, pro: true },
      { name: 'SSO 与 AD / LDAP / ADFS 目录同步', community: false, pro: true },
      { name: '合规审计日志（Audit Log）', community: false, pro: true },
      { name: '完整白标（移除 Powered by 标识）', community: false, pro: true },
    ],
  },
  {
    category: '技术支持',
    items: [
      { name: 'GitHub 与社区支持', community: true, pro: true },
      { name: '官方邮件支持与 1 个工作日内响应', community: false, pro: true },
    ],
  },
];

const FAQS = [
  {
    q: '社区开源版已经免费，为什么还需要私有化部署服务或专属托管？',
    a: '社区开源版已开放完整 VDR 核心功能且不限席位。如果团队不想花时间折腾 Linux 服务器、HTTPS 证书、企业发信 SMTP 和水印/视频调优，可选择 ¥1,999 一次性交付上线，或选择专属私有云托管由开发团队持续负责升级、备份与排障。',
  },
  {
    q: '私有化部署服务（¥1,999）和专属私有云托管（¥14,900/年）有什么区别？',
    a: '两者都部署在您自己的云账号内，不限成员和访客（手头没服务器也可协助 10 分钟开一台约 ¥100–¥150/月 的独立云主机）。私有化部署是一次性交付并附带 14 天排障保障，之后归贵司自行运维；专属托管则由我们长期负责升级、性能调优、定期备份验证与 1 个工作日内运维支持。',
  },
  {
    q: '停止续订专属托管后，系统和数据会受影响吗？',
    a: '不会。部署前 14 天若因环境问题无法顺利运行支持全额退款；系统和数据始终在您的云账号内，后续即使停订托管，服务与历史链接仍正常运行，交接凭据即可自行接管。',
  },
  {
    q: '云主机资源大概需要什么配置和花费？',
    a: '配置主要取决于文档和视频量，与人数无关。以 PDF / Office 为主的中小团队，2–4 核 / 4GB 内存云主机（阿里云 / 腾讯云约 ¥100–¥200/月）即可流畅运行；若有大量高清视频转码，建议 8 核 / 16GB。云厂商费用由您直接支付。',
  },
  {
    q: '如何付款与开具发票？支持集成商合作吗？',
    a: '国内企业与系统集成商（ISV）支持对公银行转账、签署正式采购合同并开具增值税发票；Pro 企业版与定制方案支持评估买断、年度维保及 OEM 集成。海外客户支持 PayPal / 信用卡及跨境电汇（SWIFT）。',
  },
];

function renderFeatureCell(value, planName, featureName) {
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
      className="inline-flex h-6 w-6 items-center justify-center rounded-full bg-gray-100 text-gray-400"
      aria-label={`${planName} 不支持 ${featureName}`}
    >
      <X className="h-3.5 w-3.5" strokeWidth={2.5} aria-hidden="true" />
    </span>
  );
}

export function PricingContent() {
  const [activeFaq, setActiveFaq] = useState(null);
  const [showFullFeatures, setShowFullFeatures] = useState(false);
  const [contactModalTitle, setContactModalTitle] = useState(null);
  const [copiedEmail, setCopiedEmail] = useState(false);

  useEffect(() => {
    if (!contactModalTitle) return undefined;
    const handleKeyDown = (event) => {
      if (event.key === 'Escape') {
        setContactModalTitle(null);
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [contactModalTitle]);

  const handleCopyEmail = async () => {
    try {
      await navigator.clipboard.writeText(CONTACT_EMAIL);
      setCopiedEmail(true);
      setTimeout(() => setCopiedEmail(false), 2000);
    } catch {
      // Clipboard API unavailable in non-secure contexts
    }
  };

  return (
    <div className="bg-white">
      {/* Hero & Pricing Cards */}
      <div className="px-6 pt-12 pb-16 sm:pt-16 sm:pb-20 lg:px-8">
        <div className="mx-auto max-w-3xl text-center">
          <h1 className="text-4xl font-bold tracking-tight text-gray-900 sm:text-5xl">
            透明定价，告别按席位收费
          </h1>
          <p className="mt-4 text-base leading-7 text-gray-600">
            所有方案均不限团队人数与访客数量，文件 100% 留在您自己的服务器。
          </p>
        </div>

        {/* 3-Column Pricing Cards */}
        <div className="mx-auto mt-12 grid max-w-6xl grid-cols-1 gap-6 lg:grid-cols-3 lg:items-stretch">
          {/* Tier 1: Community */}
          <div className="flex flex-col justify-between rounded-2xl border border-gray-200 bg-white p-7 shadow-sm transition hover:border-gray-300">
            <div>
              <h3 className="text-lg font-bold tracking-tight text-gray-900">社区开源版</h3>
              <p className="mt-1.5 text-sm text-gray-500">
                适合有运维能力的技术团队自主部署
              </p>

              <div className="mt-5 flex items-baseline whitespace-nowrap">
                <span className="text-4xl font-bold tracking-tight text-gray-900">¥0</span>
                <span className="ml-1.5 text-sm font-medium text-gray-500">/ 永久免费</span>
              </div>
              <p className="mt-1 text-xs text-gray-400">Docker 一键自主部署</p>

              <ul className="mt-6 space-y-3 border-t border-gray-100 pt-6 text-sm text-gray-600">
                <li className="flex items-start gap-2.5">
                  <Check className="mt-0.5 h-4 w-4 flex-shrink-0 text-emerald-600" />
                  <span>完整 VDR：数据室、动态水印、NDA 与逐页分析</span>
                </li>
                <li className="flex items-start gap-2.5">
                  <Check className="mt-0.5 h-4 w-4 flex-shrink-0 text-emerald-600" />
                  <span>不限成员席位、数据室与分享链接数量</span>
                </li>
                <li className="flex items-start gap-2.5">
                  <Check className="mt-0.5 h-4 w-4 flex-shrink-0 text-emerald-600" />
                  <span>本地磁盘存储，支持云盘导入与版本刷新</span>
                </li>
                <li className="flex items-start gap-2.5">
                  <Check className="mt-0.5 h-4 w-4 flex-shrink-0 text-emerald-600" />
                  <span>原生远程 MCP Server，支持 AI Agent 接入</span>
                </li>
              </ul>
            </div>

            <div className="mt-8 pt-4">
              <a
                href="https://github.com/coneshare/coneshare-compose"
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex w-full items-center justify-center rounded-md border border-gray-300 bg-white px-4 py-2.5 text-sm font-semibold text-gray-900 shadow-sm transition hover:bg-gray-50"
              >
                通过 Docker 免费部署
                <ExternalLink className="ml-1.5 h-3.5 w-3.5 text-gray-400" />
              </a>
              <div className="mt-2.5 text-center">
                <a
                  href="https://github.com/coneshare/coneshare"
                  target="_blank"
                  rel="noopener noreferrer"
                  className="text-xs font-medium text-gray-500 hover:text-gray-900"
                >
                  前往 GitHub 查看源码 &rarr;
                </a>
              </div>
            </div>
          </div>

          {/* Tier 2: Done-For-You Setup */}
          <div className="relative flex flex-col justify-between rounded-2xl border-2 border-gray-900 bg-white p-7 shadow-md">
            <div>
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-lg font-bold tracking-tight text-gray-900">私有化部署服务</h3>
                <span className="rounded-full bg-emerald-50 px-2.5 py-0.5 text-xs font-semibold text-emerald-700">
                  最快上线
                </span>
              </div>
              <p className="mt-1.5 text-sm text-gray-500">
                官方工程师一次性交付，无持续订阅绑定
              </p>

              <div className="mt-5 flex items-baseline whitespace-nowrap">
                <span className="text-4xl font-bold tracking-tight text-gray-900">¥1,999</span>
                <span className="ml-1.5 text-sm font-medium text-gray-500">/ 一次性付费</span>
              </div>
              <p className="mt-1 text-xs text-gray-400">1–2 个工作日交付 · 交付后自主运维</p>

              <ul className="mt-6 space-y-3 border-t border-gray-100 pt-6 text-sm text-gray-600">
                <li className="flex items-start gap-2.5">
                  <Check className="mt-0.5 h-4 w-4 flex-shrink-0 text-emerald-600" />
                  <span>自有云主机生产部署（无服务器可协助开户）</span>
                </li>
                <li className="flex items-start gap-2.5">
                  <Check className="mt-0.5 h-4 w-4 flex-shrink-0 text-emerald-600" />
                  <span>专属域名、自动 HTTPS 与企业发信 SMTP 配置</span>
                </li>
                <li className="flex items-start gap-2.5">
                  <Check className="mt-0.5 h-4 w-4 flex-shrink-0 text-emerald-600" />
                  <span>存储、网盘导入与动态水印预览调优</span>
                </li>
                <li className="flex items-start gap-2.5">
                  <Check className="mt-0.5 h-4 w-4 flex-shrink-0 text-emerald-600" />
                  <span>1 次管理员远程上手 + 14 天交付排障保障</span>
                </li>
              </ul>
            </div>

            <div className="mt-8 pt-4">
              <button
                type="button"
                onClick={() => setContactModalTitle('预约私有化部署（¥1,999）')}
                className="inline-flex w-full items-center justify-center rounded-md bg-gray-900 px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-gray-800"
              >
                预约私有化部署（¥1,999）
                <ArrowRight className="ml-1.5 h-4 w-4" />
              </button>
              <p className="mt-2.5 text-center text-xs text-gray-400">
                微信 1 对 1 沟通或邮件预约
              </p>
            </div>
          </div>

          {/* Tier 3: Managed BYOC */}
          <div className="flex flex-col justify-between rounded-2xl border border-gray-200 bg-white p-7 shadow-sm transition hover:border-gray-300">
            <div>
              <h3 className="text-lg font-bold tracking-tight text-gray-900">专属私有云托管</h3>
              <p className="mt-1.5 text-sm text-gray-500">
                部署在您的云账号内，由官方持续升级与运维
              </p>

              <div className="mt-5 flex items-baseline whitespace-nowrap">
                <span className="text-4xl font-bold tracking-tight text-gray-900">¥14,900</span>
                <span className="ml-1.5 text-sm font-medium text-gray-500">/ 年</span>
                <span className="ml-2 rounded bg-emerald-50 px-1.5 py-0.5 text-[11px] font-semibold text-emerald-700">
                  省 17%
                </span>
              </div>
              <p className="mt-1 text-xs text-gray-400">
                或 ¥1,490/月（3 个月起订）· 14 天退款保证
              </p>

              <ul className="mt-6 space-y-3 border-t border-gray-100 pt-6 text-sm text-gray-600">
                <li className="flex items-start gap-2.5">
                  <Check className="mt-0.5 h-4 w-4 flex-shrink-0 text-emerald-600" />
                  <span>包含私有化部署服务的全部交付内容</span>
                </li>
                <li className="flex items-start gap-2.5">
                  <Check className="mt-0.5 h-4 w-4 flex-shrink-0 text-emerald-600" />
                  <span>大文件转码与视频流播放性能调优</span>
                </li>
                <li className="flex items-start gap-2.5">
                  <Check className="mt-0.5 h-4 w-4 flex-shrink-0 text-emerald-600" />
                  <span>低峰期安全升级与定期数据库备份验证</span>
                </li>
                <li className="flex items-start gap-2.5">
                  <Check className="mt-0.5 h-4 w-4 flex-shrink-0 text-emerald-600" />
                  <span>1 个工作日内响应支持 · 停订后数据仍可用</span>
                </li>
              </ul>
            </div>

            <div className="mt-8 pt-4">
              <button
                type="button"
                onClick={() => setContactModalTitle('申请专属私有云托管')}
                className="inline-flex w-full items-center justify-center rounded-md border border-gray-300 bg-white px-4 py-2.5 text-sm font-semibold text-gray-900 shadow-sm transition hover:bg-gray-50"
              >
                申请专属私有云托管
                <ArrowRight className="ml-1.5 h-4 w-4" />
              </button>
              <p className="mt-2.5 text-center text-xs text-gray-400">
                微信 1 对 1 沟通或邮件预约
              </p>
            </div>
          </div>
        </div>

        {/* Single Unified Trust Strip */}
        <p className="mx-auto mt-8 max-w-4xl text-center text-xs text-gray-500">
          支持国内对公银行转账、采购合同与增值税发票 · 零厂商锁定（海外支持 PayPal / 信用卡 / SWIFT）
        </p>

        {/* Compact Pro / Enterprise / Hourly Support Strip */}
        <div className="mx-auto mt-10 max-w-6xl rounded-2xl border border-gray-200 bg-gray-50/70 p-6 sm:p-7">
          <div className="flex flex-col gap-5 lg:flex-row lg:items-center lg:justify-between">
            <div className="max-w-3xl">
              <h3 className="text-base font-bold text-gray-900 sm:text-lg">
                Pro 企业版、私有化定制与系统集成商（ISV）合作
              </h3>
              <p className="mt-2 text-sm leading-6 text-gray-600">
                <strong>Pro 企业版（¥19,900/年起，支持买断与维保）</strong>包含完整白标、AD/LDAP 同步、全文检索与合规审计日志；<strong>私有化定制与集成合作（¥69,900/年起）</strong>支持多租户、高可用集群及纯内网离线交付。
              </p>
              <p className="mt-2 text-xs text-gray-500">
                仅需单次部署指导或排障？另提供按需技术支持 <strong className="text-gray-700">¥1,000 / 小时</strong>（按实际工时预约）。
              </p>
            </div>

            <div className="lg:w-56 lg:flex-shrink-0">
              <button
                type="button"
                onClick={() => setContactModalTitle('企业版 / 定制与合作咨询')}
                className="inline-flex w-full items-center justify-center rounded-md border border-gray-300 bg-white px-4 py-2.5 text-sm font-semibold text-gray-900 shadow-sm transition hover:bg-gray-50"
              >
                微信 / 邮件联系团队
                <ArrowRight className="ml-1.5 h-4 w-4" />
              </button>
            </div>
          </div>
        </div>
      </div>

      {/* Concise Feature Diff + Expandable Full Table */}
      <div className="border-t border-gray-100 bg-white py-14 sm:py-16">
        <div className="mx-auto max-w-5xl px-6 lg:px-8">
          <div className="text-center">
            <h2 className="text-2xl font-bold tracking-tight text-gray-900">
              社区开源版 vs Pro 企业版
            </h2>
            <p className="mt-2 text-sm text-gray-500">
              开源版已包含全部核心 VDR 能力，Pro 企业版侧重合规审计与企业目录集成
            </p>
          </div>

          <div className="mt-8 overflow-x-auto rounded-xl border border-gray-200 shadow-sm">
            <table className="min-w-full divide-y divide-gray-200 text-left text-sm">
              <thead className="bg-gray-50">
                <tr>
                  <th scope="col" className="px-6 py-3.5 font-semibold text-gray-900">
                    核心差异项
                  </th>
                  <th scope="col" className="w-36 px-4 py-3.5 text-center font-semibold text-gray-900">
                    社区开源版
                  </th>
                  <th scope="col" className="w-36 px-4 py-3.5 text-center font-semibold text-gray-900">
                    Pro 企业版
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-200 bg-white">
                {!showFullFeatures
                  ? KEY_DIFF_ITEMS.map((item) => (
                      <tr key={item.name} className="hover:bg-gray-50/50">
                        <td className="px-6 py-3 text-gray-700">{item.name}</td>
                        <td className="px-4 py-3 text-center">
                          {renderFeatureCell(item.community, '社区开源版', item.name)}
                        </td>
                        <td className="px-4 py-3 text-center">
                          {renderFeatureCell(item.pro, 'Pro 企业版', item.name)}
                        </td>
                      </tr>
                    ))
                  : FULL_FEATURE_GROUPS.map((group) => (
                      <Fragment key={group.category}>
                        <tr className="bg-gray-50/80">
                          <th
                            colSpan={3}
                            scope="colgroup"
                            className="px-6 py-2.5 text-xs font-semibold text-gray-900"
                          >
                            {group.category}
                          </th>
                        </tr>
                        {group.items.map((item) => (
                          <tr key={`${group.category}-${item.name}`} className="hover:bg-gray-50/50">
                            <td className="px-6 py-3 text-gray-700">{item.name}</td>
                            <td className="px-4 py-3 text-center">
                              {renderFeatureCell(item.community, '社区开源版', item.name)}
                            </td>
                            <td className="px-4 py-3 text-center">
                              {renderFeatureCell(item.pro, 'Pro 企业版', item.name)}
                            </td>
                          </tr>
                        ))}
                      </Fragment>
                    ))}
              </tbody>
            </table>
          </div>

          <div className="mt-4 text-center">
            <button
              type="button"
              onClick={() => setShowFullFeatures((prev) => !prev)}
              className="inline-flex items-center gap-1 text-xs font-medium text-gray-500 transition hover:text-gray-900"
            >
              <span>{showFullFeatures ? '收起完整功能清单' : '展开查看完整功能清单'}</span>
              <ChevronDown
                className={`h-3.5 w-3.5 transition-transform ${showFullFeatures ? 'rotate-180' : ''}`}
              />
            </button>
          </div>
        </div>
      </div>

      {/* FAQ + Dedicated WeChat Contact Section */}
      <div className="border-t border-gray-200 bg-gray-50 py-16 sm:py-20">
        <div className="mx-auto max-w-4xl px-6 lg:px-8">
          <h2 className="text-center text-2xl font-bold tracking-tight text-gray-900">
            常见问题
          </h2>

          <div className="mt-8 space-y-3">
            {FAQS.map((faq, index) => {
              const isOpen = activeFaq === index;
              return (
                <div
                  key={faq.q}
                  className="overflow-hidden rounded-xl border border-gray-200 bg-white shadow-sm"
                >
                  <button
                    type="button"
                    onClick={() => setActiveFaq(isOpen ? null : index)}
                    className="flex w-full items-center justify-between px-5 py-4 text-left text-sm font-semibold text-gray-900 transition hover:bg-gray-50/80 sm:text-base"
                  >
                    <span>{faq.q}</span>
                    <ChevronDown
                      className={`ml-4 h-4 w-4 flex-shrink-0 text-gray-500 transition-transform duration-200 ${
                        isOpen ? 'rotate-180 text-gray-900' : ''
                      }`}
                    />
                  </button>
                  {isOpen && (
                    <div className="border-t border-gray-100 bg-gray-50/40 px-5 pb-4 pt-3 text-sm leading-relaxed text-gray-600">
                      {faq.a}
                    </div>
                  )}
                </div>
              );
            })}
          </div>

          {/* Single Clean WeChat + Email Contact Card */}
          <div className="mt-14 rounded-2xl border border-gray-200 bg-white p-6 shadow-sm sm:p-8">
            <div className="flex flex-col items-center justify-between gap-8 sm:flex-row">
              <div className="flex-1 text-center sm:text-left">
                <h3 className="text-lg font-bold text-gray-900">
                  需要评估部署方案或获取正式报价？
                </h3>
                <p className="mt-2 text-sm leading-6 text-gray-600">
                  私有化部署、专属托管、对公合同开票或集成商合作，扫码添加技术团队微信 1 对 1 沟通（备注「Coneshare」）。
                </p>

                <div className="mt-5 flex flex-wrap items-center justify-center gap-3 sm:justify-start">
                  <button
                    type="button"
                    onClick={handleCopyEmail}
                    className="inline-flex items-center gap-1.5 rounded-md border border-gray-300 bg-white px-3.5 py-2 text-xs font-medium text-gray-700 transition hover:bg-gray-50"
                  >
                    <Copy className="h-3.5 w-3.5 text-gray-400" />
                    <span>{copiedEmail ? '已复制邮箱' : CONTACT_EMAIL}</span>
                  </button>
                  <Link
                    href="/zh/demo"
                    className="inline-flex items-center rounded-md bg-gray-900 px-3.5 py-2 text-xs font-semibold text-white transition hover:bg-gray-800"
                  >
                    体验线上演示环境
                  </Link>
                </div>

                <p className="mt-3 text-xs text-gray-400">
                  开源部署交流 QQ 群：<span className="font-mono text-gray-600 select-all">{QQ_GROUP}</span>
                </p>
              </div>

              <div className="flex flex-col items-center rounded-xl border border-gray-100 bg-gray-50/60 p-3">
                <Image
                  src="/wechat.JPG"
                  alt="微信扫码联系 Coneshare 技术团队"
                  width={220}
                  height={275}
                  className="h-auto w-40 rounded-lg bg-white"
                />
                <span className="mt-2 text-xs font-medium text-gray-500">
                  微信扫码 1 对 1 咨询
                </span>
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* Contact Modal triggered by CTA buttons */}
      {contactModalTitle && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4 backdrop-blur-sm"
          role="dialog"
          aria-modal="true"
          aria-labelledby="pricing-contact-modal-title"
          onClick={() => setContactModalTitle(null)}
        >
          <div
            className="relative w-full max-w-sm rounded-2xl bg-white p-6 text-center shadow-xl"
            onClick={(event) => event.stopPropagation()}
          >
            <button
              type="button"
              onClick={() => setContactModalTitle(null)}
              aria-label="关闭弹窗"
              className="absolute right-4 top-4 rounded-full p-1 text-gray-400 transition hover:bg-gray-100 hover:text-gray-600"
            >
              <X className="h-5 w-5" />
            </button>

            <h3
              id="pricing-contact-modal-title"
              className="text-base font-bold text-gray-900"
            >
              {contactModalTitle}
            </h3>
            <p className="mt-1.5 text-xs text-gray-500">
              扫码添加技术团队微信 1 对 1 沟通，备注「Coneshare」
            </p>

            <div className="mt-4 flex justify-center">
              <Image
                src="/wechat.JPG"
                alt="微信扫码联系 Coneshare 技术团队"
                width={240}
                height={300}
                className="h-auto w-52 rounded-xl border border-gray-100"
              />
            </div>

            <div className="mt-5 border-t border-gray-100 pt-4 text-xs text-gray-500">
              <div className="flex items-center justify-center gap-2">
                <span>或发邮件至</span>
                <a
                  href={`mailto:${CONTACT_EMAIL}?subject=${encodeURIComponent(contactModalTitle)}`}
                  className="font-mono font-medium text-gray-800 underline decoration-gray-300 underline-offset-2 hover:text-gray-900"
                >
                  {CONTACT_EMAIL}
                </a>
                <button
                  type="button"
                  onClick={handleCopyEmail}
                  className="rounded px-1.5 py-0.5 text-gray-500 hover:bg-gray-100 hover:text-gray-800"
                >
                  {copiedEmail ? '已复制' : '复制'}
                </button>
              </div>
              <p className="mt-1.5 text-gray-400">
                管理员交流 QQ 群：<span className="font-mono text-gray-600 select-all">{QQ_GROUP}</span>
              </p>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
