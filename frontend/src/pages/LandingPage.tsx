import { Link } from 'react-router-dom';
import { AppHeader } from '../components/layout/AppHeader';

export function LandingPage() {
  return (
    <div className="min-h-screen bg-background">
      <AppHeader active="landing" showNewScan={false} />

      <main className="pt-16">
        <section className="relative min-h-[85vh] flex items-center justify-center overflow-hidden px-gutter bg-[radial-gradient(circle_at_50%_50%,rgba(255,83,87,0.05)_0%,transparent_70%)]">
          <div className="max-w-container mx-auto text-center relative z-10">
            <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full border border-primary/30 bg-primary/5 mb-8">
              <span className="material-symbols-outlined text-primary text-sm" style={{ fontVariationSettings: "'FILL' 1" }}>
                bolt
              </span>
              <span className="label-caps text-primary">v2.4 Engine Live</span>
            </div>
            <h1 className="text-4xl md:text-5xl lg:text-6xl font-extrabold mb-6 max-w-4xl mx-auto leading-[1.1] tracking-tight">
              Autonomous QA for the <span className="text-primary italic">Modern Web</span>
            </h1>
            <p className="text-on-surface-variant max-w-2xl mx-auto mb-10 text-lg md:text-xl">
              The AI agent that explores, tests, and secures your application without manual scripts. Deploy with
              confidence, every single time.
            </p>
            <div className="flex flex-col md:flex-row items-center justify-center gap-4">
              <Link
                to="/workspace"
                className="w-full md:w-auto px-8 py-4 bg-primary-container text-on-primary-container font-bold rounded-lg electric-glow hover:scale-105 transition-all text-center"
              >
                Start Free Scan
              </Link>
              <Link
                to="/workspace"
                className="w-full md:w-auto px-8 py-4 bg-transparent border border-white/10 text-on-surface font-bold rounded-lg hover:bg-white/5 transition-all text-center"
              >
                View Demo
              </Link>
            </div>
          </div>
          <div className="absolute bottom-0 left-0 w-full h-32 bg-gradient-to-t from-surface to-transparent" />
        </section>

        <section className="border-y border-white/5 bg-surface-container-lowest py-10 px-gutter">
          <div className="max-w-container mx-auto grid grid-cols-2 md:grid-cols-4 gap-8">
            {[
              ['99.9%', 'Script Accuracy'],
              ['12k+', 'Active Scans'],
              ['250ms', 'Response Time'],
              ['0', 'Manual Setup'],
            ].map(([val, label]) => (
              <div key={label} className="text-center">
                <div className="text-2xl md:text-3xl font-bold text-on-surface">{val}</div>
                <div className="label-caps text-on-surface-variant mt-1">{label}</div>
              </div>
            ))}
          </div>
        </section>

        <section className="py-margin-desktop px-gutter">
          <div className="max-w-container mx-auto">
            <div className="mb-16">
              <h2 className="text-3xl font-bold mb-4">Core Intelligence</h2>
              <p className="text-on-surface-variant max-w-xl">
                Our agent simulates real-world user behavior using neuro-symbolic AI to find edge cases humans miss.
              </p>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-12 gap-6">
              <div className="md:col-span-8 group relative glass-card p-8 overflow-hidden rounded-lg">
                <div className="absolute top-0 left-0 w-1 h-full bg-primary opacity-0 group-hover:opacity-100 transition-opacity" />
                <div className="flex flex-col md:flex-row gap-8 items-center">
                  <div className="flex-1">
                    <span className="material-symbols-outlined text-primary mb-4 block text-4xl">travel_explore</span>
                    <h3 className="text-2xl font-bold mb-2">Autonomous Exploration</h3>
                    <p className="text-on-surface-variant">
                      Real-time crawling and mapping of your application&apos;s state machine. No selectors required.
                    </p>
                  </div>
                  <div className="flex-1 w-full bg-surface-container rounded-lg p-4 border border-white/5 relative overflow-hidden min-h-[160px]">
                    <div className="scan-line" />
                    <div className="h-full bg-gradient-to-br from-surface-variant/40 to-surface-container-high rounded opacity-60" />
                  </div>
                </div>
              </div>
              <div className="md:col-span-4 glass-card p-8 rounded-lg flex flex-col justify-between">
                <div>
                  <span className="material-symbols-outlined text-primary mb-4 block text-4xl">security</span>
                  <h3 className="text-2xl font-bold mb-2">Security Analysis</h3>
                  <p className="text-on-surface-variant">
                    Continuous pentesting for XSS, CSRF, and data leaks directly in the QA pipeline.
                  </p>
                </div>
                <div className="mt-8 pt-8 border-t border-white/5 flex items-center justify-between">
                  <span className="text-primary label-caps">PROACTIVE THREAT DETECT</span>
                  <span className="material-symbols-outlined text-on-surface-variant">arrow_forward_ios</span>
                </div>
              </div>
              <div className="md:col-span-4 glass-card p-8 rounded-lg">
                <span className="material-symbols-outlined text-primary mb-4 block text-4xl">visibility</span>
                <h3 className="text-2xl font-bold mb-2">Accessibility</h3>
                <p className="text-on-surface-variant">WCAG 2.1 compliance checking integrated into every crawl path.</p>
              </div>
              <div className="md:col-span-8 glass-card p-8 rounded-lg flex flex-col md:flex-row gap-8 items-center">
                <div className="flex-1 order-2 md:order-1">
                  <div className="flex gap-2 mb-4">
                    <div className="w-12 h-1 bg-primary" />
                    <div className="w-8 h-1 bg-primary/30" />
                    <div className="w-4 h-1 bg-primary/10" />
                  </div>
                  <h3 className="text-2xl font-bold mb-2">Performance</h3>
                  <p className="text-on-surface-variant">
                    Automatic regression detection for Core Web Vitals and heavy API endpoints during exploration.
                  </p>
                </div>
                <div className="flex-1 order-1 md:order-2 w-full min-h-[120px] bg-surface-container-high rounded-lg border border-white/10 flex items-end gap-1 p-4">
                  {[90, 45, 70, 30, 85, 55].map((h, i) => (
                    <div key={i} className="flex-1 bg-primary/60 rounded-t" style={{ height: `${h}%` }} />
                  ))}
                </div>
              </div>
            </div>
          </div>
        </section>

        <section className="py-margin-desktop bg-surface-container-low px-gutter">
          <div className="max-w-container mx-auto">
            <h2 className="text-3xl font-bold mb-12 text-center">Built for Modern Teams</h2>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-8">
              {[
                {
                  icon: 'groups',
                  title: 'QA Teams',
                  desc: 'Stop writing fragile Selenium scripts. Let the agent handle regression and spend your time on strategy.',
                  items: ['0% Maintenance overhead', 'Instant visual diffs'],
                },
                {
                  icon: 'code',
                  title: 'Engineers',
                  desc: 'Integration-ready CLI and GitHub Actions. Catch bugs before they even hit your staging branch.',
                  items: ['Type-safe API mocks', 'Automated JIRA reporting'],
                },
                {
                  icon: 'dashboard',
                  title: 'Product Managers',
                  desc: 'Gain absolute visibility into product health with automated high-level status reports and ROI metrics.',
                  items: ['User flow validation', 'Launch readiness scores'],
                },
              ].map((card) => (
                <div key={card.title} className="p-8 glass-card rounded-lg hover:bg-surface-container transition-all group">
                  <div className="w-12 h-12 rounded bg-primary/10 flex items-center justify-center mb-6 group-hover:bg-primary-container group-hover:text-on-primary-container transition-colors">
                    <span className="material-symbols-outlined">{card.icon}</span>
                  </div>
                  <h4 className="text-xl font-bold mb-3">{card.title}</h4>
                  <p className="text-on-surface-variant mb-6">{card.desc}</p>
                  <ul className="space-y-3">
                    {card.items.map((item) => (
                      <li key={item} className="flex items-center gap-2 text-on-surface-variant label-caps text-[12px]">
                        <span className="material-symbols-outlined text-primary text-base">check_circle</span>
                        {item}
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </div>
          </div>
        </section>

        <section className="py-margin-desktop px-gutter">
          <div className="max-w-container mx-auto text-center glass-card p-12 md:p-20 rounded-xl border-primary/20">
            <h2 className="text-4xl md:text-5xl font-extrabold mb-6">Ready to automate your quality assurance?</h2>
            <p className="text-on-surface-variant max-w-xl mx-auto mb-10 text-lg">
              Join 500+ engineering teams who have reclaimed 80% of their manual testing time.
            </p>
            <div className="flex flex-col md:flex-row gap-4 justify-center">
              <Link
                to="/workspace"
                className="bg-primary text-on-primary px-10 py-5 rounded-lg font-bold text-lg hover:brightness-110 shadow-lg shadow-primary/20"
              >
                Start Your First Scan
              </Link>
              <button type="button" className="bg-white/5 border border-white/10 px-10 py-5 rounded-lg font-bold text-lg hover:bg-white/10">
                Talk to an Agent
              </button>
            </div>
          </div>
        </section>
      </main>

      <footer className="w-full py-margin-desktop px-gutter flex flex-col md:flex-row justify-between items-center gap-4 bg-surface-container-lowest border-t border-white/5">
        <div className="text-center md:text-left">
          <span className="label-caps text-on-surface font-bold block">QA AGENT SYSTEMS</span>
          <p className="text-on-tertiary-fixed-variant text-sm mt-1">
            © 2024 QA Agent Autonomous Systems. All rights reserved.
          </p>
        </div>
        <div className="flex flex-wrap justify-center gap-6">
          {['Privacy Policy', 'Terms of Service', 'Security Disclosure', 'System Status'].map((l) => (
            <a key={l} href="#" className="label-caps text-on-tertiary-fixed-variant hover:text-primary transition-colors">
              {l}
            </a>
          ))}
        </div>
      </footer>
    </div>
  );
}
