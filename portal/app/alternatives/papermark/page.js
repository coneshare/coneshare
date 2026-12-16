import Link from 'next/link';

export const metadata = {
  title: 'Open-Source Papermark Alternative (Self-Hosted) | Coneshare',
  description:
    'Open-source, self-hosted Papermark alternative with full virtual data rooms, dynamic PDF watermarks, guest Q&A, and simple Docker setup. Zero per-seat fees.',
  keywords: [
    'papermark alternative',
    'papermark alternatives',
    'papermark open source',
    'papermark self hosted alternative',
    'open source virtual data room',
    'self hosted dataroom',
    'open source docsend alternative',
  ],
  alternates: {
    canonical: '/alternatives/papermark',
  },
};

export default function PapermarkAlternativePage() {
  const faqItems = [
    {
      question: 'Are full virtual data rooms really free in Coneshare\'s open-source edition?',
      answer:
        'Yes. Virtual data rooms, dynamic watermarks, NDA gates, and isolated per-link guest Q&A are all included in the free open-source edition, with no per-seat or external viewer fees.',
    },
    {
      question: 'How does Coneshare\'s license differ from Papermark\'s open-source and commercial terms?',
      answer:
        'Papermark\'s core uses the AGPLv3 license, while advanced modules such as full virtual data rooms sit under a paid commercial license. Commercial self-hosting or custom derivatives typically carry source-disclosure obligations or require a paid license. Coneshare uses the MIT license, so you can use and modify it commercially.',
    },
    {
      question: 'Can teams without dedicated DevOps use self-hosted Coneshare?',
      answer:
        'Yes. Teams with an engineer can bring it up in minutes using the official Docker setup. If you would rather not handle server setup, domains and SSL certificates, email delivery, and media processing, choose the $299 one-time Done-For-You Setup. Even without an existing server, we spend about 10 minutes helping you spin up a ~$20/mo VPS under your own cloud account (paid directly to your cloud provider), then our engineer delivers the full setup, admin onboarding, and 14-day warranty in 1 to 2 business days. For ongoing hands-off maintenance, Managed BYOC is $199/mo (3-month minimum, $597) or $1,999/yr.',
    },
    {
      question: 'Does Coneshare work with Nextcloud, Google Drive, and multi-sheet Excel files?',
      answer:
        'Yes. Files stay on your own server or compatible cloud storage, and you can import documents from Nextcloud, Google Drive, or Dropbox. When a source file changes, you can refresh it into a new version in one click without breaking existing share links. Built-in previews support multi-sheet Excel workbooks, PDFs, Office files, and Markdown, and video previews track which segments viewers watched.',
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
            A self-hosted Papermark alternative with full virtual data rooms in open source
          </h1>
          <p className="mt-6 text-lg leading-8 text-gray-600">
            Deploy virtual data rooms, access controls, private file storage, and remote AI access on
            your own server with Docker. Self-host the open-source edition for free, or hire our team
            for setup and hosting instead of paying per-seat SaaS fees.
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
            <h2 className="text-gray-900">Why teams switch from Papermark to Coneshare</h2>
            <p>
              Papermark works well if you want hosted single-link sharing and reading analytics. When
              teams try to run full virtual data rooms on their own servers, a few differences stand
              out:
            </p>
            <ul>
              <li>
                Papermark&apos;s community tracker has recurring discussions about self-hosting setup
                and external cloud dependencies. Coneshare ships with an official Docker Compose
                configuration that runs directly on your own server.
              </li>
              <li>
                Papermark keeps full virtual data rooms in its paid commercial edition rather than its
                open-source version. Coneshare includes full virtual data rooms and link-level
                permissions in the free open-source edition.
              </li>
              <li>
                Coneshare uses a more permissive open-source license without copyleft source-disclosure
                requirements, making internal integration and customization simpler.
              </li>
              <li>
                You can import files directly from Nextcloud, Google Drive, or Dropbox instead of
                moving existing documents into a new platform.
              </li>
            </ul>
          </div>
        </section>

        <section className="mx-auto mt-12 max-w-4xl">
          <h2 className="text-2xl font-bold tracking-tight text-gray-900">
            Coneshare vs Papermark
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
                    Papermark (cloud / free self-hosted)
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-200 bg-white">
                <tr>
                  <td className="px-4 py-3 font-medium text-gray-900">Self-hosted deployment</td>
                  <td className="px-4 py-3 font-medium text-gray-900">
                    One-step Docker setup, no cloud lock-in
                  </td>
                  <td className="px-4 py-3 text-gray-700">
                    Cloud-first architecture, harder to self-host
                  </td>
                </tr>
                <tr>
                  <td className="px-4 py-3 font-medium text-gray-900">
                    Self-hosted virtual data rooms
                  </td>
                  <td className="px-4 py-3 text-gray-700">
                    Included free in open source (with Q&amp;A and watermarks)
                  </td>
                  <td className="px-4 py-3 text-gray-700">
                    Excluded from open source; paid commercial edition only
                  </td>
                </tr>
                <tr>
                  <td className="px-4 py-3 font-medium text-gray-900">Open-source license</td>
                  <td className="px-4 py-3 text-gray-700">
                    MIT license (free commercial use and edits)
                  </td>
                  <td className="px-4 py-3 text-gray-700">
                    AGPLv3 core + paid commercial modules
                  </td>
                </tr>
                <tr>
                  <td className="px-4 py-3 font-medium text-gray-900">Pricing and seats</td>
                  <td className="px-4 py-3 text-gray-700">
                    $0 self-hosted (unlimited users); optional $299 setup
                  </td>
                  <td className="px-4 py-3 text-gray-700">Cloud from ~€99/mo (3 seats)</td>
                </tr>
                <tr>
                  <td className="px-4 py-3 font-medium text-gray-900">Files and video</td>
                  <td className="px-4 py-3 text-gray-700">
                    Multi-sheet Excel + video segment analytics
                  </td>
                  <td className="px-4 py-3 text-gray-700">
                    Excel supported; video from Cloud Pro
                  </td>
                </tr>
                <tr>
                  <td className="px-4 py-3 font-medium text-gray-900">
                    Storage and cloud drives
                  </td>
                  <td className="px-4 py-3 text-gray-700">
                    Own storage + Nextcloud, Drive, and Dropbox import
                  </td>
                  <td className="px-4 py-3 text-gray-700">
                    Third-party cloud or S3 (no Nextcloud import)
                  </td>
                </tr>
                <tr>
                  <td className="px-4 py-3 font-medium text-gray-900">AI assistant access</td>
                  <td className="px-4 py-3 text-gray-700">
                    Built-in self-hosted access, blocks deletes and viewer privacy data
                  </td>
                  <td className="px-4 py-3 text-gray-700">
                    Hosted cloud MCP; private VDR requires commercial license
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <p className="mt-3 text-xs leading-5 text-gray-500">
            Note: Papermark public pricing and plan details were checked as of November 2026; check
            Papermark&apos;s website for current pricing. For community self-hosting references and an
            architectural breakdown, read our{' '}
            <Link
              href="/blog/coneshare-vs-papermark-open-source-self-hosted-vdr"
              className="underline hover:text-gray-700"
            >
              Coneshare vs Papermark technical comparison
            </Link>
            , or inspect the{' '}
            <a
              href="https://github.com/coneshare/coneshare-compose"
              target="_blank"
              rel="noreferrer"
              className="underline hover:text-gray-700"
            >
              coneshare-compose deployment repo
            </a>
            .
          </p>
        </section>

        <section className="mx-auto mt-12 max-w-4xl">
          <h2 className="text-2xl font-bold tracking-tight text-gray-900">
            Three common use cases
          </h2>
          <div className="mt-6 grid grid-cols-1 gap-8 md:grid-cols-3">
            <div className="rounded-xl border border-gray-200 p-6">
              <h3 className="text-lg font-semibold text-gray-900">
                Different link permissions for one data room
              </h3>
              <p className="mt-3 text-sm leading-6 text-gray-700">
                Share the same virtual data room with different groups: send pitch recipients an
                overview folder with dynamic watermarks and downloads disabled, while due diligence
                links require signing an NDA to unlock financial folders and isolated guest Q&amp;A.
              </p>
            </div>
            <div className="rounded-xl border border-gray-200 p-6">
              <h3 className="text-lg font-semibold text-gray-900">
                Update drafts without changing links
              </h3>
              <p className="mt-3 text-sm leading-6 text-gray-700">
                After editing a file in{' '}
                <Link href="/integrations/nextcloud" className="font-medium text-gray-900 underline">
                  Nextcloud
                </Link>
                , Google Drive, or Dropbox, pull the updated version directly into the existing
                document. Links already sent to investors or clients stay valid.
              </p>
            </div>
            <div className="rounded-xl border border-gray-200 p-6">
              <h3 className="text-lg font-semibold text-gray-900">Custom vertical builds</h3>
              <p className="mt-3 text-sm leading-6 text-gray-700">
                Development teams and system integrators have customized Coneshare&apos;s open-source
                codebase for healthcare compliance portals, carbon-credit diligence rooms, and
                fundraising data rooms tailored to their own workflows.
              </p>
            </div>
          </div>
        </section>

        <section className="mx-auto mt-12 max-w-4xl rounded-2xl border border-gray-200 bg-gray-50 p-8">
          <h2 className="text-2xl font-bold tracking-tight text-gray-900">
            Want control over your data without managing a server?
          </h2>
          <p className="mt-4 text-base leading-7 text-gray-700">
            You do not need an in-house ops team. We offer a $299 one-time Done-For-You Setup (we
            help you spin up your own ~$20/mo cloud server first, then finish full setup in 1 to 2
            business days), as well as $199/mo Managed BYOC ongoing maintenance.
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
            Keep your virtual data rooms on your own servers
          </h2>
          <p className="mt-4 text-base text-gray-200">
            Self-host the open-source edition for free with unlimited seats and data rooms, or have
            our engineer deploy it directly on your cloud.
          </p>
          <div className="mt-8 flex flex-wrap items-center justify-center gap-6">
            <Link
              href="/demo"
              className="rounded-md bg-white px-4 py-2.5 text-sm font-semibold text-gray-900 hover:bg-gray-100"
            >
              View live demo
            </Link>
            <Link href="/agents" className="text-sm font-semibold text-white hover:text-gray-200">
              Explore AI assistant access <span aria-hidden="true">→</span>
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
