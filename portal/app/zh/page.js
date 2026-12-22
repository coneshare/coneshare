import Link from 'next/link';
import { features, solutions } from '../../lib/content';
import { HomepageMockupCarousel } from '../../components/HomepageMockupCarousel';
import { MultiFormatPreviewMockup } from '../../components/MultiFormatPreviewMockup';
import { VideoWalkthroughModal } from '../../components/VideoWalkthroughModal';

export const metadata = {
  title: '企业敏感文件受控外发与开源私有化虚拟数据室 (VDR) - Coneshare',
  description: '开源自托管的企业敏感文件受控外发与虚拟数据室（VDR）。把报价单、技术方案、图纸与尽调文件留在自有服务器，支持邮箱白名单、动态水印、保密协议签署与逐页阅读追踪。',
};

export default function ZhHomePage() {
  const getSolutionIcon = (slug) =>
    solutions.find((solution) => solution.slug === slug)?.icon;

  const zhUseCases = [
    {
      slug: 'engagement-visibility',
      name: '报价单与技术方案外发',
      description: '同一项目数据室按链接独立隐藏报价单，技术群看方案、商务群看全套；后台直写动态水印并记录逐页停留，防止二次转发与同行套价。',
      icon: getSolutionIcon('engagement-visibility'),
    },
    {
      slug: 'timely-follow-ups',
      name: '并购尽调与合规行业交付',
      description: '按外部机构隔离尽调底稿、医药申报资料与审计文件，支持邮箱白名单与保密协议（NDA）签署；文档全部留在自有服务器，满足金融、律所与医药合规要求。',
      icon: getSolutionIcon('timely-follow-ups'),
    },
    {
      slug: 'secure-fundraising',
      name: '融资路演与高密内部传达',
      description: '外发商业计划书（BP）、董事会材料或敏感制度文档时，实时掌握翻阅进度与转发轨迹，项目结束一键收回访问权限。',
      icon: getSolutionIcon('secure-fundraising'),
    },
  ];

  return (
    <>
      {/* Hero Section */}
      <div className="bg-white">
        <div className="relative isolate px-6 pt-14 lg:px-8">
          <div
            className="absolute inset-0 -z-10"
            style={{
              backgroundImage:
                'radial-gradient(circle at 1px 1px, #d1d5db 1px, transparent 0)',
              backgroundSize: '20px 20px',
              maskImage: 'linear-gradient(to bottom, white, transparent)',
            }}
            aria-hidden="true"
          />
          <div className="pt-4 sm:pt-6 pb-12 sm:pb-16">
            <div className="mx-auto max-w-3xl text-center">
              <div className="mb-6 flex justify-center">
                <Link
                  href="/zh/blog/coneshare-v2-0-0-forwarded-session-tracking-folder-sync-multi-arch-mcp"
                  className="inline-flex flex-wrap items-center justify-center gap-x-2 gap-y-1 rounded-full border border-gray-200 bg-white px-3.5 py-1.5 text-xs sm:text-sm text-gray-700 shadow-sm transition-colors hover:border-gray-300 hover:bg-gray-50"
                >
                  <span className="rounded-full bg-gray-900 px-2 py-0.5 text-[11px] font-semibold text-white">
                    v2.0 发布
                  </span>
                  <span className="font-medium text-gray-800">
                    转发追踪、文件夹同步、邮箱白名单与 ARM64 镜像
                  </span>
                  <span aria-hidden="true" className="text-gray-400">
                    →
                  </span>
                </Link>
              </div>
              <h1 className="text-4xl font-bold tracking-tight text-gray-900 sm:text-6xl">
                企业敏感文件受控外发与私有化数据室
              </h1>
              <p className="mt-6 text-lg leading-8 text-gray-600 max-w-2xl mx-auto">
                把报价单、技术方案、图纸和尽调文件留在自有服务器，对方用浏览器即可查看。支持邮箱白名单、动态水印与逐页阅读追踪，告别外发失控。
              </p>
              <div className="mt-10 flex items-center justify-center gap-x-6">
                <Link
                  href="/zh/demo"
                  className="rounded-md bg-gray-900 px-4 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-gray-800 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-gray-900"
                >
                  免费体验中文演示
                </Link>
                <VideoWalkthroughModal
                  buttonLabel="观看 2 分钟演示视频"
                  videoUrl="https://assets.coneshare.com/coneshare-walkthrough-v1.mp4"
                  posterUrl="https://assets.coneshare.com/coneshare.jpg"
                />
              </div>
            </div>
            <div className="mt-16 sm:mt-20 mx-auto max-w-5xl px-6 lg:px-8">
              <HomepageMockupCarousel locale="zh" />
            </div>
          </div>
        </div>
      </div>

      {/* Why Coneshare Section */}
      <div className="bg-white py-20 sm:py-24">
        <div className="mx-auto max-w-5xl px-6 lg:px-8">
          <div className="grid gap-10 lg:grid-cols-12 lg:items-start">
            <div className="lg:col-span-5">
              <p className="text-sm font-semibold uppercase tracking-wide text-gray-600">为什么选择 Coneshare</p>
              <h2 className="mt-3 text-3xl font-bold tracking-tight text-gray-900 sm:text-4xl">
                传统网盘专为内部协作设计，而非对外安全分发
              </h2>
              <p className="mt-4 text-base leading-7 text-gray-600">
                网盘和内网加密工具适合管理内部文件，但发给外部客户与合作方时往往不好用：对方不便安装专用客户端，普通外链连同提取码转发后也无法追踪与收回。
              </p>

              {/* Founder's Note Card */}
              <div className="mt-6 rounded-xl border border-gray-200/90 bg-gray-50/70 p-5 text-sm text-gray-700 shadow-sm">
                <div className="flex items-center gap-2 font-semibold text-gray-900 mb-2">
                  <span className="text-base">💡</span>
                  <span>我们创立 Coneshare 的初衷</span>
                </div>
                <p className="italic text-gray-600 leading-relaxed text-[13.5px]">
                  &ldquo;像 DocSend 这样的工具，仅查看谁打开了文件，每人每月就要收取上百美元。我们打造 Coneshare，是希望团队既能保留自有存储，又能获得防泄密动态水印与秒级阅读洞察，而成本还不到前者的十分之一。&rdquo;
                </p>
                <div className="mt-3.5 flex flex-wrap items-center gap-3 pt-2.5 border-t border-gray-200/70 text-xs text-gray-500">
                  <Link href="/zh/about" className="font-medium text-gray-900 hover:underline">
                    了解我们的故事与技术原则 →
                  </Link>
                  <span>•</span>
                  <Link href="/alternatives/docsend" className="font-medium text-gray-900 hover:underline">
                    与 DocSend 详细对比 →
                  </Link>
                  <span>•</span>
                  <Link href="/zh/pricing" className="font-medium text-gray-900 hover:underline">
                    查看部署与托管方案 →
                  </Link>
                </div>
              </div>
            </div>

            <div className="space-y-6 text-base leading-7 text-gray-600 lg:col-span-7 lg:pl-6">
              <div className="rounded-lg border border-gray-100 bg-white p-5 shadow-sm">
                <h3 className="font-semibold text-gray-900 flex items-center gap-2">
                  <span className="flex h-6 w-6 items-center justify-center rounded-full bg-gray-100 text-xs font-bold text-gray-700">1</span>
                  自有服务器存储，按需导入常用云盘
                </h3>
                <p className="mt-2 text-sm text-gray-600">
                  文件默认保存在你自己的服务器本地磁盘，无需托管给第三方 SaaS。也支持按需从 Nextcloud、Google Drive 或 Dropbox 导入选定文件，源文件更新后一键刷新即可。
                </p>
              </div>

              <div className="rounded-lg border border-gray-100 bg-white p-5 shadow-sm">
                <h3 className="font-semibold text-gray-900 flex items-center gap-2">
                  <span className="flex h-6 w-6 items-center justify-center rounded-full bg-gray-100 text-xs font-bold text-gray-700">2</span>
                  发出后依然全程受控
                </h3>
                <p className="mt-2 text-sm text-gray-600">
                  随时撤回链接、修改密码或关闭下载；强制全屏动态水印与签署 NDA，彻底终结“外发即失控”。
                </p>
              </div>

              <div className="rounded-lg border border-gray-100 bg-white p-5 shadow-sm">
                <h3 className="font-semibold text-gray-900 flex items-center gap-2">
                  <span className="flex h-6 w-6 items-center justify-center rounded-full bg-gray-100 text-xs font-bold text-gray-700">3</span>
                  固定低成本，拒绝按人头高价订阅
                </h3>
                <p className="mt-2 text-sm text-gray-600">
                  打破传统 VDR 与海外 SaaS 每人每月数十美元的沉重负担，平价私有化部署，不限制团队成员规模。
                </p>
              </div>

              <div className="flex flex-wrap gap-4 pt-2">
                <Link href="/zh/demo" className="text-sm font-semibold leading-6 text-gray-900 hover:text-gray-700">
                  亲自体验在线演示环境 <span aria-hidden="true">→</span>
                </Link>
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* Honest Fit Section */}
      <div className="border-y border-gray-200/80 bg-gray-50/60 py-16 sm:py-20">
        <div className="mx-auto max-w-5xl px-6 lg:px-8">
          <div className="mx-auto max-w-2xl text-center">
            <h2 className="text-2xl font-bold tracking-tight text-gray-900 sm:text-3xl">
              Coneshare 是否适合您的团队？
            </h2>
          </div>
          <div className="mx-auto mt-10 grid max-w-4xl grid-cols-1 gap-8 md:grid-cols-2">
            <div className="rounded-xl border border-emerald-200/80 bg-white p-6 shadow-sm">
              <h3 className="flex items-center gap-2 text-base font-semibold text-emerald-900">
                <span className="text-emerald-600 font-bold">✓</span> 特别适合以下团队：
              </h3>
              <ul className="mt-4 space-y-2.5 text-sm text-gray-600">
                <li className="flex items-start gap-2">
                  <span className="text-emerald-500 font-bold">•</span>
                  <span>高频外发报价单、技术方案、研发图纸、合同底稿或并购尽调文件，需要防转发并掌握对方翻阅进度与停留时长。</span>
                </li>
                <li className="flex items-start gap-2">
                  <span className="text-emerald-500 font-bold">•</span>
                  <span>希望机密文件留在自有服务器本地磁盘，拒绝把敏感数据托管给第三方公有云 SaaS。</span>
                </li>
                <li className="flex items-start gap-2">
                  <span className="text-emerald-500 font-bold">•</span>
                  <span>需要网页与下载 PDF 均保留访客动态水印、邮箱白名单、保密协议（NDA）签署以及一键停用链接。</span>
                </li>
                <li className="flex items-start gap-2">
                  <span className="text-emerald-500 font-bold">•</span>
                  <span>严守企业数据合规红线，要求完全私有化部署或在纯内网离线运行。</span>
                </li>
              </ul>
            </div>
            <div className="rounded-xl border border-gray-200 bg-white p-6 shadow-sm">
              <h3 className="flex items-center gap-2 text-base font-semibold text-gray-900">
                <span className="text-gray-400 font-bold">✕</span> 并不适合以下情况：
              </h3>
              <ul className="mt-4 space-y-2.5 text-sm text-gray-600">
                <li className="flex items-start gap-2">
                  <span className="text-gray-400 font-bold">•</span>
                  <span>仅做日常文件简单传送，普通网盘共享链接已完全满足需求。</span>
                </li>
                <li className="flex items-start gap-2">
                  <span className="text-gray-400 font-bold">•</span>
                  <span>寻找全面替代主存储系统、做底层大容量归档的对象存储方案。</span>
                </li>
                <li className="flex items-start gap-2">
                  <span className="text-gray-400 font-bold">•</span>
                  <span>仅需要多人实时协同编辑文档，而无对外安全分发与行为追踪需求。</span>
                </li>
                <li className="flex items-start gap-2">
                  <span className="text-gray-400 font-bold">•</span>
                  <span>无需任何水印保护、权限控制或访客阅读追踪。</span>
                </li>
              </ul>
            </div>
          </div>
        </div>
      </div>

      {/* Features Section */}
      <div id="features" className="bg-white py-24 sm:py-32">
        <div className="mx-auto max-w-7xl px-6 lg:px-8">
          <div className="mx-auto max-w-3xl text-center">
            <p className="text-sm font-semibold uppercase tracking-wide text-gray-600">核心能力</p>
            <h2 className="mt-2 text-3xl font-bold tracking-tight text-gray-900 sm:text-4xl">
              外发即享企业级文档安全、权限管控与阅读追踪
            </h2>
            <p className="mt-4 text-lg leading-8 text-gray-600">
              虚拟数据室、动态水印、免安装在线预览与页面级分析，一站式交付。
            </p>
          </div>

          {/* Two Hero Feature Showcase Cards */}
          <div className="mt-14 grid grid-cols-1 gap-8 lg:grid-cols-2">
            
            {/* Killer Card 1: Virtual Data Rooms */}
            <div className="flex flex-col justify-between rounded-2xl border border-gray-200 bg-gray-50/40 p-6 sm:p-8 shadow-sm hover:border-gray-300 transition">
              <div>
                <h3 className="text-2xl font-bold tracking-tight text-gray-900">
                  虚拟数据室 (Virtual Data Rooms)
                </h3>
                <p className="mt-2 text-sm leading-6 text-gray-600">
                  专为尽调、审计、商务提案与敏感文件内部分享打造的结构化数据室。支持一室多链与分组权限隔离，按外部合作方或内部团队独立控制可访问目录与下载权限。
                </p>
              </div>

              {/* Monochrome Permission Matrix Mockup */}
              <div className="mt-6 overflow-hidden rounded-xl border border-gray-200 bg-white shadow-sm">
                <div className="flex items-center justify-between border-b border-gray-100 bg-gray-50/70 px-4 py-2.5 text-xs">
                  <span className="font-semibold text-gray-900">企业核心项目数据室</span>
                  <span className="rounded-md border border-gray-200 bg-white px-2 py-0.5 text-[11px] font-medium text-gray-600">
                    外部合作方链接
                  </span>
                </div>

                <div className="grid grid-cols-12 items-center border-b border-gray-100 px-4 py-2 text-[11px] font-medium text-gray-400">
                  <span className="col-span-6">目录</span>
                  <span className="col-span-2 text-center">可见</span>
                  <span className="col-span-2 text-center">下载</span>
                  <span className="col-span-2 text-center">水印</span>
                </div>

                <div className="divide-y divide-gray-100 text-xs">
                  <div className="grid grid-cols-12 items-center px-4 py-2.5">
                    <div className="col-span-6 flex items-center gap-2 truncate text-gray-900">
                      <span className="font-mono text-[10px] text-gray-400">01</span>
                      <span className="truncate font-medium">项目概述与合作方案</span>
                    </div>
                    <div className="col-span-2 flex justify-center">
                      <span className="flex h-4 w-4 items-center justify-center rounded bg-gray-900 text-white" aria-label="已开启">
                        <svg className="h-2.5 w-2.5" viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M2.5 6.5L5 9l4.5-6" /></svg>
                      </span>
                    </div>
                    <div className="col-span-2 flex justify-center">
                      <span className="flex h-4 w-4 items-center justify-center rounded bg-gray-900 text-white" aria-label="已开启">
                        <svg className="h-2.5 w-2.5" viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M2.5 6.5L5 9l4.5-6" /></svg>
                      </span>
                    </div>
                    <div className="col-span-2 flex justify-center">
                      <span className="flex h-4 w-4 items-center justify-center rounded bg-gray-900 text-white" aria-label="已开启">
                        <svg className="h-2.5 w-2.5" viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M2.5 6.5L5 9l4.5-6" /></svg>
                      </span>
                    </div>
                  </div>

                  <div className="grid grid-cols-12 items-center bg-gray-50/40 px-4 py-2.5">
                    <div className="col-span-6 flex items-center gap-2 truncate text-gray-900">
                      <span className="font-mono text-[10px] text-gray-400">02</span>
                      <span className="truncate font-medium">财务数据与报价明细</span>
                    </div>
                    <div className="col-span-2 flex justify-center">
                      <span className="flex h-4 w-4 items-center justify-center rounded bg-gray-900 text-white" aria-label="已开启">
                        <svg className="h-2.5 w-2.5" viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M2.5 6.5L5 9l4.5-6" /></svg>
                      </span>
                    </div>
                    <div className="col-span-2 flex justify-center">
                      <span className="h-4 w-4 rounded border border-gray-300 bg-white" aria-label="未开启" />
                    </div>
                    <div className="col-span-2 flex justify-center">
                      <span className="flex h-4 w-4 items-center justify-center rounded bg-gray-900 text-white" aria-label="已开启">
                        <svg className="h-2.5 w-2.5" viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M2.5 6.5L5 9l4.5-6" /></svg>
                      </span>
                    </div>
                  </div>

                  <div className="grid grid-cols-12 items-center px-4 py-2.5 text-gray-400">
                    <div className="col-span-6 flex items-center gap-2 truncate">
                      <span className="font-mono text-[10px] text-gray-300">03</span>
                      <span className="truncate">内部合同与机密归档</span>
                    </div>
                    <div className="col-span-2 flex justify-center">
                      <span className="h-4 w-4 rounded border border-gray-300 bg-white" aria-label="未开启" />
                    </div>
                    <div className="col-span-2 flex justify-center">
                      <span className="h-4 w-4 rounded border border-gray-300 bg-white" aria-label="未开启" />
                    </div>
                    <div className="col-span-2 flex justify-center">
                      <span className="flex h-4 w-4 items-center justify-center rounded bg-gray-900 text-white" aria-label="已开启">
                        <svg className="h-2.5 w-2.5" viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M2.5 6.5L5 9l4.5-6" /></svg>
                      </span>
                    </div>
                  </div>
                </div>
              </div>

              <div className="mt-6 pt-2">
                <Link
                  href="/zh/virtual-dataroom"
                  className="inline-flex items-center text-sm font-semibold text-gray-900 hover:text-gray-600 transition"
                >
                  探索虚拟数据室功能 <span className="ml-1" aria-hidden="true">→</span>
                </Link>
              </div>
            </div>

            {/* Killer Card 2: Dynamic Watermarking */}
            <div className="flex flex-col justify-between rounded-2xl border border-gray-200 bg-gray-50/40 p-6 sm:p-8 shadow-sm hover:border-gray-300 transition">
              <div>
                <h3 className="text-2xl font-bold tracking-tight text-gray-900">
                  动态防泄密水印
                </h3>
                <p className="mt-2 text-sm leading-6 text-gray-600">
                  后台直接把访客邮箱、IP 与访问时间合成进页面图片，允许下载 PDF 时同样直接写入文件内部，有效威慑截屏翻拍并支持泄密溯源。
                </p>
              </div>

              {/* Monochrome Document Viewer with Subtle Diagonal Watermark */}
              <div className="mt-6 overflow-hidden rounded-xl border border-gray-200 bg-white shadow-sm">
                <div className="flex items-center justify-between border-b border-gray-100 bg-gray-50/70 px-4 py-2.5 text-xs">
                  <span className="truncate font-semibold text-gray-900">Q4-财务报价方案.pdf</span>
                  <div className="flex items-center gap-2 shrink-0">
                    <span className="rounded-md border border-gray-200 bg-white px-2 py-0.5 text-[11px] font-medium text-gray-600">
                      仅在线预览
                    </span>
                    <span className="font-mono text-[11px] text-gray-400">2 / 14</span>
                  </div>
                </div>

                <div className="relative overflow-hidden bg-white px-5 py-4">
                  {/* Subtle Tiled Neutral Watermark Overlay */}
                  <div
                    className="pointer-events-none absolute inset-0 z-10 flex flex-col justify-between py-2 -rotate-12 select-none"
                    aria-hidden="true"
                  >
                    <span className="whitespace-nowrap font-mono text-[10px] font-medium tracking-wide text-gray-900/[0.11]">
                      alex@acmecorp.com · 203.0.113.42 · 2026-12-09 &nbsp;&nbsp; alex@acmecorp.com · 203.0.113.42
                    </span>
                    <span className="whitespace-nowrap pl-6 font-mono text-[10px] font-medium tracking-wide text-gray-900/[0.11]">
                      203.0.113.42 · 2026-12-09 · alex@acmecorp.com &nbsp;&nbsp; 203.0.113.42 · 2026-12-09
                    </span>
                    <span className="whitespace-nowrap font-mono text-[10px] font-medium tracking-wide text-gray-900/[0.11]">
                      alex@acmecorp.com · 203.0.113.42 · 2026-12-09 &nbsp;&nbsp; alex@acmecorp.com · 203.0.113.42
                    </span>
                  </div>

                  {/* Miniature Document Page */}
                  <div className="relative z-0 space-y-2.5 text-xs">
                    <div className="flex items-center justify-between border-b border-gray-100 pb-2">
                      <span className="font-semibold text-gray-800">2026 年度商业报价摘要</span>
                      <span className="font-mono text-[10px] text-gray-400">机密文件</span>
                    </div>
                    <div className="space-y-1.5 text-[11px]">
                      <div className="flex items-center justify-between text-gray-600">
                        <span>企业私有化授权</span>
                        <span className="font-mono text-gray-900">¥320,000</span>
                      </div>
                      <div className="flex items-center justify-between text-gray-600">
                        <span>实施部署与 SLA 支持</span>
                        <span className="font-mono text-gray-900">¥60,000</span>
                      </div>
                      <div className="flex items-center justify-between border-t border-gray-100 pt-1.5 font-semibold text-gray-900">
                        <span>年度合计</span>
                        <span className="font-mono">¥380,000</span>
                      </div>
                    </div>
                    <div className="space-y-1.5 pt-1">
                      <div className="h-1.5 w-11/12 rounded bg-gray-100" />
                      <div className="h-1.5 w-3/4 rounded bg-gray-100" />
                    </div>
                  </div>
                </div>

                <div className="border-t border-gray-100 bg-gray-50/50 px-4 py-2 text-[11px] text-gray-500">
                  动态平铺访客邮箱、IP 与时间戳
                </div>
              </div>

              <div className="mt-6 pt-2">
                <Link
                  href="/zh/features/dynamic-watermarking"
                  className="inline-flex items-center text-sm font-semibold text-gray-900 hover:text-gray-600 transition"
                >
                  探索动态水印特性 <span className="ml-1" aria-hidden="true">→</span>
                </Link>
              </div>
            </div>

            {/* Killer Card 3: Multi-Format Online Preview */}
            <div className="flex flex-col justify-between rounded-2xl border border-gray-200 bg-gray-50/40 p-6 sm:p-8 shadow-sm hover:border-gray-300 transition">
              <div>
                <h3 className="text-2xl font-bold tracking-tight text-gray-900">
                  多格式免安装在线预览
                </h3>
                <p className="mt-2 text-sm leading-6 text-gray-600">
                  直接在现代浏览器中清晰预览 PDF、Office 文档、Excel 表格、高清图片以及视频，对方无需安装任何客户端或插件。
                </p>
              </div>

              <MultiFormatPreviewMockup locale="zh" />

              <div className="mt-6 pt-2">
                <Link
                  href="/zh/features/online-document-preview"
                  className="inline-flex items-center text-sm font-semibold text-gray-900 hover:text-gray-600 transition"
                >
                  了解多格式在线预览 <span className="ml-1" aria-hidden="true">→</span>
                </Link>
              </div>
            </div>

            {/* Killer Card 4: Page-by-Page Analytics */}
            <div className="flex flex-col justify-between rounded-2xl border border-gray-200 bg-gray-50/40 p-6 sm:p-8 shadow-sm hover:border-gray-300 transition">
              <div>
                <h3 className="text-2xl font-bold tracking-tight text-gray-900">
                  页面级深度阅读分析
                </h3>
                <p className="mt-2 text-sm leading-6 text-gray-600">
                  精确记录每页停留秒数、完成率与音视频观看进度。自动识别内部转发轨迹，精准锁定高意向买家与兴趣焦点。
                </p>
              </div>

              {/* Monochrome Page-by-Page Reading Analytics Mockup */}
              <div className="mt-6 overflow-hidden rounded-xl border border-gray-200 bg-white shadow-sm">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-gray-100 bg-gray-50/70 px-4 py-2.5 text-xs">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold text-gray-900">alex@acmecorp.com</span>
                    <span className="rounded-md border border-gray-200 bg-white px-2 py-0.5 text-[11px] font-medium text-gray-600">
                      转发自 sarah@acmecorp.com
                    </span>
                  </div>
                  <span className="font-mono text-[11px] text-gray-500">总停留 4分32秒</span>
                </div>

                <div className="space-y-3 p-4">
                  <div>
                    <div className="flex justify-between text-xs text-gray-500">
                      <span>第 1 页 · 方案概览</span>
                      <span className="font-mono">12秒</span>
                    </div>
                    <div className="mt-1.5 h-1.5 w-full rounded-full bg-gray-100">
                      <div className="h-full rounded-full bg-gray-300" style={{ width: '12%' }} />
                    </div>
                  </div>

                  <div className="rounded-lg border border-gray-200 bg-gray-50/80 p-2.5">
                    <div className="flex justify-between text-xs font-semibold text-gray-900">
                      <span>第 2 页 · 实施周期与定制报价</span>
                      <span className="font-mono">2分14秒</span>
                    </div>
                    <div className="mt-1.5 h-1.5 w-full rounded-full bg-gray-200">
                      <div className="h-full rounded-full bg-gray-900" style={{ width: '85%' }} />
                    </div>
                    <div className="mt-1.5 text-[11px] text-gray-500">
                      占会话总时长 51% · 重点关注页
                    </div>
                  </div>

                  <div>
                    <div className="flex justify-between text-xs text-gray-500">
                      <span>第 3 页 · 落地部署与团队支持</span>
                      <span className="font-mono">18秒</span>
                    </div>
                    <div className="mt-1.5 h-1.5 w-full rounded-full bg-gray-100">
                      <div className="h-full rounded-full bg-gray-300" style={{ width: '18%' }} />
                    </div>
                  </div>
                </div>
              </div>

              <div className="mt-6 pt-2">
                <Link
                  href="/zh/features/advanced-analytics"
                  className="inline-flex items-center text-sm font-semibold text-gray-900 hover:text-gray-600 transition"
                >
                  探索阅读分析特性 <span className="ml-1" aria-hidden="true">→</span>
                </Link>
              </div>
            </div>

          </div>

          {/* Minimalist Centered Feature Matrix Link */}
          <div className="mt-14 text-center">
            <Link
              href="/zh/features"
              className="inline-flex items-center text-sm font-semibold text-gray-900 hover:text-emerald-600 transition"
            >
              查看完整功能列表 <span className="ml-1" aria-hidden="true">→</span>
            </Link>
          </div>

        </div>
      </div>

      {/* Solutions Section */}
      <div id="solutions" className="bg-gray-50 py-24 sm:py-32">
        <div className="mx-auto max-w-7xl px-6 lg:px-8">
          <div className="mx-auto max-w-2xl lg:text-center">
            <p className="text-sm font-semibold uppercase tracking-wide text-gray-600">应用场景</p>
            <h2 className="mt-2 text-3xl font-bold tracking-tight text-gray-900 sm:text-4xl">
              为高价值机密外发场景，量身打造合规安全屏障
            </h2>
          </div>
          <div className="mx-auto mt-16 max-w-2xl sm:mt-20 lg:mt-24 lg:max-w-5xl">
            <dl className="grid max-w-xl grid-cols-1 gap-x-8 gap-y-16 lg:max-w-none lg:grid-cols-3">
              {zhUseCases.map((solution) => (
                <div key={solution.slug} className="flex flex-col">
                  <dt className="flex items-center gap-x-3 text-base font-semibold leading-7 text-gray-900">
                    {solution.icon && <solution.icon className="h-5 w-5 flex-none text-gray-900" aria-hidden="true" />}
                    {solution.name}
                  </dt>
                  <dd className="mt-4 flex flex-auto flex-col text-base leading-7 text-gray-600">
                    <p className="flex-auto">{solution.description}</p>
                    <p className="mt-6">
                      <Link href={`/zh/solutions/${solution.slug}`} className="text-sm font-semibold leading-6 text-gray-900 hover:text-gray-700">
                        了解详情 <span aria-hidden="true">→</span>
                      </Link>
                    </p>
                  </dd>
                </div>
              ))}
            </dl>
            <div className="mt-10 text-center">
              <Link href="/zh/solutions" className="text-sm font-semibold leading-6 text-gray-900 hover:text-gray-700">
                查看全部应用场景 <span aria-hidden="true">→</span>
              </Link>
            </div>
          </div>
        </div>
      </div>
    </>
  );
}
