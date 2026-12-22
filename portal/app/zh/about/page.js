import Link from 'next/link';

export const metadata = {
  title: '关于 Coneshare | 守住外发文档机密，掌握完整数据自主权',
  description:
    '深入了解我们创立 ConeShare 的初衷，以及它如何在您现有存储之上提供虚拟数据室与深度阅读追踪。',
  alternates: {
    canonical: '/zh/about',
  },
};

const principles = [
  {
    title: '自有服务器存储与网盘导入同步',
    body:
      '核心文件与预览缓存全部保存在企业自有服务器本地磁盘中，同时支持从现有的 Nextcloud、Google Drive、Dropbox 按需导入并刷新外发文档，无需将机密材料交给第三方 SaaS 平台。',
  },
  {
    title: '核心代码完全开源透明',
    body:
      '安全产品不能靠“口头承诺”建立信任。Coneshare 采用 MIT 协议完全开源，您的安全团队可以随时审查每一行代码逻辑，验证数据流向，并放心地部署在企业内网机房。',
  },
  {
    title: 'API 优先与自动化集成',
    body:
      '从生成受控链接、拉取阅读审计日志到配置 Webhook 通知，核心能力均提供标准 API。您可以按需通过 Webhook 对接企业微信、飞书、钉钉群机器人、内部 CRM 或自动化流程。',
  },
];

const trustCommitments = [
  {
    title: '代码开源可审计',
    body: '前后端核心源码完全公开，没有隐藏后门或黑盒逻辑，方便企业安全团队与开源社区随时审阅。',
  },
  {
    title: '支持纯内网离线运行',
    body: '支持部署在企业纯内网或隔离网络环境中，不向任何外部公网服务器回传文档内容或分析数据。',
  },
  {
    title: '核心数据全部留在自有服务器',
    body: '源文件、预览图片与带水印的 PDF 均在企业自有服务器内生成和保存，不经过第三方公有云中转。',
  },
  {
    title: '官方部署与托管支持',
    body: '为有快速上线需求的企业提供官方一次性私有化部署、专属私有云托管及技术支持服务。',
  },
];

const signupUrl = 'https://app.coneshare.com/signup';

