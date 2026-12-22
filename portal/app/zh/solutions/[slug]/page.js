import { notFound } from 'next/navigation';
import Link from 'next/link';
import Image from 'next/image';
import { features } from '../../../../lib/content';
import { zhSolutions, getZhSolutionBySlug } from '../../../../lib/solutions-zh';

export async function generateMetadata({ params }) {
  const { slug } = await params;
  const solution = getZhSolutionBySlug(slug);

  if (!solution) {
    return {
      title: '未找到应用场景 | Coneshare',
      description: '了解 Coneshare 开源私有化虚拟数据室与敏感文件受控外发场景。',
    };
  }

  return {
    title: solution.seoTitle,
    description: solution.seoDescription,
    keywords: solution.keywords || [],
    alternates: {
      canonical: `/zh/solutions/${solution.slug}`,
    },
    openGraph: {
      title: solution.seoTitle,
      description: solution.seoDescription,
      url: `https://www.coneshare.com/zh/solutions/${solution.slug}`,
      type: 'article',
    },
  };
}

export default async function ZhSolutionDetailPage({ params }) {
  const { slug } = await params;
  const solution = getZhSolutionBySlug(slug);

  if (!solution) {
    notFound();
  }

  const relatedFeatures = (solution.relatedFeatureSlugs || [])
    .map((featureSlug) => features.find((item) => item.slug === featureSlug))
    .filter(Boolean);

  return (
    <div className="bg-white py-16 sm:py-24">
      <div className="mx-auto max-w-7xl px-6 lg:px-8">
        <div className="mx-auto max-w-3xl">
          <div className="mb-8">
            <Link
              href="/zh/solutions"
              className="text-sm font-medium text-gray-500 hover:text-gray-900"
            >
              ← 返回全部应用场景
            </Link>
          </div>

          <div className="flex items-center gap-x-4">
            <div className="flex h-12 w-12 items-center justify-center rounded-lg bg-gray-900">
              <solution.icon className="h-7 w-7 text-white" aria-hidden="true" />
            </div>
            <h1 className="text-3xl font-bold tracking-tight text-gray-900 sm:text-4xl">
              {solution.name}
            </h1>
          </div>

          <p className="mt-6 text-xl leading-8 text-gray-700">{solution.description}</p>

          {solution.proof && (
            <div className="mt-8">
              <Image
                src={solution.proof.src}
                alt={solution.proof.alt}
                width={1200}
                height={750}
                className="rounded-xl border shadow-sm"
              />
              {solution.proof.caption && (
                <p className="mt-3 text-sm text-gray-500">{solution.proof.caption}</p>
              )}
            </div>
          )}

          {solution.storySections && solution.storySections.length > 0 && (
            <div className="mt-12 space-y-12">
              {solution.storySections.map((section) => (
                <section key={section.title}>
                  <h2 className="text-2xl font-bold tracking-tight text-gray-900">
                    {section.title}
                  </h2>
                  <p className="mt-4 text-base leading-8 text-gray-700">{section.body}</p>
                </section>
              ))}
            </div>
          )}

          {solution.selfHostedWhy && (
            <section className="mt-12">
              <h2 className="text-2xl font-bold tracking-tight text-gray-900">
                为什么团队选择私有化自托管方案
              </h2>
              <p className="mt-4 text-base leading-8 text-gray-700">{solution.selfHostedWhy}</p>
            </section>
          )}

          {solution.faqItems && solution.faqItems.length > 0 && (
            <section className="mt-12">
              <h2 className="text-2xl font-bold tracking-tight text-gray-900">常见问题</h2>
              <div className="mt-6 space-y-6">
                {solution.faqItems.map((item) => (
                  <div key={item.question}>
                    <h3 className="text-lg font-semibold text-gray-900">{item.question}</h3>
                    <p className="mt-2 text-base leading-7 text-gray-700">{item.answer}</p>
                  </div>
                ))}
              </div>
              <script
                type="application/ld+json"
                dangerouslySetInnerHTML={{
                  __html: JSON.stringify({
                    '@context': 'https://schema.org',
                    '@type': 'FAQPage',
                    mainEntity: solution.faqItems.map((item) => ({
                      '@type': 'Question',
                      name: item.question,
                      acceptedAnswer: {
                        '@type': 'Answer',
                        text: item.answer,
                      },
                    })),
                  }),
                }}
              />
            </section>
          )}

          <div className="mt-14 rounded-2xl border border-gray-200 bg-gray-50 px-8 py-10">
            <h2 className="text-2xl font-bold tracking-tight text-gray-900 sm:text-3xl">
              准备在团队里试跑 Coneshare？
            </h2>
            <p className="mt-3 text-base text-gray-600">
              可通过 Docker 免费自建、不限席位；如需快速上线，也可选择 ¥1,999 一次性私有化部署服务或专属私有云托管。
            </p>
            <div className="mt-8 flex flex-wrap items-center gap-4">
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
              <Link
                href="https://docs.coneshare.com/en/"
                target="_blank"
                rel="noopener noreferrer"
                className="text-sm font-semibold text-gray-900 hover:text-gray-700"
              >
                阅读部署文档 <span aria-hidden="true">→</span>
              </Link>
            </div>
          </div>

          {relatedFeatures.length > 0 && (
            <div className="mt-10 rounded-2xl border border-gray-200 bg-white px-8 py-8">
              <h2 className="text-xl font-bold tracking-tight text-gray-900">相关核心能力</h2>
              <div className="mt-5 grid grid-cols-1 gap-4 sm:grid-cols-2">
                {relatedFeatures.map((item) => (
                  <Link
                    key={item.slug}
                    href={`/zh/features/${item.slug}`}
                    className="rounded-lg border border-gray-200 px-4 py-4 hover:border-gray-300"
                  >
                    <p className="text-sm font-semibold text-gray-900">
                      {item.menuNameZh || item.name}
                    </p>
                    <p className="mt-1 text-xs text-gray-500">查看该功能详细介绍 →</p>
                  </Link>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

export async function generateStaticParams() {
  return zhSolutions.map((solution) => ({
    slug: solution.slug,
  }));
}
