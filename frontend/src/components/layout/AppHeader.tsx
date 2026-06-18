import { Link, useLocation } from 'react-router-dom';

type NavKey = 'workspace' | 'reports' | 'history' | 'docs' | 'landing';

interface AppHeaderProps {
  active?: NavKey;
  onNewScan?: () => void;
  showNewScan?: boolean;
}

const NAV: { key: NavKey; label: string; to: string }[] = [
  { key: 'workspace', label: 'Workspace', to: '/workspace' },
  { key: 'reports', label: 'Reports', to: '/reports' },
  { key: 'history', label: 'History', to: '/reports' },
  { key: 'docs', label: 'Docs', to: '/docs' },
];

export function AppHeader({ active, onNewScan, showNewScan = true }: AppHeaderProps) {
  const location = useLocation();
  const resolved =
    active ??
    (location.pathname.startsWith('/reports')
      ? 'reports'
      : location.pathname.startsWith('/workspace')
        ? 'workspace'
        : 'landing');

  return (
    <header className="fixed top-0 left-0 w-full z-50 flex justify-between items-center px-gutter h-16 bg-surface/80 backdrop-blur-md border-b border-white/10">
      <div className="flex items-center gap-8">
        <Link to="/" className="text-2xl font-black tracking-tighter text-primary">
          QA Agent
        </Link>
        <nav className="hidden md:flex gap-6">
          {NAV.map((item) => (
            <Link
              key={item.key}
              to={item.to}
              className={
                resolved === item.key
                  ? 'label-caps text-primary font-bold border-b-2 border-primary py-4'
                  : 'label-caps text-on-surface-variant hover:text-on-surface py-4 transition-colors'
              }
            >
              {item.label}
            </Link>
          ))}
        </nav>
      </div>
      <div className="flex items-center gap-4">
        {showNewScan && (
          <button
            type="button"
            onClick={onNewScan}
            className="hidden md:block bg-primary-container text-on-primary-container px-4 py-2 rounded-lg label-caps hover:brightness-110 active:scale-95 transition-all"
          >
            New Scan
          </button>
        )}
        <button type="button" className="p-2 text-on-surface-variant hover:text-primary transition-colors">
          <span className="material-symbols-outlined">notifications</span>
        </button>
        <button type="button" className="p-2 text-on-surface-variant hover:text-primary transition-colors">
          <span className="material-symbols-outlined">settings</span>
        </button>
        <div className="w-8 h-8 rounded-full bg-surface-variant border border-white/10 overflow-hidden">
          <img
            alt="User"
            className="w-full h-full object-cover"
            src="https://lh3.googleusercontent.com/aida-public/AB6AXuB9ylvL1_IH8JeGduN702IuoK8a2rc5Qrg8Stu4eWs4BDVNl1VRSzKOIgOUvx-xGU_c6qYXxNTf1gdK-hCm3guweMF5gBqh_x86ybYIE3-XlkGPRxPJeiUoUgpBchanVXdS8HbOBxY1xIM2GW7MLKNjTbOthXTL4bzEyab40g33aLDKN7lM-tm0LwA51UsvJSiHO-JbklxzeHJva5DJgUPEcgsQTosIScumulGVipKbdAjjMGuMiusAmZ3RJa26tA--6XpLEexjSdI"
          />
        </div>
      </div>
    </header>
  );
}
