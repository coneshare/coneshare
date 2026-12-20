'use client';

import { Fragment, useEffect, useState } from 'react';
import Link from 'next/link';
import {
  Check,
  X,
  ChevronDown,
  ArrowRight,
  ExternalLink,
  Copy,
  Mail,
} from 'lucide-react';

const CONTACT_EMAIL = 'dev@coneshare.com';

const KEY_DIFF_ITEMS = [
  { name: 'Full core VDR (datarooms, dynamic watermarks, NDA, analytics, unlimited seats)', community: true, pro: true },
  { name: 'Cross-document full-text search (PDF / Office / Markdown)', community: false, pro: true },
  { name: 'Analytics data export', community: false, pro: true },
  { name: 'AD / LDAP / ADFS directory sync', community: false, pro: true },
  { name: 'Compliance audit log', community: false, pro: true },
  { name: 'Full white-labeling (remove Powered by badge)', community: false, pro: true },
  { name: 'Direct email support (1-business-day response)', community: false, pro: true },
];

const FULL_FEATURE_GROUPS = [
  {
    category: 'Datarooms & Documents',
    items: [
      { name: 'Unlimited team members, documents, folders, and datarooms', community: true, pro: true },
      { name: 'Bulk upload and document version tracking', community: true, pro: true },
      { name: 'PDF, Office, images, video streaming, and Markdown previews', community: true, pro: true },
      { name: 'Full-text search (PDF / Office / Markdown)', community: false, pro: true },
    ],
  },
  {
    category: 'Share Controls & Analytics',
    items: [
      { name: 'Password protection, expiration dates, and download controls', community: true, pro: true },
      { name: 'Email verification, allow/block lists, and click-through NDA gates', community: true, pro: true },
      { name: 'Dynamic watermarks (embedded in downloaded PDFs server-side)', community: true, pro: true },
      { name: 'Page-by-page time spent, geolocation, and full view history', community: true, pro: true },
      { name: 'Analytics data export', community: false, pro: true },
    ],
  },
  {
    category: 'Identity, Security & Branding',
    items: [
      { name: 'SSO single sign-on (with Dex)', community: true, pro: true },
      { name: 'Custom org logo, brand name, and dataroom banners', community: true, pro: true },
      { name: 'SSO with AD / LDAP / ADFS directory sync', community: false, pro: true },
      { name: 'Compliance audit log', community: false, pro: true },
      { name: 'Full white-labeling (remove Powered by badge)', community: false, pro: true },
    ],
  },
  {
    category: 'Support',
    items: [
      { name: 'GitHub and community support', community: true, pro: true },
      { name: 'Direct email support (1-business-day response)', community: false, pro: true },
    ],
  },
];

const FAQS = [
  {
    q: 'If Community is free and open source, why choose Done-For-You Setup or Managed BYOC?',
    a: 'Community includes the full core VDR with unlimited seats. Done-For-You Setup ($299 one-time) saves you from server setup, SSL, SMTP, and preview tuning — delivered in 1–2 business days and 100% yours to run. Managed BYOC ($1,999/year or $199/month, 3-month minimum) adds ongoing security updates, backup verification, and direct ops support.',
  },
  {
    q: 'What is the difference between Done-For-You Setup ($299) and Managed BYOC ($1,999/year)?',
    a: 'Both deploy the full open-source edition on your own cloud account or VPS with unlimited seats and viewers (no server yet? We spend ~10 minutes helping you spin up a ~$20/month VPS under your own account). Done-For-You Setup is a one-time handoff with a 14-day warranty; Managed BYOC provides continuous upgrades, performance tuning, backup verification, and 1-business-day email ops support.',
  },
  {
    q: 'What happens if we cancel Managed BYOC? Do you offer refunds?',
    a: 'We offer a full 14-day refund if network or storage constraints prevent smooth deployment. Because the app and data live in your own cloud account, canceling never shuts down your instance or locks your files — we hand over credentials and your team can self-manage anytime.',
  },
  {
    q: 'How much does the underlying cloud server cost?',
    a: 'Sizing depends on document and video volume rather than team headcount. For PDF and Office sharing, a 2–4 vCPU / 4GB RAM server (~$15–$25/mo on Hetzner or DigitalOcean, ~$40–$60/mo on AWS/GCP) runs smoothly. Heavy HD video transcoding benefits from 8 vCPU / 16GB RAM. You pay your cloud provider directly.',
  },
  {
    q: 'How do payments and invoicing work?',
    a: 'Smaller orders ($150/hr Support, $299 Setup, and quarterly Managed BYOC) are billed via PayPal Invoice, payable by PayPal or major credit/debit cards without a PayPal account. Annual contracts and B2B orders also support corporate wire transfer (SWIFT) with a formal Commercial Invoice.',
  },
];

