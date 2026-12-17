import Link from 'next/link';

export const metadata = {
  title: 'Open-Source Datasite Alternative (Self-Hosted) | Coneshare',
  description:
    'Self-hosted, open-source Datasite alternative with unlimited seats, dynamic PDF watermarks, NDA gates, and Q&A. Deploy free via Docker or $299 setup.',
  keywords: [
    'datasite alternative',
    'open source datasite alternative',
    'self hosted datasite alternative',
    'datasite pricing alternative',
    'open source virtual data room',
    'self hosted virtual data room',
    'm&a data room self hosted',
  ],
  alternates: {
    canonical: '/alternatives/datasite',
  },
};

export default function DatasiteAlternativePage() {
  const faqItems = [
    {
      question: 'How does Coneshare pricing compare to Datasite?',
      answer:
        'Datasite uses custom enterprise quotes that typically scale by deal, page count, or storage tier. Coneshare is open-source and free to self-host on your own server with unlimited team members, external viewers, and data rooms. If you prefer official deployment or hands-off operations, Done-For-You Setup is $299 one-time and Managed BYOC is $199/mo (3-month minimum) or $1,999/yr.',
    },
    {
      question: 'Does Coneshare include dynamic PDF watermarks, NDA gates, and isolated Q&A?',
      answer:
        'Yes. Coneshare includes folder-level permissions, NDA sign-off gates, isolated per-link guest Q&A, page-by-page reading analytics, and dynamic watermarks (viewer email, IP, and timestamp) rendered on previews and burned directly into downloaded PDFs on your server.',
    },
    {
      question: 'Where are our confidential files stored?',
      answer:
        'Files stay on your own server local disk by default with zero third-party cloud lock-in. You can also import documents from Nextcloud, Google Drive, or Dropbox and refresh versions in one click without changing active share links.',
    },
    {
      question: 'Can a non-technical deal team deploy Coneshare without a DevOps engineer?',
      answer:
        'Yes. With our $299 one-time Done-For-You Setup, we spend about 10 minutes helping you spin up a ~$20/mo VPS under your own cloud account if you do not have a server yet, then deliver the production setup, HTTPS domain, email delivery, admin walkthrough, and 14-day warranty in 1 to 2 business days. For ongoing maintenance, Managed BYOC handles updates, backups, and support.',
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
            An open-source, self-hosted Datasite alternative with zero per-page or seat fees
          </h1>
          <p className="mt-6 text-lg leading-8 text-gray-600">
            Run structured virtual data rooms on your own server with dynamic PDF watermarks, NDA
            gates, isolated buyer Q&amp;A, and page-by-page analytics. Self-host the open-source
            edition for free, or hire our team for turnkey deployment and ongoing hosting.
          </p>
          <div className="mt-10 flex flex-wrap items-center justify-center gap-5">
            <Link
              href="/demo"
              className="rounded-md bg-gray-900 px-4 py-2.5 text-sm font-semibold text-white hover:bg-gray-800"
            >
              View live demo
            </Link>
            <Link
              href="/pricing"
              className="rounded-md border border-gray-300 bg-white px-4 py-2.5 text-sm font-semibold text-gray-900 hover:bg-gray-50"
            >
              View pricing
            </Link>
          </div>
        </div>

        <section className="mx-auto mt-16 max-w-4xl border-t border-gray-200 pt-12">
          <div className="prose prose-lg max-w-none text-gray-700">
            <h2 className="text-gray-900">Why teams look for a self-hosted Datasite alternative</h2>
            <p>
              Datasite is built for large enterprise M&amp;A transactions with dedicated deal
              concierges. For mid-market deal teams, boutique advisors, law firms, biotech BD teams,
              and recurring client portals, legacy VDR contracts often introduce unnecessary cost and
              friction:
            </p>
            <ul>
              <li>
                <strong>Predictable flat economics:</strong> Replace custom per-deal, per-page, or
                storage-tier enterprise contracts with free open-source self-hosting or transparent
                flat-rate setup and hosting with unlimited seats and rooms.
              </li>
              <li>
                <strong>True data residency:</strong> Keep sensitive financial, legal, and clinical
                files on your own server local disk under your own GDPR or regional compliance
                boundary instead of uploading to a third-party cloud.
              </li>
              <li>
                <strong>Simple, link-centered permissions:</strong> Share one data room with multiple
                counterparties using independent links, folder visibility rules, passwords, and NDA
                gates in minutes rather than configuring complex legacy permission matrices.
              </li>
              <li>
                <strong>Always-on recurring rooms:</strong> Keep rooms open year-round for investor
                reporting, legal audits, and partner diligence without paying per-project overages.
              </li>
            </ul>
          </div>
        </section>

        <section className="mx-auto mt-12 max-w-4xl">
          <h2 className="text-2xl font-bold tracking-tight text-gray-900">
            Coneshare vs Datasite
          </h2>
          <div className="mt-6 overflow-x-auto rounded-xl border border-gray-200">
            <table className="min-w-full divide-y divide-gray-200 text-left text-sm">
              <thead className="bg-gray-50">
                <tr>
                  <th className="px-4 py-3 font-semibold text-gray-900">Dimension</th>
                  <th className="px-4 py-3 font-semibold text-gray-900">
                    Coneshare (open-source self-hosted)
                  </th>
                  <th className="px-4 py-3 font-semibold text-gray-900">
                    Datasite (enterprise cloud VDR)
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-200 bg-white">
                <tr>
                  <td className="px-4 py-3 font-medium text-gray-900">Deployment &amp; data residency</td>
                  <td className="px-4 py-3 font-medium text-gray-900">
                    Your own server or VPC (local disk by default, Docker)
                  </td>
                  <td className="px-4 py-3 text-gray-700">Closed-source vendor cloud</td>
                </tr>
                <tr>
                  <td className="px-4 py-3 font-medium text-gray-900">Pricing model</td>
                  <td className="px-4 py-3 text-gray-700">
                    $0 open-source (unlimited seats &amp; rooms); optional $299 setup or $1,999/yr Managed BYOC
                  </td>
                  <td className="px-4 py-3 text-gray-700">
                    Custom enterprise quotes (often billed per deal, per page, or by storage tier)
                  </td>
                </tr>
                <tr>
                  <td className="px-4 py-3 font-medium text-gray-900">Core VDR controls</td>
                  <td className="px-4 py-3 text-gray-700">
                    Folder hierarchy, per-link permissions, NDA gates, server-burned dynamic PDF watermarks, isolated Q&amp;A, page analytics
                  </td>
                  <td className="px-4 py-3 text-gray-700">
                    Full enterprise M&amp;A suite with AI redaction and 24/7 deal concierge
                  </td>
                </tr>
                <tr>
                  <td className="px-4 py-3 font-medium text-gray-900">Permission setup</td>
                  <td className="px-4 py-3 text-gray-700">
                    Link-centered permissions usable in minutes
                  </td>
                  <td className="px-4 py-3 text-gray-700">
                    Complex enterprise role and group matrices
                  </td>
                </tr>
                <tr>
                  <td className="px-4 py-3 font-medium text-gray-900">Cloud drive import</td>
                  <td className="px-4 py-3 text-gray-700">
                    Import &amp; one-click refresh from Nextcloud, Google Drive, and Dropbox
                  </td>
                  <td className="px-4 py-3 text-gray-700">
                    Dedicated upload tools &amp; enterprise connectors
                  </td>
                </tr>
                <tr>
                  <td className="px-4 py-3 font-medium text-gray-900">Source code &amp; ownership</td>
                  <td className="px-4 py-3 text-gray-700">
                    Open-source (MIT) for security audit and custom workflows
                  </td>
                  <td className="px-4 py-3 text-gray-700">Proprietary closed-source</td>
                </tr>
              </tbody>
            </table>
          </div>
          <p className="mt-3 text-xs leading-5 text-gray-500">
            Note: Datasite commercial plans are quote-based and vary by transaction size and region;
            check Datasite&apos;s website for current enterprise terms. Also compare with our{' '}
            <Link href="/alternatives/papermark" className="underline hover:text-gray-700">
              Papermark alternative
            </Link>{' '}
            and{' '}
            <Link href="/alternatives/docsend" className="underline hover:text-gray-700">
              DocSend alternative
            </Link>{' '}
            pages.
          </p>
        </section>

        <section className="mx-auto mt-12 max-w-4xl">
          <h2 className="text-2xl font-bold tracking-tight text-gray-900">
            Choosing between Datasite and Coneshare
          </h2>
          <div className="mt-6 grid grid-cols-1 gap-8 md:grid-cols-2">
            <div className="rounded-xl border border-gray-200 p-6">
              <h3 className="text-lg font-semibold text-gray-900">When Datasite still makes sense</h3>
              <ul className="mt-4 space-y-2.5 text-sm leading-6 text-gray-700 list-disc pl-5">
                <li>Multi-billion cross-border M&amp;A auctions requiring 24/7 phone deal concierges</li>
                <li>Transactions where buyers mandate built-in AI redaction across tens of thousands of legal pages</li>
                <li>One-off enterprise deals where third-party VDR brand certification is written into the mandate</li>
              </ul>
            </div>
            <div className="rounded-xl border border-gray-900 bg-gray-50/50 p-6">
              <h3 className="text-lg font-semibold text-gray-900">When Coneshare is the better fit</h3>
              <ul className="mt-4 space-y-2.5 text-sm leading-6 text-gray-700 list-disc pl-5">
                <li>Mid-market M&amp;A, PE firms, family offices, law firms, and biotech BD / CRO teams running recurring diligence</li>
                <li>Organizations with strict GDPR or regional data sovereignty policies requiring self-hosted infrastructure</li>
                <li>Teams that want clean folder indexing, dynamic PDF watermarks, NDA gates, and page analytics without opaque enterprise contracts</li>
              </ul>
            </div>
          </div>
        </section>

        <section className="mx-auto mt-12 max-w-4xl rounded-2xl border border-gray-200 bg-gray-50 p-8">
          <h2 className="text-2xl font-bold tracking-tight text-gray-900">
            Want full data control without managing a server?
          </h2>
          <p className="mt-4 text-base leading-7 text-gray-700">
            You do not need an internal IT team to self-host Coneshare. We offer a $299 one-time
            Done-For-You Setup (including helping you spin up a ~$20/mo cloud server under your own
            account, delivered in 1 to 2 business days) and $199/mo ($1,999/yr) Managed BYOC ongoing
            maintenance with unlimited seats.
          </p>
          <div className="mt-6">
            <Link
              href="/pricing"
              className="inline-block rounded-md bg-gray-900 px-4 py-2.5 text-sm font-semibold text-white hover:bg-gray-800"
            >
              View setup and managed hosting
            </Link>
          </div>
        </section>

        <section className="mx-auto mt-12 max-w-4xl">
          <div className="prose prose-lg max-w-none text-gray-700">
            <h2 className="text-gray-900">FAQ</h2>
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
            Run private virtual data rooms on your own servers
          </h2>
          <p className="mt-4 text-base text-gray-200">
            Deploy the open-source edition for free with unlimited seats and rooms, or have our
            engineer set it up directly on your cloud.
          </p>
          <div className="mt-8 flex flex-wrap items-center justify-center gap-6">
            <Link
              href="/demo"
              className="rounded-md bg-white px-4 py-2.5 text-sm font-semibold text-gray-900 hover:bg-gray-100"
            >
              View live demo
            </Link>
            <Link href="/virtual-dataroom" className="text-sm font-semibold text-white hover:text-gray-200">
              Explore VDR features <span aria-hidden="true">→</span>
            </Link>
            <Link href="/integrations/nextcloud" className="text-sm font-semibold text-white hover:text-gray-200">
              Nextcloud integration <span aria-hidden="true">→</span>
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
