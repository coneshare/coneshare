import Link from 'next/link';

export const metadata = {
  title: 'Papermark 开源替代方案：自建虚拟资料室 | Coneshare',
  description:
    'Papermark 开源自托管替代方案：Coneshare 在免费开源版中提供完整虚拟资料室、访客问答、网盘导入和 Docker 一键部署，也支持付费代部署。',
  keywords: [
    'Papermark 替代方案',
    'Papermark 开源替代',
    '开源虚拟资料室',
    '自托管 VDR',
    '自托管数据室',
    'DocSend 开源替代',
  ],
  alternates: {
    canonical: '/zh/alternatives/papermark',
  },
};

export default function ZhPapermarkAlternativePage() {
  const faqItems = [
    {
      question: 'Coneshare 自托管开源版真的免费包含完整虚拟资料室吗？',
      answer:
        '是的。虚拟资料室、动态水印、签署 NDA 门禁以及各链接独立的访客问答都包含在免费开源版里，不按团队成员和外部访客人数收费。',
    },
    {
      question: 'Coneshare 的开源协议和 Papermark 的协议与付费授权有什么区别？',
      answer:
        'Papermark 核心使用 AGPLv3 协议，虚拟资料室等高级模块在付费商业版里，商用自建或二次开发需要遵守开源义务或购买商业授权。Coneshare 使用 MIT 协议，可以自由商用和修改。',
    },
    {
      question: '团队没有专职运维，也能用上 Coneshare 私有部署版吗？',
      answer:
        '可以。有技术人员的话，用官方 Docker 配置几分钟就能自己跑起来。如果不想折腾服务器搭建、域名证书、邮件发送和媒体处理，可以选 $299 一次性 Done-For-You Setup：就算手头还没有服务器，我们会先花约 10 分钟帮你自己在云厂商名下开一台独立云主机（约 $20/月，直接付给云厂商），再由工程师在 1 到 2 个工作日内完成整套部署、管理员培训和 14 天排障保障。需要长期省心维护，也可以选 $199/月（3 个月起 $597）或 $1,999/年 的 Managed BYOC。',
    },
    {
      question: 'Coneshare 支持 Nextcloud、Google Drive 和多工作表 Excel 吗？',
      answer:
        '支持。文件存在你自己的服务器或兼容云存储里，也可以从 Nextcloud、Google Drive、Dropbox 导入。原文件改完后，点一下就能刷新成新版本，原来发出去的分享链接不用换。在线预览支持多工作表（Sheet）Excel、PDF、Office 文档和 Markdown，视频也能统计访客观看了哪些片段。',
    },
  ];

  const faqJsonLd = {
    '@context': 'https://schema.org',
    '@type': 'FAQPage',
    mainEntity: faqItems.map((item) => ({
      '@type': 'Question',
      name: item.question,
      acceptedAnswer: {
        '@type': 'Answer',
        text: item.answer,
      },
    })),
  };

  return (
    <div className="bg-white py-24 sm:py-32">
      <div className="mx-auto max-w-6xl px-6 lg:px-8">
        <div className="mx-auto max-w-3xl text-center">
          <h1 className="text-4xl font-bold tracking-tight text-gray-900 sm:text-5xl">
            完全自托管的 Papermark 替代方案：开源即含完整虚拟资料室
          </h1>
          <p className="mt-6 text-lg leading-8 text-gray-600">
            用 Docker 就能把虚拟资料室、权限控制、文件存储和远程 AI 接入部署到你自己的服务器上。开源版免费自建，也提供付费代部署和托管运维，不用按人头付 SaaS 月租。
          </p>
          <div className="mt-10 flex flex-wrap items-center justify-center gap-5">
            <Link
              href="/zh/demo"
              className="rounded-md bg-gray-900 px-4 py-2.5 text-sm font-semibold text-white hover:bg-gray-800"
            >
              体验在线演示
            </Link>
            <Link
              href="/zh/pricing"
              className="rounded-md border border-gray-300 bg-white px-4 py-2.5 text-sm font-semibold text-gray-900 hover:bg-gray-50"
            >
              查看定价
            </Link>
          </div>
        </div>

        <section className="mx-auto mt-16 max-w-4xl border-t border-gray-200 pt-12">
          <div className="prose prose-lg max-w-none text-gray-700">
            <h2 className="text-gray-900">为什么团队在评估 Papermark 后转向 Coneshare？</h2>
            <p>
              Papermark 做云端文档分享和阅读追踪已经很成熟，如果只需要单链接分享，直接用它的托管版很省事。但想把完整的虚拟资料室装到自己服务器上时，很多人会卡在下面几个地方：
            </p>
            <ul>
              <li>
                Papermark 开源社区里一直有不少关于自托管配置和外部云依赖的讨论，自己搭起来费劲。Coneshare 直接提供官方 Docker 配置，拉下来就能跑。
              </li>
              <li>
                Papermark 的虚拟资料室只在付费商业版里提供，开源版没有。Coneshare 免费开源版直接包含完整的虚拟资料室和权限控制。
              </li>
              <li>
                Coneshare 的开源协议更宽松，没有传染性开源要求，适合做企业内部集成和二次开发。
              </li>
              <li>
                支持直接对接 Nextcloud、Google Drive 和 Dropbox 导入文件，不用把现有文档搬去新平台。
              </li>
            </ul>
          </div>
        </section>

        <section className="mx-auto mt-12 max-w-4xl">
          <h2 className="text-2xl font-bold tracking-tight text-gray-900">
            Coneshare vs Papermark 对比
          </h2>
          <div className="mt-6 overflow-x-auto rounded-xl border border-gray-200">
            <table className="min-w-full divide-y divide-gray-200 text-left text-sm">
              <thead className="bg-gray-50">
                <tr>
                  <th className="px-4 py-3 font-semibold text-gray-900">对比维度</th>
                  <th className="px-4 py-3 font-semibold text-gray-900">Coneshare（开源自建）</th>
                  <th className="px-4 py-3 font-semibold text-gray-900">
                    Papermark（云版 / 免费自托管版）
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-200 bg-white">
                <tr>
                  <td className="px-4 py-3 font-medium text-gray-900">自托管部署</td>
                  <td className="px-4 py-3 font-medium text-gray-900">
                    Docker 一键部署，不依赖第三方云
                  </td>
                  <td className="px-4 py-3 text-gray-700">
                    偏云托管架构，自建门槛较高
                  </td>
                </tr>
                <tr>
                  <td className="px-4 py-3 font-medium text-gray-900">自建完整虚拟资料室</td>
                  <td className="px-4 py-3 text-gray-700">
                    开源版免费包含（含问答、水印）
                  </td>
                  <td className="px-4 py-3 text-gray-700">
                    开源版不含，仅付费商业版提供
                  </td>
                </tr>
                <tr>
                  <td className="px-4 py-3 font-medium text-gray-900">开源协议</td>
                  <td className="px-4 py-3 text-gray-700">
                    MIT 协议（可自由商用和修改）
                  </td>
                  <td className="px-4 py-3 text-gray-700">
                    AGPLv3 核心 + 付费商业模块
                  </td>
                </tr>
                <tr>
                  <td className="px-4 py-3 font-medium text-gray-900">成本与席位</td>
                  <td className="px-4 py-3 text-gray-700">
                    自建 $0（不限人数），可选 $299 代部署
                  </td>
                  <td className="px-4 py-3 text-gray-700">
                    云版约 €99/月起（3 席位）
                  </td>
                </tr>
                <tr>
                  <td className="px-4 py-3 font-medium text-gray-900">文件与视频</td>
                  <td className="px-4 py-3 text-gray-700">
                    多工作表 Excel + 视频片段统计
                  </td>
                  <td className="px-4 py-3 text-gray-700">
                    支持 Excel，云版 Pro 起含视频
                  </td>
                </tr>
                <tr>
                  <td className="px-4 py-3 font-medium text-gray-900">存储与网盘</td>
                  <td className="px-4 py-3 text-gray-700">
                    自有存储 + 三大网盘导入刷新
                  </td>
                  <td className="px-4 py-3 text-gray-700">
                    第三方云或 S3，无 Nextcloud 导入
                  </td>
                </tr>
                <tr>
                  <td className="px-4 py-3 font-medium text-gray-900">AI 助手接入</td>
                  <td className="px-4 py-3 text-gray-700">
                    开源内置私有接入，默认拦截隐私
                  </td>
                  <td className="px-4 py-3 text-gray-700">
                    云端官方接入，私有资料室需授权
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <p className="mt-3 text-xs leading-5 text-gray-500">
            注：Papermark 公开价格与套餐信息截至 2026 年 11 月，最新以 Papermark 官网为准。想看社区自托管讨论记录和技术架构分析，可以阅读{' '}
            <Link
              href="/blog/coneshare-vs-papermark-open-source-self-hosted-vdr"
              className="underline hover:text-gray-700"
            >
              Coneshare vs Papermark 深度技术评测（英文）
            </Link>
            ，或直接看{' '}
            <a
              href="https://github.com/coneshare/coneshare-compose"
              target="_blank"
              rel="noreferrer"
              className="underline hover:text-gray-700"
            >
              coneshare-compose 一键部署仓库
            </a>
            。
          </p>
        </section>

        <section className="mx-auto mt-12 max-w-4xl">
          <h2 className="text-2xl font-bold tracking-tight text-gray-900">
            常见的三个使用场景
          </h2>
          <div className="mt-6 grid grid-cols-1 gap-8 md:grid-cols-3">
            <div className="rounded-xl border border-gray-200 p-6">
              <h3 className="text-lg font-semibold text-gray-900">同一资料室发不同权限链接</h3>
              <p className="mt-3 text-sm leading-6 text-gray-700">
                同一个虚拟资料室可以发给不同对象：路演链接只开放概览目录，加动态水印、禁止下载；尽调链接要求先签 NDA，再开放财务明细目录和独立的访客问答。
              </p>
            </div>
            <div className="rounded-xl border border-gray-200 p-6">
              <h3 className="text-lg font-semibold text-gray-900">改稿不换链，一键刷新版本</h3>
              <p className="mt-3 text-sm leading-6 text-gray-700">
                文档在{' '}
                <Link href="/integrations/nextcloud" className="font-medium text-gray-900 underline">
                  Nextcloud（英文介绍）
                </Link>
                、Google Drive 或 Dropbox 改完稿后，在原文档点一下就能拉取新版本，发给投资人或客户的链接不用重发。
              </p>
            </div>
            <div className="rounded-xl border border-gray-200 p-6">
              <h3 className="text-lg font-semibold text-gray-900">团队二次开发案例</h3>
              <p className="mt-3 text-sm leading-6 text-gray-700">
                已有开发团队和系统集成商基于 Coneshare 开源代码，搭出医疗合规文档门户、碳信用尽调空间和投融资虚拟资料室，按各自业务和合规要求自由改造。
              </p>
            </div>
          </div>
        </section>

        <section className="mx-auto mt-12 max-w-4xl rounded-2xl border border-gray-200 bg-gray-50 p-8">
          <h2 className="text-2xl font-bold tracking-tight text-gray-900">
            想自己掌控数据，但不想维护服务器？
          </h2>
          <p className="mt-4 text-base leading-7 text-gray-700">
            没有专职运维也没关系。我们提供 $299 一次性代部署（先协助开好约 $20/月 独立云主机，1 到 2 个工作日内交付整套环境），也提供 $199/月 Managed BYOC 长期代运维。
          </p>
          <div className="mt-6">
            <Link
              href="/zh/pricing"
              className="inline-block rounded-md bg-gray-900 px-4 py-2.5 text-sm font-semibold text-white hover:bg-gray-800"
            >
              查看代部署与托管方案
            </Link>
          </div>
        </section>

        <section className="mx-auto mt-12 max-w-4xl">
          <div className="prose prose-lg max-w-none text-gray-700">
            <h2 className="text-gray-900">常见问题（FAQ）</h2>
            {faqItems.map((item) => (
              <div key={item.question}>
                <h3>{item.question}</h3>
                <p>{item.answer}</p>
              </div>
            ))}
          </div>
        </section>

        <section className="mx-auto mt-12 max-w-4xl rounded-2xl bg-gray-900 px-8 py-10 text-center text-white">
          <h2 className="text-2xl font-bold tracking-tight sm:text-3xl">
            把虚拟资料室放回你自己的服务器
          </h2>
          <p className="mt-4 text-base text-gray-200">
            开源免费自建，不限人数和资料室数量；也可以让工程师直接帮你部署到自有云上。
          </p>
          <div className="mt-8 flex flex-wrap items-center justify-center gap-6">
            <Link
              href="/zh/demo"
              className="rounded-md bg-white px-4 py-2.5 text-sm font-semibold text-gray-900 hover:bg-gray-100"
            >
              体验在线演示
            </Link>
            <Link href="/zh/agents" className="text-sm font-semibold text-white hover:text-gray-200">
              了解 AI 助手接入 <span aria-hidden="true">→</span>
            </Link>
          </div>
        </section>

        <script
          type="application/ld+json"
          dangerouslySetInnerHTML={{ __html: JSON.stringify(faqJsonLd) }}
        />
      </div>
    </div>
  );
}
