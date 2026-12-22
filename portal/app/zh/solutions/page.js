import Link from 'next/link';
import { zhSolutions } from '../../../lib/solutions-zh';

const SITE_URL = 'https://www.coneshare.com';

export const metadata = {
  title: '应用场景与行业解决方案 | 开源私有化虚拟数据室 - Coneshare',
  description:
    '覆盖报价单与技术方案防转发外发、并购尽调与合规行业虚拟数据室（VDR）、融资路演 BP 与高密内部文档受控传达。文件留存自有服务器，支持动态水印与逐页阅读追踪。',
  keywords: [
    '企业敏感文件受控外发',
    '报价单防转发',
    '开源虚拟数据室',
    'VDR私有化部署',
    'DocSend国内替代',
  ],
  alternates: {
    canonical: '/zh/solutions',
  },
};

export default function ZhSolutionsPage() {
  const useCaseListJsonLd = {
    '@context': 'https://schema.org',
    '@type': 'ItemList',
    name: 'Coneshare 中文应用场景',
    itemListElement: zhSolutions.map((solution, index) => ({
      '@type': 'ListItem',
      position: index + 1,
      url: `${SITE_URL}/zh/solutions/${solution.slug}`,
      name: solution.name,
      description: solution.description,
    })),
  };

  return (
    <div className="bg-gray-50 py-24 sm:py-32">
      <div className="mx-auto max-w-7xl px-6 lg:px-8">
        <div className="mx-auto max-w-3xl text-center">
          <h2 className="text-base font-semibold leading-7 text-gray-900">应用场景</h2>
          <p className="mt-2 text-3xl font-bold tracking-tight text-gray-900 sm:text-4xl">
            面向高敏感外发场景的开源私有化数据室
          </p>
          <p className="mt-6 text-lg leading-8 text-gray-600">
            部署在企业自有服务器，文档默认保存在本地磁盘，也支持从 Nextcloud、Google Drive 与 Dropbox 按需导入。提供邮箱白名单、后台直写动态水印、保密协议签署与逐页阅读追踪。
          </p>
        </div>

        <section className="mx-auto mt-14 max-w-6xl">
          <dl className="grid grid-cols-1 gap-x-8 gap-y-12 lg:grid-cols-3">
            {zhSolutions.map((solution) => (
              <div key={solution.slug} className="flex flex-col rounded-lg bg-white p-8 shadow">
                <dt className="flex items-center gap-x-3 text-base font-semibold leading-7 text-gray-900">
                  <solution.icon className="h-5 w-5 flex-none text-gray-900" aria-hidden="true" />
                  {solution.name}
                </dt>
                <dd className="mt-4 flex flex-auto flex-col text-base leading-7 text-gray-600">
                  <p className="flex-auto">{solution.description}</p>
                  <p className="mt-6">
                    <Link
                      href={`/zh/solutions/${solution.slug}`}
                      className="text-sm font-semibold leading-6 text-gray-900 hover:text-gray-700"
                    >
                      了解详情 <span aria-hidden="true">→</span>
                    </Link>
                  </p>
                </dd>
              </div>
            ))}
          </dl>
        </section>

        <div className="mx-auto mt-16 max-w-3xl rounded-2xl border border-gray-200 bg-white px-8 py-10 text-center sm:mt-20">
          <h3 className="text-2xl font-bold tracking-tight text-gray-900 sm:text-3xl">
            想在真实业务里直接体验？
          </h3>
          <p className="mt-4 text-base text-gray-600">
            无需安装配置，立即进入中文在线演示数据室，亲手体验按链接隐藏报价单、动态水印与逐页统计。
          </p>
          <div className="mt-8 flex flex-wrap items-center justify-center gap-6">
            <Link
              href="/zh/demo"
              className="rounded-md bg-gray-900 px-4 py-2.5 text-sm font-semibold text-white hover:bg-gray-800"
            >
              免费体验中文演示
            </Link>
            <Link
              href="/zh/pricing"
              className="rounded-md border border-gray-300 bg-white px-4 py-2.5 text-sm font-semibold text-gray-900 hover:bg-gray-50"
            >
              查看部署与托管方案
            </Link>
            <Link href="/zh/features" className="text-sm font-semibold text-gray-900 hover:text-gray-700">
              浏览全部功能特性 <span aria-hidden="true">→</span>
            </Link>
          </div>
        </div>
      </div>
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{ __html: JSON.stringify(useCaseListJsonLd) }}
      />
    </div>
  );
}