function renderFeatureCell(value, planName, featureName) {
  if (value) {
    return (
      <span
        className="inline-flex h-6 w-6 items-center justify-center rounded-full bg-emerald-100 text-emerald-700"
        aria-label={`${planName} supports ${featureName}`}
      >
        <Check className="h-3.5 w-3.5" strokeWidth={2.75} aria-hidden="true" />
      </span>
    );
  }
  return (
    <span
      className="inline-flex h-6 w-6 items-center justify-center rounded-full bg-gray-100 text-gray-400"
      aria-label={`${planName} does not support ${featureName}`}
    >
      <X className="h-3.5 w-3.5" strokeWidth={2.5} aria-hidden="true" />
    </span>
  );
}

export function PricingContent() {
  const [activeFaq, setActiveFaq] = useState(null);
  const [showFullFeatures, setShowFullFeatures] = useState(false);
  const [contactModal, setContactModal] = useState(null);
  const [copiedEmail, setCopiedEmail] = useState(false);

  useEffect(() => {
    if (!contactModal) return undefined;
    const handleKeyDown = (event) => {
      if (event.key === 'Escape') {
        setContactModal(null);
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [contactModal]);

  const handleCopyEmail = async () => {
    try {
      await navigator.clipboard.writeText(CONTACT_EMAIL);
      setCopiedEmail(true);
      setTimeout(() => setCopiedEmail(false), 2000);
    } catch {
      // Clipboard API unavailable in non-secure contexts
    }
  };

  const buildMailtoHref = (subject) => {
    const body = 'Hi Coneshare team,\n\nCloud provider / VPS: \nTarget launch timeline: \nNotes: ';
    return `mailto:${CONTACT_EMAIL}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`;
  };

  return (
    <div className="bg-white">
      {/* Hero & Pricing Cards */}
      <div className="px-6 pt-12 pb-16 sm:pt-16 sm:pb-20 lg:px-8">
        <div className="mx-auto max-w-3xl text-center">
          <h1 className="text-4xl font-bold tracking-tight text-gray-900 sm:text-5xl">
            Simple Pricing. Zero Seat Tax.
          </h1>
          <p className="mt-4 text-base leading-7 text-gray-600">
            Unlimited team members and external visitors on every plan. Files stay 100% on your own servers.
          </p>
        </div>

        {/* 3-Column Pricing Cards */}
        <div className="mx-auto mt-12 grid max-w-6xl grid-cols-1 gap-6 lg:grid-cols-3 lg:items-stretch">
          {/* Tier 1: Community */}
          <div className="flex flex-col justify-between rounded-2xl border border-gray-200 bg-white p-7 shadow-sm transition hover:border-gray-300">
            <div>
              <h3 className="text-lg font-bold tracking-tight text-gray-900">Community</h3>
              <p className="mt-1.5 text-sm text-gray-500">
                For technical teams with ops capability who prefer self-managed hosting
              </p>

              <div className="mt-5 flex items-baseline whitespace-nowrap">
                <span className="text-4xl font-bold tracking-tight text-gray-900">$0</span>
                <span className="ml-1.5 text-sm font-medium text-gray-500">/ free forever</span>
              </div>
              <p className="mt-1 text-xs text-gray-400">Self-hosted via Docker</p>

              <ul className="mt-6 space-y-3 border-t border-gray-100 pt-6 text-sm text-gray-600">
                <li className="flex items-start gap-2.5">
                  <Check className="mt-0.5 h-4 w-4 flex-shrink-0 text-emerald-600" />
                  <span>Full VDR: datarooms, dynamic watermarks, NDA gates, and analytics</span>
                </li>
                <li className="flex items-start gap-2.5">
                  <Check className="mt-0.5 h-4 w-4 flex-shrink-0 text-emerald-600" />
                  <span>Unlimited team seats, datarooms, and share links</span>
                </li>
                <li className="flex items-start gap-2.5">
                  <Check className="mt-0.5 h-4 w-4 flex-shrink-0 text-emerald-600" />
                  <span>Local disk storage plus cloud drive imports &amp; version refreshes</span>
                </li>
                <li className="flex items-start gap-2.5">
                  <Check className="mt-0.5 h-4 w-4 flex-shrink-0 text-emerald-600" />
                  <span>Remote MCP server for Claude, Cursor, and AI agents</span>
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
                Deploy Free with Docker
                <ExternalLink className="ml-1.5 h-3.5 w-3.5 text-gray-400" />
              </a>
              <div className="mt-2.5 text-center">
                <a
                  href="https://github.com/coneshare/coneshare"
                  target="_blank"
                  rel="noopener noreferrer"
                  className="text-xs font-medium text-gray-500 hover:text-gray-900"
                >
                  View source on GitHub &rarr;
                </a>
              </div>
            </div>
          </div>

          {/* Tier 2: Done-For-You Setup */}
          <div className="relative flex flex-col justify-between rounded-2xl border-2 border-gray-900 bg-white p-7 shadow-md">
            <div>
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-lg font-bold tracking-tight text-gray-900">Done-For-You Setup</h3>
                <span className="rounded-full bg-emerald-50 px-2.5 py-0.5 text-xs font-semibold text-emerald-700">
                  Fastest Launch
                </span>
              </div>
              <p className="mt-1.5 text-sm text-gray-500">
                One-time white-glove deployment on your server. No recurring lock-in.
              </p>

              <div className="mt-5 flex items-baseline whitespace-nowrap">
                <span className="text-4xl font-bold tracking-tight text-gray-900">$299</span>
                <span className="ml-1.5 text-sm font-medium text-gray-500">/ one-time</span>
              </div>
              <p className="mt-1 text-xs text-gray-400">1–2 business days · 100% yours after handoff</p>

              <ul className="mt-6 space-y-3 border-t border-gray-100 pt-6 text-sm text-gray-600">
                <li className="flex items-start gap-2.5">
                  <Check className="mt-0.5 h-4 w-4 flex-shrink-0 text-emerald-600" />
                  <span>Production setup on your cloud/VPS (we help provision if needed)</span>
                </li>
                <li className="flex items-start gap-2.5">
                  <Check className="mt-0.5 h-4 w-4 flex-shrink-0 text-emerald-600" />
                  <span>Custom domain, automated HTTPS/SSL, and SMTP configuration</span>
                </li>
                <li className="flex items-start gap-2.5">
                  <Check className="mt-0.5 h-4 w-4 flex-shrink-0 text-emerald-600" />
                  <span>Storage, cloud drive import, and dynamic watermark tuning</span>
                </li>
                <li className="flex items-start gap-2.5">
                  <Check className="mt-0.5 h-4 w-4 flex-shrink-0 text-emerald-600" />
                  <span>1x remote admin handoff + 14-day post-delivery warranty</span>
                </li>
              </ul>
            </div>

            <div className="mt-8 pt-4">
              <button
                type="button"
                onClick={() =>
                  setContactModal({
                    title: 'Book Done-For-You Setup ($299)',
                    subject: 'Coneshare Done-For-You Setup ($299)',
                  })
                }
                className="inline-flex w-full items-center justify-center rounded-md bg-gray-900 px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-gray-800"
              >
                Book Turnkey Setup ($299)
                <ArrowRight className="ml-1.5 h-4 w-4" />
              </button>
              <p className="mt-2.5 text-center text-xs text-gray-400">
                Direct reply from core engineers within 1 business day
              </p>
            </div>
          </div>

          {/* Tier 3: Managed BYOC */}
          <div className="flex flex-col justify-between rounded-2xl border border-gray-200 bg-white p-7 shadow-sm transition hover:border-gray-300">
            <div>
              <h3 className="text-lg font-bold tracking-tight text-gray-900">Managed BYOC</h3>
              <p className="mt-1.5 text-sm text-gray-500">
                Deployed in your own cloud account, continuously upgraded by our team
              </p>

              <div className="mt-5 flex items-baseline whitespace-nowrap">
                <span className="text-4xl font-bold tracking-tight text-gray-900">$1,999</span>
                <span className="ml-1.5 text-sm font-medium text-gray-500">/ year</span>
                <span className="ml-2 rounded bg-emerald-50 px-1.5 py-0.5 text-[11px] font-semibold text-emerald-700">
                  ~$167/mo
                </span>
              </div>
              <p className="mt-1 text-xs text-gray-400">
                Or $199/mo (3-mo min) · 14-day refund guarantee
              </p>

              <ul className="mt-6 space-y-3 border-t border-gray-100 pt-6 text-sm text-gray-600">
                <li className="flex items-start gap-2.5">
                  <Check className="mt-0.5 h-4 w-4 flex-shrink-0 text-emerald-600" />
                  <span>Everything in Done-For-You Setup included</span>
                </li>
                <li className="flex items-start gap-2.5">
                  <Check className="mt-0.5 h-4 w-4 flex-shrink-0 text-emerald-600" />
                  <span>Large-file transcoding, video streaming, and log tuning</span>
                </li>
                <li className="flex items-start gap-2.5">
                  <Check className="mt-0.5 h-4 w-4 flex-shrink-0 text-emerald-600" />
                  <span>Off-peak security upgrades and regular backup verification</span>
                </li>
                <li className="flex items-start gap-2.5">
                  <Check className="mt-0.5 h-4 w-4 flex-shrink-0 text-emerald-600" />
                  <span>1-business-day ops support · Instance stays yours if canceled</span>
                </li>
              </ul>
            </div>

            <div className="mt-8 pt-4">
              <button
                type="button"
                onClick={() =>
                  setContactModal({
                    title: 'Request Managed BYOC',
                    subject: 'Coneshare Managed BYOC Inquiry',
                  })
                }
                className="inline-flex w-full items-center justify-center rounded-md border border-gray-300 bg-white px-4 py-2.5 text-sm font-semibold text-gray-900 shadow-sm transition hover:bg-gray-50"
              >
                Request Managed Deployment
                <ArrowRight className="ml-1.5 h-4 w-4" />
              </button>
              <p className="mt-2.5 text-center text-xs text-gray-400">
                Direct reply from core engineers within 1 business day
              </p>
            </div>
          </div>
        </div>

        {/* Single Unified Trust Strip */}
        <p className="mx-auto mt-8 max-w-4xl text-center text-xs text-gray-500">
          1–2 business day delivery · PayPal, Credit Card, or Wire + Commercial Invoice · Zero vendor lock-in
        </p>

        {/* Compact Pro / Enterprise / Hourly Support Strip */}
        <div className="mx-auto mt-10 max-w-6xl rounded-2xl border border-gray-200 bg-gray-50/70 p-6 sm:p-7">
          <div className="flex flex-col gap-5 lg:flex-row lg:items-center lg:justify-between">
            <div className="max-w-3xl">
              <h3 className="text-base font-bold text-gray-900 sm:text-lg">
                Pro Licensing &amp; Enterprise Custom Plans
              </h3>
              <p className="mt-2 text-sm leading-6 text-gray-600">
                <strong>Pro ($2,999/year)</strong> adds full white-labeling, AD/LDAP/ADFS sync, cross-document full-text search, and compliance audit logs. <strong>Enterprise (from $9,999/year)</strong> adds multi-tenancy, HA clusters, air-gapped offline delivery, and custom co-development.
              </p>
              <p className="mt-2 text-xs text-gray-500">
                Need one-off troubleshooting or architecture advice? On-demand engineering support is available at <strong className="text-gray-700">$150 / hour</strong>.
              </p>
            </div>

            <div className="lg:w-56 lg:flex-shrink-0">
              <button
                type="button"
                onClick={() =>
                  setContactModal({
                    title: 'Pro / Enterprise & Support Inquiry',
                    subject: 'Coneshare Pro / Enterprise Inquiry',
                  })
                }
                className="inline-flex w-full items-center justify-center rounded-md border border-gray-300 bg-white px-4 py-2.5 text-sm font-semibold text-gray-900 shadow-sm transition hover:bg-gray-50"
              >
                Contact Engineering Team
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
              Community vs Pro
            </h2>
            <p className="mt-2 text-sm text-gray-500">
              Community includes the full core VDR; Pro focuses on enterprise directory sync and compliance auditing
            </p>
          </div>

          <div className="mt-8 overflow-x-auto rounded-xl border border-gray-200 shadow-sm">
            <table className="min-w-full divide-y divide-gray-200 text-left text-sm">
              <thead className="bg-gray-50">
                <tr>
                  <th scope="col" className="px-6 py-3.5 font-semibold text-gray-900">
                    Key Differences
                  </th>
                  <th scope="col" className="w-36 px-4 py-3.5 text-center font-semibold text-gray-900">
                    Community
                  </th>
                  <th scope="col" className="w-36 px-4 py-3.5 text-center font-semibold text-gray-900">
                    Pro
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-200 bg-white">
                {!showFullFeatures
                  ? KEY_DIFF_ITEMS.map((item) => (
                      <tr key={item.name} className="hover:bg-gray-50/50">
                        <td className="px-6 py-3 text-gray-700">{item.name}</td>
                        <td className="px-4 py-3 text-center">
                          {renderFeatureCell(item.community, 'Community', item.name)}
                        </td>
                        <td className="px-4 py-3 text-center">
                          {renderFeatureCell(item.pro, 'Pro', item.name)}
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
                              {renderFeatureCell(item.community, 'Community', item.name)}
                            </td>
                            <td className="px-4 py-3 text-center">
                              {renderFeatureCell(item.pro, 'Pro', item.name)}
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
              <span>{showFullFeatures ? 'Hide full feature list' : 'Show full feature list'}</span>
              <ChevronDown
                className={`h-3.5 w-3.5 transition-transform ${showFullFeatures ? 'rotate-180' : ''}`}
              />
            </button>
          </div>
        </div>
      </div>

      {/* Compact 4-Row Cost Comparison vs. Competitors */}
      <div className="border-t border-gray-100 bg-white py-14 sm:py-16">
        <div className="mx-auto max-w-5xl px-6 lg:px-8">
          <div className="text-center">
            <h2 className="text-2xl font-bold tracking-tight text-gray-900">
              Annual Cost Comparison
            </h2>
            <p className="mt-2 text-sm text-gray-500">
              Full VDR with dynamic watermarks and NDA gates, billed annually
            </p>
          </div>

          <div className="mt-8 overflow-x-auto rounded-xl border border-gray-200 shadow-sm">
            <table className="min-w-full divide-y divide-gray-200 text-left text-sm">
              <thead className="bg-gray-50">
                <tr>
                  <th className="px-5 py-3.5 font-semibold text-gray-900">Metric</th>
                  <th className="px-5 py-3.5 font-semibold text-gray-900">DocSend</th>
                  <th className="px-5 py-3.5 font-semibold text-gray-900">Papermark</th>
                  <th className="px-5 py-3.5 font-semibold text-gray-900">Coneshare (Managed BYOC)</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-200 bg-white">
                <tr>
                  <td className="px-5 py-3.5 font-medium text-gray-900">10-seat team / year</td>
                  <td className="px-5 py-3.5 text-gray-600">$7,200 / yr</td>
                  <td className="px-5 py-3.5 text-gray-600">€3,960 / yr</td>
                  <td className="px-5 py-3.5 text-gray-900">
                    <strong>~$2,479 / yr</strong>
                    <span className="block text-xs text-gray-500">$1,999 + ~$480 VPS</span>
                  </td>
                </tr>
                <tr>
                  <td className="px-5 py-3.5 font-medium text-gray-900">25-seat team / year</td>
                  <td className="px-5 py-3.5 text-gray-600">$18,000 / yr</td>
                  <td className="px-5 py-3.5 text-gray-600">€9,900 / yr</td>
                  <td className="px-5 py-3.5 text-gray-900">
                    <strong>~$2,599 / yr</strong>
                    <span className="block text-xs text-emerald-700">Save ~85% vs DocSend</span>
                  </td>
                </tr>
                <tr>
                  <td className="px-5 py-3.5 font-medium text-gray-900">Self-hosted VDR included?</td>
                  <td className="px-5 py-3.5 text-gray-500">Closed SaaS only</td>
                  <td className="px-5 py-3.5 text-gray-500">Paid commercial tier</td>
                  <td className="px-5 py-3.5 font-medium text-gray-900">Included in open-source edition</td>
                </tr>
                <tr>
                  <td className="px-5 py-3.5 font-medium text-gray-900">Data residency</td>
                  <td className="px-5 py-3.5 text-gray-600">DocSend Cloud</td>
                  <td className="px-5 py-3.5 text-gray-600">Papermark Cloud</td>
                  <td className="px-5 py-3.5 font-medium text-gray-900">100% on your own server / VPC</td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
      </div>

      {/* FAQ + Bottom Help Box */}
      <div className="border-t border-gray-200 bg-gray-50 py-16 sm:py-20">
        <div className="mx-auto max-w-4xl px-6 lg:px-8">
          <h2 className="text-center text-2xl font-bold tracking-tight text-gray-900">
            Frequently Asked Questions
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

          <div className="mt-14 rounded-2xl border border-gray-200 bg-white p-6 text-center shadow-sm sm:p-8">
            <h3 className="text-lg font-bold text-gray-900">
              Questions about deployment or compliance?
            </h3>
            <p className="mt-2 text-sm text-gray-600">
              Reach out directly to our engineering team for server sizing, cloud import setup, or formal quotes.
            </p>
            <div className="mt-5 flex flex-wrap items-center justify-center gap-3">
              <button
                type="button"
                onClick={handleCopyEmail}
                className="inline-flex items-center gap-1.5 rounded-md border border-gray-300 bg-white px-4 py-2 text-sm font-medium text-gray-700 shadow-sm transition hover:bg-gray-50"
              >
                <Copy className="h-3.5 w-3.5 text-gray-400" />
                <span>{copiedEmail ? 'Email copied' : CONTACT_EMAIL}</span>
              </button>
              <Link
                href="/demo"
                className="inline-flex items-center rounded-md bg-gray-900 px-4 py-2 text-sm font-semibold text-white shadow-sm transition hover:bg-gray-800"
              >
                Try Live Demo
              </Link>
            </div>
          </div>
        </div>
      </div>

      {/* Contact Modal triggered by CTA buttons */}
      {contactModal && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4 backdrop-blur-sm"
          role="dialog"
          aria-modal="true"
          aria-labelledby="pricing-contact-modal-title"
          onClick={() => setContactModal(null)}
        >
          <div
            className="relative w-full max-w-md rounded-2xl bg-white p-6 text-center shadow-xl"
            onClick={(event) => event.stopPropagation()}
          >
            <button
              type="button"
              onClick={() => setContactModal(null)}
              aria-label="Close modal"
              className="absolute right-4 top-4 rounded-full p-1 text-gray-400 transition hover:bg-gray-100 hover:text-gray-600"
            >
              <X className="h-5 w-5" />
            </button>

            <h3
              id="pricing-contact-modal-title"
              className="text-base font-bold text-gray-900"
            >
              {contactModal.title}
            </h3>
            <p className="mt-1.5 text-xs text-gray-500">
              Direct response from our core engineers within 1 business day.
            </p>

            <div className="mt-5 flex items-center justify-between rounded-xl border border-gray-200 bg-gray-50 px-4 py-3">
              <span className="font-mono text-sm font-medium text-gray-900 select-all">
                {CONTACT_EMAIL}
              </span>
              <button
                type="button"
                onClick={handleCopyEmail}
                className="inline-flex items-center gap-1 rounded-md border border-gray-300 bg-white px-2.5 py-1 text-xs font-medium text-gray-700 transition hover:bg-gray-50"
              >
                <Copy className="h-3 w-3 text-gray-400" />
                <span>{copiedEmail ? 'Copied' : 'Copy'}</span>
              </button>
            </div>

            <a
              href={buildMailtoHref(contactModal.subject)}
              className="mt-4 inline-flex w-full items-center justify-center gap-2 rounded-md bg-gray-900 px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-gray-800"
            >
              <Mail className="h-4 w-4" />
              <span>Open Mail App</span>
            </a>

            <p className="mt-3 text-xs text-gray-400">
              Let us know your cloud provider (if any) and target launch timeline.
            </p>
          </div>
        </div>
      )}
    </div>
  );
}