export default function ZhAboutPage() {
  return (
    <div className="bg-white py-20 sm:py-28">
      <div className="mx-auto max-w-5xl px-6 lg:px-8">
        <div className="mx-auto max-w-3xl text-center">
          <p className="text-sm font-semibold uppercase tracking-wide text-gray-600">关于 ConeShare</p>
          <h1 className="mt-3 text-4xl font-bold tracking-tight text-gray-900 sm:text-5xl">
            把文件留在自己的服务器上，把安全与洞察握在自己手里
          </h1>
        </div>

        <section className="mx-auto mt-16 max-w-4xl sm:mt-20">
          <div className="prose prose-lg max-w-none text-gray-700">
            <h2 className="text-gray-900">我们解决的核心痛点</h2>
            <p>
              B2B 售前报价、技术方案交付、并购尽调与法务审阅，每天都有大量机密文件需要发给外部合作方。文件一旦发出，您最关心的是：对方到底看没看？在报价或核心条款页停了多久？有没有被私自下载或转发给竞争对手？
            </p>
            <p>
              传统企业网盘专为内部协作设计，外发链接一旦发出便失去控制。<strong>Coneshare 正是为了解决这一痛点而生</strong>：无需搬迁现有网盘，直接在您的自有存储之上加上邮箱白名单、保密协议（NDA）签署、防拍照动态水印与逐页阅读追踪。
            </p>
          </div>
        </section>

        <section className="mx-auto mt-16 max-w-4xl border-t border-gray-200 pt-12">
          <div className="grid gap-8 lg:grid-cols-12">
            <div className="lg:col-span-4">
              <p className="text-sm font-semibold uppercase tracking-wide text-gray-600">技术理念</p>
              <h2 className="mt-3 text-2xl font-bold tracking-tight text-gray-900">我们的产品原则</h2>
            </div>
            <div className="space-y-8 lg:col-span-8">
              {principles.map((principle, index) => (
                <div key={principle.title} className="grid gap-4 sm:grid-cols-12">
                  <p className="text-sm font-semibold text-gray-400 sm:col-span-2">
                    {String(index + 1).padStart(2, '0')}
                  </p>
                  <div className="sm:col-span-10">
                    <h3 className="text-base font-semibold text-gray-900">{principle.title}</h3>
                    <p className="mt-2 text-sm leading-6 text-gray-600">{principle.body}</p>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </section>

        {/* 为什么企业放心将核心机密交给 ConeShare：开源合规与安全承诺 */}
        <section className="mx-auto mt-16 max-w-4xl border-t border-gray-200 pt-12">
          <div className="grid gap-8 lg:grid-cols-12">
            <div className="lg:col-span-4">
              <p className="text-sm font-semibold uppercase tracking-wide text-gray-600">安全与信任</p>
              <h2 className="mt-3 text-2xl font-bold tracking-tight text-gray-900">为什么放心将核心机密交给 ConeShare</h2>
            </div>
            <div className="grid gap-6 sm:grid-cols-2 lg:col-span-8">
              {trustCommitments.map((item) => (
                <div key={item.title} className="rounded-xl border border-gray-200 p-6 shadow-sm">
                  <h3 className="text-base font-semibold text-gray-900">{item.title}</h3>
                  <p className="mt-2 text-sm leading-6 text-gray-600">{item.body}</p>
                </div>
              ))}
            </div>
          </div>
        </section>

        <section className="mx-auto mt-16 max-w-4xl border-t border-gray-200 pt-12">
          <div className="grid gap-8 lg:grid-cols-12">
            <div className="lg:col-span-4">
              <p className="text-sm font-semibold uppercase tracking-wide text-gray-600">面向未来</p>
              <h2 className="mt-3 text-2xl font-bold tracking-tight text-gray-900">AI 时代的研发与产品理念</h2>
            </div>
            <div className="space-y-6 lg:col-span-8">
              <div className="rounded-xl border border-gray-200 bg-gray-50/50 p-6 shadow-sm">
                <div className="flex items-center gap-3">
                  <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-gray-900 text-white text-sm font-bold">1</span>
                  <h3 className="text-base font-semibold text-gray-900">借助 AI 提升研发效率，把节省的成本返还给用户</h3>
                </div>
                <p className="mt-3 text-sm leading-6 text-gray-600">
                  我们在日常研发与测试中深度使用 AI 编程工具，让精干的工程团队也能以高效率持续交付稳定、可靠的企业级功能。大幅降低的研发与维护成本，直接转化为更厚道的定价：MIT 开源版永久免费自建，官方私有化部署与托管服务的费用也远低于传统商业 SaaS。
                </p>
              </div>

              <div className="rounded-xl border border-gray-200 bg-gray-50/50 p-6 shadow-sm">
                <div className="flex items-center gap-3">
                  <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-gray-900 text-white text-sm font-bold">2</span>
                  <h3 className="text-base font-semibold text-gray-900">将 AI Agent 融入产品，打造更实用的智能文档空间</h3>
                </div>
                <p className="mt-3 text-sm leading-6 text-gray-600">
                  虚拟数据室不应该只是静态存放文件的地方。Coneshare 原生提供标准 MCP Server，方便企业团队将文档与数据室安全接入常用的 AI 智能体或内部自动化流程；是否启用以及对接哪套模型完全由团队自行决定，在守住数据安全的前提下提升文档整理与检索效率。
                </p>
              </div>
            </div>
          </div>
        </section>

        <section className="mx-auto mt-14 max-w-4xl rounded-lg bg-gray-900 px-6 py-8 text-white sm:px-8">
          <div className="grid gap-6 lg:grid-cols-12 lg:items-center">
            <div className="lg:col-span-8">
              <h2 className="text-2xl font-bold tracking-tight">体验在线演示环境</h2>
              <p className="mt-3 text-sm leading-6 text-gray-300">
                在将 ConeShare 部署到企业专属服务器之前，您可以在我们的公共演示环境中完整测试文档阅读器、权限管控及分析看板。
              </p>
            </div>
            <div className="flex flex-wrap gap-3 lg:col-span-4 lg:justify-end">
              <Link href="/zh/demo" className="rounded-md bg-white px-4 py-2.5 text-sm font-semibold text-gray-900 hover:bg-gray-100">
                在线演示
              </Link>
              <Link href={signupUrl} target="_blank" rel="noopener noreferrer" className="rounded-md bg-white px-4 py-2.5 text-sm font-semibold text-gray-900 hover:bg-gray-100">
                立即开始
              </Link>
              <Link href="https://github.com/coneshare/coneshare" target="_blank" rel="noopener noreferrer" className="rounded-md border border-white/30 px-4 py-2.5 text-sm font-semibold text-white hover:bg-white/10">
                GitHub 源码
              </Link>
            </div>
          </div>
        </section>

        <section className="mx-auto mt-12 max-w-4xl text-sm leading-6 text-gray-600">
          <p>
            商务采购咨询或安全合规评估，欢迎联系{' '}
            <a href="mailto:sales@coneshare.com" className="font-semibold text-gray-900 hover:text-gray-700">
              sales@coneshare.com
            </a>
            。技术支持或漏洞提报，请发送至{' '}
            <a href="mailto:dev@coneshare.com" className="font-semibold text-gray-900 hover:text-gray-700">
              dev@coneshare.com
            </a>
            。
          </p>
        </section>
      </div>
    </div>
  );
}
