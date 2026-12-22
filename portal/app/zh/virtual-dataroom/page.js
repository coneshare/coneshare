import Link from 'next/link';
import Image from 'next/image';
import {
  Briefcase,
  Scale,
  ClipboardCheck,
  TrendingUp,
  CheckCircle,
  ArrowRight,
} from 'lucide-react';
import { DataroomWorkflowShowcase } from '../../../components/DataroomWorkflowShowcase';
import { ZoomableImage } from '../../../components/ZoomableImage';

export const metadata = {
  title: '安全私有化虚拟数据室 (VDR) | Coneshare',
  description:
    '部署在自有服务器的安全私有化虚拟数据室，支持从 Nextcloud、Google Drive、Dropbox 导入同步文件。一室多链分权、隔离文档问答与逐页阅读追踪，数据完全自主可控。',
  keywords: [
    '虚拟数据室',
    '私有化数据室',
    '开源数据室',
    '安全文档分享',
    'DocSend 替代品',
    '数据室追踪',
    '客户交付门户',
  ],
  alternates: {
    canonical: '/zh/virtual-dataroom',
  },
};

export default function ZhVirtualDataroomPage() {
  const useCases = [
    {
      name: '大客户交付与售前空间',
      description:
        '将方案书、报价单、安全合规包与合同草案聚合成专属品牌空间，精准掌握决策人阅读进度。',
      icon: Briefcase,
    },
    {
      name: '法务合规与董事会治理',
      description:
        '向董事会成员、外部律师或合作机构定向分发会议材料、知识产权文档与保密协议，支持邮箱验证与动态水印。',
      icon: Scale,
    },
    {
      name: '外部审计与供应商评审',
      description:
        '向审计机构、监管检查方或供应链伙伴开放受控材料目录，无需导出复制多份文件即可完成核验与问答。',
      icon: ClipboardCheck,
    },
    {
      name: '投融资与并购尽调',
      description:
        '用同一份底层目录同时对接多家投资机构或合作方，按链接隔离目录可见范围与加密 Q&A 记录。',
      icon: TrendingUp,
    },
  ];

  const steps = [
    {
      number: '01',
      title: '网盘导入同步与自定义目录整理',
      description:
        '支持直接上传至企业自有服务器本地磁盘，或从 Nextcloud、Google Drive、Dropbox 按需导入选定文件编排数据室目录。源文件更新版本时可一键刷新同步，已发出的数据室链接自动呈现最新版。',
      image: '/screenshots/feat-vdr-add-content.png',
    },
    {
      number: '02',
      title: '多维安全管控与动态水印',
      description:
        '按链接独立设置访问密码、有效期、邮箱白名单、保密协议（NDA）签署及下载开关。开启防拍照动态水印后，在线预览与下载 PDF 均由后台直接写入访客邮箱、IP 与访问时间。',
      image: '/screenshots/hero-zh-3-share-link.png',
    },
    {
      number: '03',
      title: '逐页深度分析访客行为',
      description:
        '无需再靠猜测判断外部合作方是否认真审阅材料。实时追踪访问人次、重访记录、下载动作、逐页停留秒数以及视频观看分段（包含静音状态与播放倍速）。',
      image: '/screenshots/hero-zh-4-analytics.png',
    },
    {
      number: '04',
      title: '即时触发下游协同工作流',
      description:
        '不错过任何关键协作信号。当外部联系人重访数据室或客户下载合同草案时，系统支持通过 Webhook 对接企业微信、飞书、钉钉、Slack 群机器人，或自动触发内部 CRM 与审批流程。',
      image: '/screenshots/feat-automations.png',
    },
  ];

  const faqs = [
    {
      q: '相比公有云 SaaS 数据室，Coneshare 如何确保文件安全？',
      a: '公有云平台会将您的敏感商业文件存储在企业安全边界之外的第三方多租户服务器上。Coneshare 运行在您自有的服务器基础设施内，文档默认保存在自有服务器本地磁盘，并可按需从 Nextcloud、Google Drive、Dropbox 导入文件。文档预览与水印处理均在您的服务器内完成，确保敏感数据不外流。',
    },
    {
      q: 'Coneshare 是否支持动态 PDF 水印？',
      a: '完全支持。一旦对某个分享链接或单个文件启用水印，Coneshare 会由后台直接把访客邮箱、IP 与访问时间写入在线预览页面和下载的 PDF 文件内部，有力震慑未经授权的截屏与翻拍传播。',
    },
    {
      q: '数据室内的文档问答 (Q&A) 是如何运作的？',
      a: 'Coneshare 允许管理员在任意分享链接上开启安全问答模块。外部查阅者可以直接对具体文件提问，团队在统一后台集中分配与回复，告别零散混乱的邮件往来。各个链接的问答相互隔离，外部各方彼此完全不可见。',
    },
    {
      q: '私有化部署 Coneshare 难度大吗？',
      a: '非常简单。Coneshare 专为私有化部署而设计。通过提供的 Docker Compose 配置，仅需几分钟即可在自有服务器或私有云中启动完整服务，彻底拥有数据库日志、元数据与访客分析记录。',
    },
  ];

  const faqJsonLd = {
    '@context': 'https://schema.org',
    '@type': 'FAQPage',
    mainEntity: faqs.map((faq) => ({
      '@type': 'Question',
      name: faq.q,
      acceptedAnswer: {
        '@type': 'Answer',
        text: faq.a,
      },
    })),
  };

  return (
    <>
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{ __html: JSON.stringify(faqJsonLd) }}
      />
      <div className="bg-white">
        {/* Split Hero Section */}
        <section className="border-b border-gray-100 bg-gradient-to-b from-gray-50/80 via-white to-white">
          <div className="mx-auto max-w-7xl px-6 py-14 sm:py-20 lg:px-8">
            <div className="grid gap-10 lg:grid-cols-12 lg:items-center lg:gap-12">
              <div className="lg:col-span-5 text-left">
                <h1 className="text-3xl font-bold tracking-tight text-gray-900 sm:text-5xl sm:leading-[1.15]">
                  企业级安全数据室，数据完全自主掌控
                </h1>
                <p className="mt-5 text-base leading-7 text-gray-600 sm:text-lg">
                  不限数据室数量与访客人数，以远低于传统 VDR 的成本获得全套安全管控。无论是客户提案交付、合规审计、董事会文件还是融资尽调，文件全部留在自有服务器，一套工具搞定安全协作与权限追踪。
                </p>
                <div className="mt-8 flex flex-wrap items-center gap-4">
                  <Link
                    href="/zh/demo"
                    className="rounded-md bg-gray-900 px-5 py-3 text-sm font-semibold text-white shadow-sm hover:bg-gray-800 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-gray-900"
                  >
                    查看在线演示
                  </Link>
                  <Link
                    href="/zh/pricing"
                    className="rounded-md border border-gray-300 bg-white px-5 py-3 text-sm font-semibold text-gray-900 shadow-sm hover:bg-gray-50 inline-flex items-center gap-1.5"
                  >
                    部署方案与定价 <span aria-hidden="true">→</span>
                  </Link>
                </div>
              </div>

              <div className="lg:col-span-7">
                <div className="overflow-hidden rounded-xl border border-gray-200 bg-white shadow-xl">
                  <ZoomableImage
                    src="/screenshots/feat-vdr-multi-link.png"
                    alt="ConeShare 虚拟数据室一室多链管理与访客会话统计界面"
                    width={1440}
                    height={900}
                    className="w-full h-auto object-contain"
                  />
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* Interactive VDR Workflow Showcase */}
        <section className="bg-gray-50/50 border-b border-gray-100 py-16 sm:py-20">
          <div className="mx-auto max-w-5xl px-6 lg:px-8">
            <div className="mx-auto max-w-2xl text-center mb-10">
              <h2 className="text-2xl font-bold tracking-tight text-gray-900 sm:text-3xl">
                精细分权、隔离问答、品牌门户与审计追踪合一
              </h2>
            </div>
            <DataroomWorkflowShowcase locale="zh" />
          </div>
        </section>

        {/* Trust & Integrations Bar */}
        <div className="bg-gray-50 border-y border-gray-100 py-10">
          <div className="mx-auto max-w-5xl px-6 lg:px-8 text-center">
            <p className="text-xs font-semibold uppercase tracking-wider text-gray-500 mb-6">
              与您现有的企业存储无缝结合
            </p>
            <div className="flex flex-wrap items-center justify-center gap-x-12 gap-y-6 font-semibold text-gray-700">
              <span className="flex items-center gap-2">Nextcloud</span>
              <span className="text-gray-300">|</span>
              <span className="flex items-center gap-2">Google Drive</span>
              <span className="text-gray-300">|</span>
              <span className="flex items-center gap-2">Dropbox</span>
            </div>
          </div>
        </div>

        {/* General-Purpose Use Cases Section */}
        <section className="mx-auto max-w-5xl px-6 lg:px-8 py-16 sm:py-20 border-b border-gray-100">
          <div className="mx-auto max-w-2xl text-center mb-12">
            <h2 className="text-3xl font-bold tracking-tight text-gray-900 sm:text-4xl">
              一套数据室，覆盖各类高敏感对外文件协作
            </h2>
            <p className="mt-4 text-base text-gray-600">
              从售前交付、法务合规到财务审计与投融资，在不同对外协作场景中统一实现权限隔离、水印防泄密与行为追溯。
            </p>
          </div>
          <div className="grid grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-4">
            {useCases.map((item) => (
              <div
                key={item.name}
                className="flex flex-col rounded-2xl border border-gray-200 bg-white p-6 shadow-sm"
              >
                <div className="mb-4 flex h-10 w-10 items-center justify-center rounded-lg bg-gray-900 text-white">
                  <item.icon className="h-5 w-5" aria-hidden="true" />
                </div>
                <h3 className="text-base font-semibold text-gray-900">{item.name}</h3>
                <p className="mt-2 text-sm leading-6 text-gray-600">{item.description}</p>
              </div>
            ))}
          </div>
        </section>

        {/* What is VDR & Why Coneshare Section */}
        <div className="mx-auto max-w-5xl px-6 lg:px-8 py-20 border-b border-gray-150">
          <div className="grid gap-16 lg:grid-cols-2">
            {/* Left Column */}
            <div>
              <h2 className="text-3xl font-bold tracking-tight text-gray-900">
                什么是虚拟数据室 (VDR)？
              </h2>
              <p className="mt-6 text-base leading-7 text-gray-600">
                虚拟数据室（Virtual Data Room，简称 VDR）是面向外部组织协作的高安全级文档空间，广泛用于大客户交付与售前方案、法务与董事会材料分发、外部审计核验、合作伙伴赋能及投融资尽调等场景。
              </p>
              <p className="mt-4 text-base leading-7 text-gray-600">
                相比“发出即失联”的普通网盘链接，VDR 支持按不同外部协作方精细配置目录权限、前置 NDA 签署、叠加防拍照动态水印、按链接隔离文档问答，并实时追踪每位访客的逐页阅读时长，让机密资料外发后依然全程受控。
              </p>
            </div>

            {/* Right Column */}
            <div>
              <h2 className="text-3xl font-bold tracking-tight text-gray-900">
                为什么选择 Coneshare？
              </h2>
              <ul className="mt-6 space-y-5">
                <li className="flex items-start gap-3">
                  <CheckCircle className="h-6 w-6 text-gray-950 shrink-0 mt-0.5" />
                  <div>
                    <h4 className="font-semibold text-gray-900">数据主权优先</h4>
                    <p className="text-sm text-gray-600 mt-1">所有源文件与浏览记录均保存在企业自有服务器，彻底规避公有云泄密与数据出境风险。</p>
                  </div>
                </li>
                <li className="flex items-start gap-3">
                  <CheckCircle className="h-6 w-6 text-gray-950 shrink-0 mt-0.5" />
                  <div>
                    <h4 className="font-semibold text-gray-900">完全免费的开源核心</h4>
                    <p className="text-sm text-gray-600 mt-1">采用 MIT 协议开源，核心功能完整免费且不限团队席位。如需省心快速上线，也可选购官方一次性私有化部署服务或专属私有云托管。</p>
                  </div>
                </li>
                <li className="flex items-start gap-3">
                  <CheckCircle className="h-6 w-6 text-gray-950 shrink-0 mt-0.5" />
                  <div>
                    <h4 className="font-semibold text-gray-900">一键云端文件增量同步</h4>
                    <p className="text-sm text-gray-600 mt-1">无缝对接 Nextcloud 或 Google Drive 等网盘，当源文件发生版本更迭时，只需点击一次即可同步更新，外发链接永久有效。</p>
                  </div>
                </li>
              </ul>
            </div>
          </div>
        </div>

        {/* Step-by-Step Value Flow */}
        <div className="border-b border-gray-100 py-20 sm:py-28 space-y-24 sm:space-y-36">
          <div className="mx-auto max-w-4xl px-6 lg:px-8 text-center">
            <h2 className="text-3xl font-bold tracking-tight text-gray-900 sm:text-4xl">
              四步轻松实现对外文档安全管控
            </h2>
            <p className="mt-4 text-base text-gray-600">
              无需改变团队现有的网盘使用习惯，四步完成从数据室搭建到商务跟进的全流程。
            </p>
          </div>

          {steps.map((step, idx) => (
            <div key={step.number} className="mx-auto max-w-5xl px-6 lg:px-8">
              <div className={`grid gap-12 lg:grid-cols-12 lg:items-center ${idx % 2 === 1 ? 'lg:flex-row-reverse' : ''}`}>
                <div className={`lg:col-span-5 ${idx % 2 === 1 ? 'lg:order-last' : ''}`}>
                  <div className="flex items-center gap-3">
                    <span className="text-3xl font-bold text-gray-400">{step.number}</span>
                    <h3 className="text-2xl font-bold tracking-tight text-gray-900">{step.title}</h3>
                  </div>
                  <p className="mt-4 text-sm leading-6 text-gray-600">{step.description}</p>
                </div>
                <div className="lg:col-span-7">
                  <div className="rounded-xl border border-gray-200 bg-white p-2 shadow-lg overflow-hidden">
                    <Image
                      src={step.image}
                      alt={step.title}
                      width={1000}
                      height={625}
                      className="w-full h-auto rounded-lg border border-gray-100"
                    />
                  </div>
                </div>
              </div>
            </div>
          ))}
        </div>

        {/* Comparison Section */}
        <div className="mx-auto max-w-5xl px-6 lg:px-8 py-16 sm:py-24">
          <h2 className="text-3xl font-bold tracking-tight text-gray-900 text-center">Coneshare 与商业 SaaS 方案对比</h2>
          <p className="text-base text-gray-600 text-center mt-4 max-w-2xl mx-auto">
            对比私有化部署架构与传统公有云 VDR 在数据安全、分权灵活性与长期成本上的差异。
          </p>

          <div className="mt-12 overflow-x-auto rounded-xl border border-gray-200">
            <table className="min-w-full divide-y divide-gray-200 text-left text-sm">
              <thead className="bg-gray-50">
                <tr>
                  <th className="px-6 py-4 font-semibold text-gray-900">对比维度</th>
                  <th className="px-6 py-4 font-semibold text-gray-900">Coneshare (私有化部署)</th>
                  <th className="px-6 py-4 font-semibold text-gray-900">DocSend / 传统公有云 VDR</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-200 bg-white text-gray-700">
                <tr>
                  <td className="px-6 py-4 font-medium">数据主权</td>
                  <td className="px-6 py-4">完全可控（源文件与渲染缓存自始至终保留在企业自有服务器）</td>
                  <td className="px-6 py-4">否（文件被全量上传并托管在第三方公有云数据库中）</td>
                </tr>
                <tr>
                  <td className="px-6 py-4 font-medium">存储系统对接</td>
                  <td className="px-6 py-4">文件默认保存在自有服务器本地磁盘，并支持从 Nextcloud、Google Drive、Dropbox 按需导入与一键刷新</td>
                  <td className="px-6 py-4">仅支持公共网盘（Google Drive、Dropbox），无法支持私有化部署的存储（如 Nextcloud）</td>
                </tr>
                <tr>
                  <td className="px-6 py-4 font-medium">数据室权限管控</td>
                  <td className="px-6 py-4">单数据室支持多条独立专属链接，按接收方动态隔离可见目录、独立密码与内嵌加密 Q&amp;A</td>
                  <td className="px-6 py-4">仅支持基础文件夹聚合；不同对象若需不同目录权限需克隆多个空间，且无内嵌文档 Q&amp;A 板块</td>
                </tr>
                <tr>
                  <td className="px-6 py-4 font-medium">阅读行为深度分析</td>
                  <td className="px-6 py-4">逐页停留秒数与音视频段落追踪，支持通过 Webhook 对接企业微信、飞书、钉钉群机器人，及时掌握客户查阅动态</td>
                  <td className="px-6 py-4">具备精细逐页分析，但通知多依赖邮件与海外生态工具，对接国内办公 IM 与内部系统不够顺手</td>
                </tr>
                <tr>
                  <td className="px-6 py-4 font-medium">企业审计合规</td>
                  <td className="px-6 py-4">所有审计访问日志均存储在私有数据库中，可直接对接内部企业安全分析系统（如 SIEM）</td>
                  <td className="px-6 py-4">局限于 SaaS 控制台查看或手动导出 CSV，无法直接对接到内部监控架构</td>
                </tr>
                <tr>
                  <td className="px-6 py-4 font-medium">授权与计费模式</td>
                  <td className="px-6 py-4 font-semibold text-green-700">MIT 开源免费自建（不限坐席）；如需官方交付，可选一次性私有化部署或专属私有云托管</td>
                  <td className="px-6 py-4">从第一天起按坐席收取昂贵费用，随规模扩大成本陡增</td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>

        {/* Collapsible FAQ Accordion Section */}
        <div className="bg-gray-50 border-t border-gray-100 py-16 sm:py-24">
          <div className="mx-auto max-w-3xl px-6 lg:px-8">
            <h2 className="text-3xl font-bold tracking-tight text-gray-900 text-center mb-12">常见问题解答</h2>
            <div className="space-y-4">
              {faqs.map((faq, index) => (
                <details
                  key={index}
                  className="group rounded-xl border border-gray-200 bg-white p-6 [&_summary::-webkit-details-marker]:hidden"
                >
                  <summary className="flex cursor-pointer items-center justify-between gap-1.5 text-gray-900 font-semibold">
                    <span className="text-base">{faq.q}</span>
                    <span className="ml-1.5 flex-shrink-0 rounded-full bg-gray-50 p-1.5 text-gray-900 group-open:rotate-180 transition-transform duration-200">
                      <ArrowRight className="h-4 w-4 rotate-90" />
                    </span>
                  </summary>
                  <p className="mt-4 text-sm leading-6 text-gray-600 border-t border-gray-100 pt-4">
                    {faq.a}
                  </p>
                </details>
              ))}
            </div>
          </div>
        </div>

        {/* CTA Box */}
        <div className="mx-auto max-w-5xl px-6 lg:px-8 py-20 sm:py-28">
          <section className="rounded-2xl bg-gray-900 px-8 py-12 text-center text-white shadow-xl">
            <h2 className="text-3xl font-bold tracking-tight sm:text-4xl">立即将您的企业存储升级为安全虚拟数据室</h2>
            <p className="mt-4 text-base text-gray-200">
              将企业级安全保障、动态水印与访客追踪能力融为一体，同时享有完整的私有化掌控。
            </p>
            <div className="mt-8 flex items-center justify-center gap-6">
              <Link href="/zh/demo" className="rounded-md bg-white px-5 py-3 text-sm font-semibold text-gray-900 hover:bg-gray-100">
                体验在线演示
              </Link>
              <a
                href="https://github.com/coneshare/coneshare"
                target="_blank"
                rel="noopener noreferrer"
                className="text-sm font-semibold text-white hover:text-gray-200"
              >
                在 GitHub 上开始部署 <span aria-hidden="true">→</span>
              </a>
            </div>
          </section>
        </div>
      </div>
    </>
  );
}
